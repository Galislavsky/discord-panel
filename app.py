"""Panel www z rankingiem XP dla bota na Discorda.

Czyta bazę bota (baza.json) tylko do odczytu – bot zapisuje ją atomowo
(plik tymczasowy + podmiana), więc strona nigdy nie trafi na uszkodzony plik.
"""

import json
import os
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from flask import Flask, Response, abort, jsonify, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import historia
import karta
from discord_cache import DiscordCache

KATALOG = os.path.dirname(os.path.abspath(__file__))


def wczytaj_env(sciezka):
    """Minimalny parser pliku .env (KLUCZ=wartość), żeby nie wymagać python-dotenv."""
    if not sciezka or not os.path.exists(sciezka):
        return
    with open(sciezka, encoding="utf-8") as f:
        for linia in f:
            linia = linia.strip()
            if linia and not linia.startswith("#") and "=" in linia:
                klucz, wartosc = linia.split("=", 1)
                os.environ.setdefault(klucz.strip(), wartosc.strip().strip('"').strip("'"))


def wczytaj_konfiguracje():
    sciezka = os.path.join(KATALOG, "config.json")
    if not os.path.exists(sciezka):
        sciezka = os.path.join(KATALOG, "config.example.json")
    with open(sciezka, encoding="utf-8") as f:
        return json.load(f)


def sciezka_wzgledna(sciezka):
    """Ścieżki z configu liczymy względem folderu panelu, a nie bieżącego katalogu."""
    if not sciezka:
        return None
    return sciezka if os.path.isabs(sciezka) else os.path.normpath(os.path.join(KATALOG, sciezka))


CFG = wczytaj_konfiguracje()
wczytaj_env(os.path.join(KATALOG, ".env"))
wczytaj_env(sciezka_wzgledna(CFG.get("plik_env_bota")))

PLIK_BAZY = os.environ.get("PANEL_BAZA") or sciezka_wzgledna(CFG["plik_bazy_bota"])
PLIK_HISTORII = os.environ.get("PANEL_HISTORIA") or os.path.join(KATALOG, "historia.json")
STREFA = ZoneInfo(CFG.get("strefa_czasowa", "Europe/Warsaw"))
RANGI = sorted(((int(prog), nazwa) for prog, nazwa in CFG["rangi"].items()), key=lambda r: r[0])

discord_cache = DiscordCache(
    token=os.environ.get("DISCORD_TOKEN"),
    plik_cache=os.path.join(KATALOG, "discord_cache.json"),
    co_ile_sekund=CFG.get("odswiezanie_discorda_sekundy", 600),
)
discord_cache.uruchom()

app = Flask(__name__)
# Za nginx: poprawny adres (https, domena) w linkach do podglądów
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

SERWER_INFO = CFG.get("serwer", {})


# ================= DANE =================

def wczytaj_baze():
    try:
        with open(PLIK_BAZY, encoding="utf-8") as f:
            dane = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return {k: v for k, v in dane.items() if k != "METADATA" and k.isdigit()}


def wczytaj_meta():
    try:
        with open(PLIK_BAZY, encoding="utf-8") as f:
            return json.load(f).get("METADATA", {})
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


MIESIACE = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec",
            "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień"]


def galeria_vip(meta):
    wynik = []
    for wpis in reversed(meta.get("vip_historia", [])):
        rok, mies = wpis["miesiac"].split("-")
        wynik.append({"miesiac": f"{MIESIACE[int(mies) - 1]} {rok}", "pkt": wpis.get("pkt"),
                      "id": wpis["id"], **discord_cache.czlonek(wpis["id"])})
    return wynik


def najblizsze_urodziny(baza, ile=6):
    dzis = datetime.now(STREFA).date()
    lista = []
    for uid, p in baza.items():
        u = p.get("urodziny")
        if not u:
            continue
        m, d = map(int, u.split("-"))
        for rok in (dzis.year, dzis.year + 1):
            try:
                kiedy = date(rok, m, d)
            except ValueError:  # 29.02 w roku nieprzestępnym
                kiedy = date(rok, 2, 28)
            if kiedy >= dzis:
                break
        czl = discord_cache.czlonek(uid)
        if czl["na_serwerze"]:
            lista.append({"id": uid, "data": f"{d}.{m:02d}", "za_dni": (kiedy - dzis).days, **czl})
    return sorted(lista, key=lambda x: x["za_dni"])[:ile]


def odznaki_uzytkownika(p, meta):
    zdobyte, do_zdobycia = [], []
    for o in meta.get("odznaki_katalog", []):
        if o["id"] in p.get("odznaki", {}):
            zdobyte.append({**o, "data": datetime.fromisoformat(p["odznaki"][o["id"]]).strftime("%d.%m.%Y")})
        else:
            ile = min(p.get(o["pole"], 0), o["prog"])
            do_zdobycia.append({**o, "ile": ile, "procent": round(ile / o["prog"] * 100)})
    return zdobyte, do_zdobycia


def ranga(xp):
    """Zwraca (nazwa, próg_od, próg_do) dla podanej liczby XP."""
    nazwa, od, do = "Brak rangi", 0, None
    for prog, n in RANGI:
        if xp >= prog:
            nazwa, od = n, prog
        elif do is None:
            do = prog
    return nazwa, od, do


def postep(xp, od, do):
    if do is None:
        return 100
    return max(0, min(100, round((xp - od) / (do - od) * 100)))


def seria_daily(p):
    """Seria liczy się tylko, jeśli ostatni bonus był dziś albo wczoraj."""
    dzis = datetime.now(STREFA).date()
    if p.get("daily_last") in (dzis.isoformat(), (dzis - timedelta(days=1)).isoformat()):
        return p.get("daily_streak", 0)
    return 0


def ranking(klucz):
    baza = wczytaj_baze()
    posortowani = sorted(
        ((uid, p) for uid, p in baza.items() if p.get(klucz, 0) > 0),
        key=lambda x: x[1].get(klucz, 0),
        reverse=True,
    )
    wynik = []
    for miejsce, (uid, p) in enumerate(posortowani, start=1):
        xp = p.get("xp", 0)
        nazwa_rangi, _, _ = ranga(xp)
        wynik.append({
            "miejsce": miejsce,
            "id": uid,
            **discord_cache.czlonek(uid),
            "punkty": p.get(klucz, 0),
            "xp": xp,
            "monthly_xp": p.get("monthly_xp", 0),
            "ranga": nazwa_rangi,
        })
    return wynik


def statystyki(baza):
    return {
        "aktywni": sum(1 for p in baza.values() if p.get("xp", 0) > 0),
        "xp_lacznie": sum(p.get("xp", 0) for p in baza.values()),
        "xp_miesiac": sum(p.get("monthly_xp", 0) for p in baza.values()),
    }


# ================= WIDOKI =================

@app.context_processor
def wspolne():
    return {"serwer": discord_cache.serwer(), "info": SERWER_INFO, "rok": date.today().year}


@app.template_filter("liczba")
def liczba(n):
    return f"{n:,}".replace(",", " ")


@app.route("/ranking")
def index():
    typ = "miesiac" if request.args.get("typ") == "miesiac" else "ogolny"
    klucz = "monthly_xp" if typ == "miesiac" else "xp"
    lista = ranking(klucz)
    return render_template(
        "index.html",
        typ=typ,
        podium=lista[:3],
        lista=lista,
        stat=statystyki(wczytaj_baze()),
    )


def wykres_profilu(user_id, xp):
    """Wykres XP z historii, uzupełniony o dzisiejszy stan (historia zapisuje się raz na dobę)."""
    punkty = historia.seria_uzytkownika(historia.wczytaj(PLIK_HISTORII), user_id)
    dzis = date.today().isoformat()
    if punkty and punkty[-1][0] == dzis:
        punkty[-1] = (dzis, xp)
    else:
        punkty.append((dzis, xp))
    return historia.wykres_liniowy(punkty, "XP")


@app.route("/u/<user_id>")
def profil(user_id):
    if not user_id.isdigit():
        abort(404)
    baza = wczytaj_baze()
    p = baza.get(user_id)
    if not p:
        abort(404)

    xp = p.get("xp", 0)
    nazwa_rangi, od, do = ranga(xp)
    miejsce = next((r["miejsce"] for r in ranking("xp") if r["id"] == user_id), None)
    miejsce_m = next((r["miejsce"] for r in ranking("monthly_xp") if r["id"] == user_id), None)

    return render_template(
        "profil.html",
        u={"id": user_id, **discord_cache.czlonek(user_id)},
        xp=xp,
        monthly_xp=p.get("monthly_xp", 0),
        ranga=nazwa_rangi,
        prog_do=do,
        brakuje=(do - xp) if do else 0,
        nastepna=next((n for prog, n in RANGI if prog == do), None),
        postep=postep(xp, od, do),
        miejsce=miejsce,
        miejsce_m=miejsce_m,
        seria=seria_daily(p),
        og_obraz=request.url_root.rstrip("/") + f"/u/{user_id}/karta.png?v={xp}",
        wykres=wykres_profilu(user_id, xp),
        odznaki=odznaki_uzytkownika(p, wczytaj_meta()),
    )


@app.route("/")
def o_serwerze():
    baza = wczytaj_baze()
    hist = historia.wczytaj(PLIK_HISTORII)
    # dzisiejszy stan na żywo (historia zapisuje się raz na dobę)
    hist[date.today().isoformat()] = {k: v.get("xp", 0) for k, v in baza.items() if v.get("xp", 0) > 0}
    seria = historia.seria_serwera(hist)
    return render_template(
        "serwer.html",
        stat=statystyki(baza),
        podium=ranking("xp")[:3],
        wykres_xp=historia.wykres_liniowy([(d, xp) for d, xp, _ in seria], "XP łącznie"),
        wykres_aktywni=historia.wykres_slupkowy([(d, a) for d, _, a in seria if a is not None], "aktywnych osób"),
        vipy=galeria_vip(wczytaj_meta()),
        urodziny=najblizsze_urodziny(baza),
    )


@app.route("/serwer")
def stary_adres_serwera():
    return redirect(url_for("o_serwerze"), code=301)


_karty = {}
_karty_lock = threading.Lock()


@app.route("/u/<user_id>/karta.png")
def karta_png(user_id):
    """Obrazek karty profilu do podglądów linków (cache w pamięci, odświeżany przy zmianie XP)."""
    if not user_id.isdigit():
        abort(404)
    p = wczytaj_baze().get(user_id)
    if not p:
        abort(404)
    xp = p.get("xp", 0)
    nazwa_rangi, od, do = ranga(xp)
    miejsce = next((r["miejsce"] for r in ranking("xp") if r["id"] == user_id), None)
    u = discord_cache.czlonek(user_id)
    klucz = (user_id, xp, p.get("monthly_xp", 0), miejsce, u["nazwa"], u["avatar"])

    with _karty_lock:
        gotowa = _karty.get(user_id)
    if not gotowa or gotowa[0] != klucz:
        try:
            avatar = requests.get(u["avatar"].replace("size=128", "size=256"), timeout=5).content
        except requests.RequestException:
            avatar = b""
        png = karta.rysuj(
            avatar, u["nazwa"], discord_cache.serwer().get("nazwa", ""), nazwa_rangi, xp,
            p.get("monthly_xp", 0), miejsce, postep(xp, od, do),
            next((n for prog, n in RANGI if prog == do), None), (do - xp) if do else 0, seria_daily(p),
        )
        gotowa = (klucz, png)
        with _karty_lock:
            if len(_karty) > 500:
                _karty.clear()
            _karty[user_id] = gotowa
    return Response(gotowa[1], mimetype="image/png", headers={"Cache-Control": "public, max-age=600"})


@app.route("/api/ranking")
def api_ranking():
    typ = "monthly_xp" if request.args.get("typ") == "miesiac" else "xp"
    return jsonify([
        {k: r[k] for k in ("miejsce", "id", "nazwa", "avatar", "xp", "monthly_xp", "ranga")}
        for r in ranking(typ)
    ])


@app.errorhandler(404)
def nie_znaleziono(_):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
