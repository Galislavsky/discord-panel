"""Monitoring bota i strony z powiadomieniami na Discordzie (wiadomość prywatna do właściciela serwera).

Uruchamiany z crona:
    */5 * * * *  ... venv/bin/python monitor.py            # sprawdzenie co 5 minut
    7 9 * * 1    ... venv/bin/python monitor.py --raport   # raport tygodniowy w poniedziałek rano

Powiadamia tylko o zmianach: raz, gdy coś przestaje działać, i raz, gdy wróci do normy.
"""

import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import time
from datetime import date, datetime, timedelta

import requests

import historia

KATALOG = os.path.dirname(os.path.abspath(__file__))
API = "https://discord.com/api/v10"


def wczytaj_json(sciezka, domyslnie):
    try:
        with open(sciezka, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return domyslnie


def zapisz_json(sciezka, dane):
    tmp = sciezka + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dane, f, ensure_ascii=False, indent=2)
    os.replace(tmp, sciezka)


def wczytaj_env(sciezka):
    env = {}
    if os.path.exists(sciezka):
        for linia in open(sciezka, encoding="utf-8"):
            linia = linia.strip()
            if linia and not linia.startswith("#") and "=" in linia:
                k, v = linia.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


CFG = wczytaj_json(os.path.join(KATALOG, "config.json"), {})
MON = CFG.get("monitoring", {})
KATALOG_BOTA = os.path.normpath(os.path.join(KATALOG, os.path.dirname(CFG.get("plik_bazy_bota", "../pierwszy-bot/baza.json"))))
ENV = {**wczytaj_env(os.path.join(KATALOG_BOTA, ".env")), **wczytaj_env(os.path.join(KATALOG, ".env"))}
TOKEN = ENV.get("DISCORD_TOKEN", "")
PLIK_STANU = os.path.join(KATALOG, "monitor_stan.json")

PROCESY = MON.get("procesy_pm2", ["PierwszyBot", "discord-panel"])
DOMENA = MON.get("domena", "")
KATALOG_KOPII = os.path.normpath(os.path.join(KATALOG, MON.get("katalog_kopii", "../kopie-bazy")))
PROG_DYSKU = MON.get("prog_dysku_procent", 85)
PORT_API = CFG.get("port_api_bota", 8765)


# ================= DISCORD =================

def discord(metoda, sciezka, **kwargs):
    for _ in range(3):
        r = requests.request(metoda, f"{API}{sciezka}", timeout=15,
                             headers={"Authorization": f"Bot {TOKEN}"}, **kwargs)
        if r.status_code == 429:
            time.sleep(float(r.json().get("retry_after", 1)) + 0.5)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Limit zapytań Discorda")


def serwer():
    gid = discord("GET", "/users/@me/guilds")[0]["id"]
    return discord("GET", f"/guilds/{gid}", params={"with_counts": "true"})


def wyslij_dm(tresc=None, embed=None):
    odbiorca = MON.get("odbiorca_id") or serwer()["owner_id"]
    kanal = discord("POST", "/users/@me/channels", json={"recipient_id": str(odbiorca)})
    discord("POST", f"/channels/{kanal['id']}/messages", json={"content": tresc, "embeds": [embed] if embed else []})


# ================= SPRAWDZENIA =================

def procesy_pm2():
    """{nazwa: status} z pm2 jlist."""
    try:
        wynik = subprocess.run(["pm2", "jlist"], capture_output=True, text=True, timeout=30)
        return {p["name"]: p["pm2_env"]["status"] for p in json.loads(wynik.stdout or "[]")}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def zdrowie_bota():
    try:
        r = requests.get(f"http://127.0.0.1:{PORT_API}/zdrowie", timeout=5,
                         headers={"X-Token": ENV.get("PANEL_API_TOKEN", "")})
        return r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None


def dni_certyfikatu():
    if not DOMENA:
        return None
    try:
        kontekst = ssl.create_default_context()
        with socket.create_connection((DOMENA, 443), timeout=10) as s:
            with kontekst.wrap_socket(s, server_hostname=DOMENA) as tls:
                koniec = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
        return int((koniec - time.time()) // 86400)
    except (OSError, ssl.SSLError, KeyError):
        return None


def zajetosc_dysku():
    d = shutil.disk_usage("/")
    return round(d.used * 100 / d.total), d.free // 2**30


def problemy():
    """Lista (klucz, opis) wszystkiego, co teraz nie działa."""
    lista = []
    statusy = procesy_pm2()
    for nazwa in PROCESY:
        if statusy.get(nazwa) != "online":
            lista.append((f"pm2:{nazwa}", f"Proces **{nazwa}** nie działa (status: {statusy.get(nazwa, 'brak')})"))
    if ENV.get("PANEL_API_TOKEN"):
        z = zdrowie_bota()
        if not z or not z.get("ok"):
            lista.append(("bot", "Bot nie odpowiada albo nie jest połączony z Discordem"))
    try:
        if requests.get("http://127.0.0.1:8000/", timeout=10).status_code != 200:
            raise requests.RequestException
    except requests.RequestException:
        lista.append(("strona", "Strona nie odpowiada"))
    procent, wolne = zajetosc_dysku()
    if procent >= PROG_DYSKU:
        lista.append(("dysk", f"Dysk zajęty w **{procent}%** (wolne {wolne} GB)"))
    dni = dni_certyfikatu()
    if dni is not None and dni < 10:
        lista.append(("ssl", f"Certyfikat HTTPS wygasa za **{dni} dni** – sprawdź certbot"))
    return lista


def sprawdz():
    stan = wczytaj_json(PLIK_STANU, {"aktywne": {}, "proby": {}})
    teraz = {k: opis for k, opis in problemy()}

    # Problem musi wystąpić 2 razy z rzędu (10 minut), żeby nie alarmować przy zwykłym restarcie
    proby = {k: stan["proby"].get(k, 0) + 1 for k in teraz}
    nowe = [k for k in teraz if proby[k] >= 2 and k not in stan["aktywne"]]
    naprawione = [k for k in stan["aktywne"] if k not in teraz]

    if nowe:
        wyslij_dm(embed={"title": "🚨 Coś nie działa", "color": 0xDA373C,
                         "description": "\n".join(f"• {teraz[k]}" for k in nowe),
                         "footer": {"text": "Monitoring VPS · sprawdzam co 5 minut"}})
    if naprawione:
        wyslij_dm(embed={"title": "✅ Wróciło do normy", "color": 0x23A55A,
                         "description": "\n".join(f"• ~~{stan['aktywne'][k]}~~" for k in naprawione)})

    aktywne = {k: v for k, v in stan["aktywne"].items() if k in teraz}
    aktywne.update({k: teraz[k] for k in nowe})
    zapisz_json(PLIK_STANU, {"aktywne": aktywne, "proby": proby, "ostatnio": datetime.now().isoformat(timespec="seconds")})
    print(f"{datetime.now():%Y-%m-%d %H:%M} problemy: {list(teraz) or 'brak'}")


# ================= RAPORT TYGODNIOWY =================

def raport():
    g = serwer()
    baza = wczytaj_json(os.path.join(KATALOG_BOTA, "baza.json"), {})
    uzytkownicy = {k: v for k, v in baza.items() if k.isdigit()}
    hist = historia.wczytaj(os.path.join(KATALOG, "historia.json"))
    tydzien_temu = (date.today() - timedelta(days=7)).isoformat()
    stary = next((hist[d] for d in sorted(hist) if d >= tydzien_temu), {})
    xp_teraz = sum(v.get("xp", 0) for v in uzytkownicy.values())
    przyrost = xp_teraz - sum(stary.values()) if stary else None
    aktywni = sum(1 for k, v in uzytkownicy.items() if v.get("xp", 0) > stary.get(k, 0)) if stary else None

    z = zdrowie_bota()
    if z:
        s = int(time.time() - z["dziala_od"])
        bot = f"✅ działa od {s // 86400} d {s % 86400 // 3600} h · ping {z['ping_ms']} ms"
    else:
        bot = "⚠️ nie odpowiada"
    statusy = procesy_pm2()
    pm2 = " · ".join(f"{n}: {'✅' if statusy.get(n) == 'online' else '❌'}" for n in PROCESY)

    kopie = sorted((os.path.join(KATALOG_KOPII, f) for f in os.listdir(KATALOG_KOPII)), key=os.path.getmtime) \
        if os.path.isdir(KATALOG_KOPII) else []
    if kopie:
        ost = kopie[-1]
        kopie_txt = (f"{len(kopie)} plików · ostatnia {datetime.fromtimestamp(os.path.getmtime(ost)):%d.%m %H:%M} "
                     f"({os.path.getsize(ost) // 1024} KB)")
    else:
        kopie_txt = "⚠️ brak kopii"
    procent, wolne = zajetosc_dysku()
    dni = dni_certyfikatu()

    pola = [
        {"name": "👥 Serwer", "value": f"{g.get('approximate_member_count')} członków · {g.get('approximate_presence_count')} online", "inline": False},
        {"name": "⭐ Aktywność (7 dni)", "value": (f"+{przyrost:,} XP · aktywnych osób: {aktywni}".replace(",", " ")
                                                   if przyrost is not None else "za mało historii"), "inline": False},
        {"name": "🤖 Bot", "value": bot, "inline": False},
        {"name": "⚙️ Procesy", "value": pm2 or "brak danych", "inline": False},
        {"name": "💾 Kopie bazy", "value": kopie_txt, "inline": False},
        {"name": "🖥️ VPS", "value": f"dysk {procent}% (wolne {wolne} GB)" + (f" · HTTPS ważny jeszcze {dni} dni" if dni is not None else ""), "inline": False},
    ]
    wyslij_dm(embed={"title": f"📊 Raport tygodniowy · {g['name']}", "color": 0x5865F2, "fields": pola,
                     "footer": {"text": f"Stan na {datetime.now():%d.%m.%Y %H:%M}"}})
    print("Wysłano raport")


if __name__ == "__main__":
    if not TOKEN:
        sys.exit("Brak DISCORD_TOKEN")
    if "--test" in sys.argv:
        wyslij_dm("👋 Test monitoringu – tak będą wyglądać powiadomienia o problemach z botem i stroną.")
    elif "--raport" in sys.argv:
        raport()
    else:
        sprawdz()
