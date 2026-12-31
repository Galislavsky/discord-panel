"""Panel www z rankingiem XP dla bota na Discorda.

Czyta bazę bota (baza.json) tylko do odczytu – bot zapisuje ją atomowo
(plik tymczasowy + podmiana), więc strona nigdy nie trafi na uszkodzony plik.
"""

import json
import os
import secrets
import time
from functools import wraps
from urllib.parse import urlencode
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template, request, session,
                   url_for)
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

# Logowanie przez Discord (OAuth2) – włączone, gdy w .env jest DISCORD_CLIENT_SECRET i PANEL_SECRET_KEY
CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "")
app.secret_key = os.environ.get("PANEL_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("PANEL_HTTPS", "1") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)
API_BOTA = f"http://127.0.0.1:{CFG.get('port_api_bota', 8765)}"
TOKEN_API = os.environ.get("PANEL_API_TOKEN", "")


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


MIESIACE_DOPELNIACZ = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
                      "lipca", "sierpnia", "września", "października", "listopada", "grudnia"]


def nadchodzace_wydarzenia(meta, ile=5):
    """Wydarzenia ogłoszone przez bota (/wydarzenie), które jeszcze się nie odbyły."""
    gid = discord_cache.serwer().get("id")
    wynik = []
    for msg_id, w in meta.get("wydarzenia", {}).items():
        if w.get("odwolane") or w.get("zakonczone"):
            continue
        try:
            start = datetime.fromisoformat(w["start"])
        except (KeyError, ValueError):
            continue
        teraz = datetime.now(start.tzinfo)  # strefa serwera Discorda zapisana przez bota
        if start < teraz - timedelta(hours=2):
            continue
        dni = (start.date() - teraz.date()).days
        kiedy = "dziś" if dni == 0 else "jutro" if dni == 1 else \
            f"{DNI_TYGODNIA[start.weekday()].lower()}, {start.day} {MIESIACE_DOPELNIACZ[start.month - 1]}"
        wynik.append({"tytul": w.get("tytul", ""), "opis": w.get("opis", ""), "start": start,
                      "kiedy": kiedy, "godzina": start.strftime("%H:%M"), "dzien": start.day,
                      "miesiac": MIESIACE_DOPELNIACZ[start.month - 1][:3], "zapisani": len(w.get("tak", [])),
                      "moze": len(w.get("moze", [])), "trwa": start <= teraz,
                      "link": f"https://discord.com/channels/{gid}/{w.get('kanal')}/{msg_id}" if gid else None})
    return sorted(wynik, key=lambda x: x["start"])[:ile]


DNI_TYGODNIA = ["Poniedziałek", "Wtorek", "Środa", "Czwartek", "Piątek", "Sobota", "Niedziela"]


def mapa_aktywnosci(meta, dni=28):
    """Średnia aktywność w danym dniu tygodnia i godzinie z ostatnich `dni` dni.
    Wynik: wiersze (dzień tygodnia) z 24 komórkami {w, v, poziom 0–4} + najaktywniejsza pora."""
    akt = meta.get("aktywnosc", {})
    od = (date.today() - timedelta(days=dni)).isoformat()
    sumy = [[[0, 0] for _ in range(24)] for _ in range(7)]
    ile_dni = [0] * 7
    for dzien, wpis in akt.items():
        if dzien < od:
            continue
        try:
            dt = date.fromisoformat(dzien)
        except ValueError:
            continue
        ile_dni[dt.weekday()] += 1
        for h in range(24):
            sumy[dt.weekday()][h][0] += wpis.get("w", [0] * 24)[h]
            sumy[dt.weekday()][h][1] += wpis.get("v", [0] * 24)[h]
    if sum(ile_dni) < 3:
        return None  # za mało danych
    komorki = []
    for d in range(7):
        n = max(ile_dni[d], 1)
        komorki.append([{"w": sumy[d][h][0] / n, "v": sumy[d][h][1] / n / 60} for h in range(24)])
    # wynik: wiadomości + osoby na voice (1 osoba przez godzinę ≈ 10 wiadomości)
    wynik = lambda k: k["w"] + k["v"] * 10
    najwiecej = max(wynik(k) for wiersz in komorki for k in wiersz) or 1
    for wiersz in komorki:
        for k in wiersz:
            w = wynik(k)
            k["poziom"] = 0 if w == 0 else min(4, 1 + int(w * 4 / najwiecej * 0.999))
    d, h = max(((d, h) for d in range(7) for h in range(24)), key=lambda x: wynik(komorki[x[0]][x[1]]))
    return {"wiersze": [(DNI_TYGODNIA[i], komorki[i]) for i in range(7)],
            "szczyt": f"{DNI_TYGODNIA[d].lower()}, {h}:00–{(h + 1) % 24}:00", "dni": sum(ile_dni)}


def najblizsze_urodziny(baza, ile=6):
    dzis = datetime.now(STREFA).date()
    lista = []
    for uid, p in baza.items():
        u = p.get("urodziny")
        if not u or p.get("ukryty"):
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
    """Ranking bez osób ukrytych i bez tych, które opuściły serwer (ich XP zostaje w bazie bota)."""
    baza = wczytaj_baze()
    filtruj = discord_cache.zna_czlonkow()
    posortowani = sorted(
        ((uid, p) for uid, p in baza.items() if p.get(klucz, 0) > 0 and not p.get("ukryty")
         and (not filtruj or discord_cache.czlonek(uid)["na_serwerze"])),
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

# Strony z danymi członków nie trafiają do wyszukiwarek (nicki, wiadomości, ustawienia)
BEZ_INDEKSOWANIA = {"profil", "karta_png", "najlepsze", "konto", "admin", "historia_kar", "logowanie",
                    "logowanie_powrot"}


@app.after_request
def naglowki_seo(odp):
    if request.endpoint in BEZ_INDEKSOWANIA:
        odp.headers["X-Robots-Tag"] = "noindex, follow"
    return odp


@app.route("/robots.txt")
def robots():
    tresc = ("User-agent: *\nDisallow: /u/\nDisallow: /konto\nDisallow: /admin\nDisallow: /logowanie\n"
             f"Disallow: /api/\n\nSitemap: {url_for('mapa_strony', _external=True)}\n")
    return Response(tresc, mimetype="text/plain")


@app.route("/sitemap.xml")
def mapa_strony():
    dzis = date.today().isoformat()
    adresy = [(url_for("o_serwerze", _external=True), "daily", "1.0"),
              (url_for("index", _external=True), "daily", "0.8"),
              (url_for("index", typ="miesiac", _external=True), "daily", "0.6")]
    wpisy = "".join(f"<url><loc>{u}</loc><lastmod>{dzis}</lastmod><changefreq>{c}</changefreq><priority>{p}</priority></url>"
                    for u, c, p in adresy)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{wpisy}</urlset>')
    return Response(xml, mimetype="application/xml")


def dane_strukturalne(faq, tworca=None):
    """JSON-LD dla Google: strona, organizacja (nazwa, logo, linki) i FAQ."""
    srv = discord_cache.serwer()
    nazwa = srv.get("nazwa") or "Serwer Discord"
    adres = url_for("o_serwerze", _external=True)
    profile = [x for x in (SERWER_INFO.get("zaproszenie"), (tworca or {}).get("kanal_yt"),
                           f"https://twitch.tv/{tworca['twitch_login']}" if (tworca or {}).get("twitch_login") else None) if x]
    grafy = [
        {"@type": "WebSite", "name": nazwa, "url": adres, "inLanguage": "pl-PL"},
        {"@type": "Organization", "name": nazwa, "url": adres, **({"logo": srv["ikona"]} if srv.get("ikona") else {}),
         **({"sameAs": profile} if profile else {}), **({"description": SERWER_INFO["opis"]} if SERWER_INFO.get("opis") else {})},
    ]
    if faq:
        grafy.append({"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": p, "acceptedAnswer": {"@type": "Answer", "text": o}} for p, o in faq]})
    return json.dumps({"@context": "https://schema.org", "@graph": grafy}, ensure_ascii=False).replace("</", "<\\/")


def pytania_faq():
    nazwa = discord_cache.serwer().get("nazwa") or "serwer"
    komendy = SERWER_INFO.get("kanal_komend") or "kanale z komendami"
    return [
        (f"Jak dołączyć do {nazwa}?",
         "Kliknij przycisk „Dołącz do serwera” na tej stronie – otworzy się zaproszenie na Discordzie. "
         "Konto Discord jest darmowe, a serwer działa na komputerze, telefonie i w przeglądarce."),
        ("Co robimy na serwerze?",
         "Luźne rozmowy na czacie i kanałach głosowych, wspólne granie, wydarzenia z zapisami, losowania, "
         "ankiety, muzyka i transmisje na żywo. Każdy może też założyć własny pokój głosowy."),
        ("Jak zdobywać XP i rangi?",
         "XP zdobywasz za pisanie na czacie i rozmowy na kanałach głosowych z innymi osobami. Wraz z XP rosną rangi – "
         f"od Nowicjusza aż po Mistrza – a co miesiąc najaktywniejsza osoba dostaje rangę VIP. Sprawdź /profil na {komendy}."),
        ("Czy serwer jest darmowy?", "Tak, dołączenie i wszystkie funkcje serwera są całkowicie darmowe."),
        ("Jakie są zasady?",
         "Szanujemy się nawzajem, nie spamujemy i nie reklamujemy innych serwerów. Pełny regulamin jest na kanale z regulaminem, "
         "a o porządek dba administracja i automoderacja."),
    ]


@app.context_processor
def wspolne():
    return {"serwer": discord_cache.serwer(), "info": SERWER_INFO, "rok": date.today().year,
            "ja": session.get("ja"), "logowanie_wlaczone": bool(CLIENT_SECRET),
            "noindex": request.endpoint in BEZ_INDEKSOWANIA, "google_weryfikacja": CFG.get("google_site_verification", ""), "csrf": token_csrf() if session.get("ja") else ""}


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
    if not p or (p.get("ukryty") and zalogowany_id() != user_id):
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
        ukryty=bool(p.get("ukryty")),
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
        mapa=mapa_aktywnosci(wczytaj_meta()),
        wydarzenia=nadchodzace_wydarzenia(wczytaj_meta()),
        na_voice=kto_na_voice(baza),
        tworca=sekcja_tworcy(),
        faq=pytania_faq(),
        jsonld=dane_strukturalne(pytania_faq(), sekcja_tworcy()),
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
    if not p or p.get("ukryty"):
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


# ================= LOGOWANIE PRZEZ DISCORD =================

DISCORD_API = "https://discord.com/api/v10"
_client_id = None
_admini = {}  # user_id -> (czy_admin, kiedy_sprawdzono)
UPRAWNIENIA_ADMINA = 0x8 | 0x20  # Administrator lub Zarządzanie serwerem


def zapytanie_bota(metoda, sciezka, **kwargs):
    """Zapytanie do Discord API z tokenem bota."""
    r = requests.request(metoda, f"{DISCORD_API}{sciezka}", timeout=10,
                         headers={"Authorization": f"Bot {os.environ.get('DISCORD_TOKEN', '')}"}, **kwargs)
    r.raise_for_status()
    return r.json()


def client_id():
    """ID aplikacji = ID bota, więc nie trzeba go wpisywać do configu."""
    global _client_id
    if not _client_id:
        _client_id = os.environ.get("DISCORD_CLIENT_ID") or zapytanie_bota("GET", "/oauth2/applications/@me")["id"]
    return _client_id


def adres_powrotu():
    return url_for("logowanie_powrot", _external=True)


def zalogowany_id():
    ja = session.get("ja")
    return ja["id"] if ja else None


def czy_admin(user_id):
    """Właściciel serwera albo rola z uprawnieniem Administrator / Zarządzanie serwerem (cache 5 min)."""
    zapis = _admini.get(user_id)
    if zapis and time.time() - zapis[1] < 300:
        return zapis[0]
    wynik = False
    try:
        gid = discord_cache.serwer().get("id")
        if gid:
            g = zapytanie_bota("GET", f"/guilds/{gid}")
            if g.get("owner_id") == user_id:
                wynik = True
            else:
                czlonek = zapytanie_bota("GET", f"/guilds/{gid}/members/{user_id}")
                role = {r["id"]: int(r["permissions"]) for r in g.get("roles", [])}
                uprawnienia = role.get(gid, 0)  # @everyone
                for rid in czlonek.get("roles", []):
                    uprawnienia |= role.get(rid, 0)
                wynik = bool(uprawnienia & UPRAWNIENIA_ADMINA)
    except requests.RequestException:
        wynik = False
    _admini[user_id] = (wynik, time.time())
    return wynik


def token_csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def sprawdz_csrf():
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "")):
        abort(400)


def wymaga_logowania(f):
    @wraps(f)
    def opakowanie(*args, **kwargs):
        if not zalogowany_id():
            return redirect(url_for("logowanie", dalej=request.path))
        return f(*args, **kwargs)
    return opakowanie


def wymaga_admina(f):
    @wraps(f)
    @wymaga_logowania
    def opakowanie(*args, **kwargs):
        if not czy_admin(zalogowany_id()):
            abort(403)
        return f(*args, **kwargs)
    return opakowanie


def bezpieczny_powrot(sciezka):
    return sciezka if sciezka and sciezka.startswith("/") and not sciezka.startswith("//") else url_for("konto")


@app.route("/logowanie")
def logowanie():
    if not CLIENT_SECRET:
        abort(404)
    session["oauth_stan"] = secrets.token_urlsafe(24)
    session["dalej"] = bezpieczny_powrot(request.args.get("dalej"))
    parametry = {"client_id": client_id(), "redirect_uri": adres_powrotu(), "response_type": "code",
                 "scope": "identify", "state": session["oauth_stan"], "prompt": "none"}
    return redirect("https://discord.com/oauth2/authorize?" + urlencode(parametry))


@app.route("/logowanie/powrot")
def logowanie_powrot():
    stan = session.pop("oauth_stan", None)
    if not CLIENT_SECRET or not stan or request.args.get("state") != stan or not request.args.get("code"):
        flash("Logowanie przerwane. Spróbuj jeszcze raz.", "blad")
        return redirect(url_for("o_serwerze"))
    try:
        token = requests.post(f"{DISCORD_API}/oauth2/token", timeout=10, data={
            "grant_type": "authorization_code", "code": request.args["code"], "redirect_uri": adres_powrotu(),
        }, auth=(client_id(), CLIENT_SECRET))
        token.raise_for_status()
        u = requests.get(f"{DISCORD_API}/users/@me", timeout=10,
                         headers={"Authorization": f"Bearer {token.json()['access_token']}"})
        u.raise_for_status()
        u = u.json()
    except (requests.RequestException, KeyError):
        flash("Nie udało się zalogować przez Discord. Spróbuj ponownie.", "blad")
        return redirect(url_for("o_serwerze"))
    dalej = session.pop("dalej", None)
    session.clear()  # nowa sesja po zalogowaniu
    session.permanent = True
    czl = discord_cache.czlonek(u["id"])
    session["ja"] = {"id": u["id"], "nazwa": czl["nazwa"] if czl["na_serwerze"] else (u.get("global_name") or u["username"]),
                     "avatar": czl["avatar"]}
    _admini.pop(u["id"], None)
    session["admin"] = czy_admin(u["id"])
    return redirect(bezpieczny_powrot(dalej))


@app.route("/wyloguj", methods=["POST"])
def wyloguj():
    sprawdz_csrf()
    session.clear()
    return redirect(url_for("o_serwerze"))


def do_bota(metoda, sciezka, dane=None, timeout=8):
    """Zmiany w bazie robi bot (lokalne API), żeby strona i bot nie nadpisywały sobie danych."""
    if not TOKEN_API:
        return None, "Brak połączenia z botem (PANEL_API_TOKEN)."
    try:
        r = requests.request(metoda, f"{API_BOTA}{sciezka}", json=dane, timeout=timeout, headers={"X-Token": TOKEN_API})
        wynik = r.json()
    except (requests.RequestException, ValueError):
        return None, "Bot nie odpowiada – spróbuj za chwilę."
    if r.status_code != 200:
        return None, wynik.get("blad", "Błąd bota.")
    return wynik, None


@app.route("/konto", methods=["GET", "POST"])
@wymaga_logowania
def konto():
    uid = zalogowany_id()
    if request.method == "POST":
        sprawdz_csrf()
        data = request.form.get("urodziny", "").strip()
        _, blad = do_bota("POST", "/ustawienia", {
            "user_id": uid, "urodziny": data, "ukryty": request.form.get("ukryty") == "1"})
        flash(blad or "Zapisano ustawienia.", "blad" if blad else "ok")
        return redirect(url_for("konto"))
    p = wczytaj_baze().get(uid, {})
    urodziny = ""
    if p.get("urodziny"):
        m, d = p["urodziny"].split("-")
        urodziny = f"{int(d)}.{m}"
    xp = p.get("xp", 0)
    return render_template("konto.html", p=p, xp=xp, ranga=ranga(xp)[0], urodziny=urodziny,
                           ukryty=bool(p.get("ukryty")), admin=czy_admin(uid))


@app.route("/admin", methods=["GET", "POST"])
@wymaga_admina
def admin():
    ja = session["ja"]
    if request.method == "POST":
        sprawdz_csrf()
        akcja = request.form.get("akcja")
        if akcja == "ogloszenie":
            wynik, blad = do_bota("POST", "/ogloszenie", {"tresc": request.form.get("tresc", ""), "autor": ja["nazwa"]})
            komunikat = f"Ogłoszenie wysłane na #{wynik['kanal']}." if wynik else None
        elif akcja == "xp":
            try:
                zmiana = int(request.form.get("zmiana", "0"))
                uid = str(int(request.form.get("user_id", "")))
            except ValueError:
                zmiana, uid = 0, None
            if not uid or not zmiana or abs(zmiana) > 1_000_000:
                wynik, blad = None, "Wybierz osobę i podaj liczbę XP (np. 500 albo -200)."
            else:
                wynik, blad = do_bota("POST", "/xp", {"user_id": uid, "zmiana": zmiana, "autor": ja["nazwa"],
                                                      "miesieczne": request.form.get("miesieczne") == "1"})
            komunikat = (f"{discord_cache.czlonek(uid)['nazwa']}: {zmiana:+} XP (teraz {wynik['xp']} XP)."
                         if wynik else None)
        elif akcja == "reset_ostrzezen":
            wynik, blad = do_bota("POST", "/ostrzezenia", {"user_id": request.form.get("user_id", "0")})
            komunikat = "Wyzerowano ostrzeżenia." if wynik else None
        else:
            abort(400)
        flash(blad or komunikat, "blad" if blad else "ok")
        return redirect(url_for("admin"))

    zdrowie, blad_bota = do_bota("GET", "/zdrowie")
    ostrz, _ = do_bota("GET", "/ostrzezenia")
    kary_bota, _ = do_bota("GET", "/kary")
    kary = [{**k, **{"osoba": discord_cache.czlonek(k["id"])}} for k in (kary_bota or {}).get("kary", [])[:25]]
    ostrzezenia = sorted(({"id": k, "liczba": v, **discord_cache.czlonek(k)}
                          for k, v in (ostrz or {}).get("ostrzezenia", {}).items()), key=lambda x: -x["liczba"])
    baza = wczytaj_baze()
    osoby = sorted(({"id": k, "xp": v.get("xp", 0), **discord_cache.czlonek(k)} for k, v in baza.items()),
                   key=lambda x: x["nazwa"].lower())
    if zdrowie:
        sekundy = int(time.time() - zdrowie["dziala_od"])
        zdrowie["czas"] = f"{sekundy // 86400} d {sekundy % 86400 // 3600} h {sekundy % 3600 // 60} min"
    return render_template("admin.html", zdrowie=zdrowie, blad_bota=blad_bota, ostrzezenia=ostrzezenia,
                           osoby=osoby, stat=statystyki(baza), kary=kary)


# ================= NA ŻYWO: VOICE I TWÓRCA =================

_pamiec_bota = {}  # ścieżka API bota -> (czas, dane)


def z_bota(sciezka, ttl):
    """Dane z lokalnego API bota z krótką pamięcią podręczną – strona nie czeka, gdy bot nie odpowiada."""
    zapis = _pamiec_bota.get(sciezka)
    if zapis and time.time() - zapis[0] < ttl:
        return zapis[1]
    dane, _ = do_bota("GET", sciezka, timeout=2)
    _pamiec_bota[sciezka] = (time.time(), dane)
    return dane


def kto_na_voice(baza):
    """Publiczne kanały głosowe z osobami; osoby ukryte w ustawieniach liczymy bez pokazywania."""
    dane = z_bota("/voice", 20)
    if dane is None:
        return None
    kanaly = []
    for k in dane.get("kanaly", []):
        widoczni = [o for o in k["osoby"] if not baza.get(o["id"], {}).get("ukryty")]
        kanaly.append({"nazwa": k["nazwa"], "osoby": widoczni, "ukrytych": len(k["osoby"]) - len(widoczni)})
    return {"kanaly": kanaly, "razem": sum(len(k["osoby"]) + k["ukrytych"] for k in kanaly)}


def sekcja_tworcy():
    dane = z_bota("/tworca", 60)
    if not dane or not (dane.get("twitch_login") or dane.get("youtube") or dane.get("youtube_live", {}).get("live")
                        or (dane.get("platforma") != "twitch" and dane.get("youtube_kanal"))):
        return None
    filmy = [{**f, "link": f"https://www.youtube.com/watch?v={f['id']}",
              "miniatura": f"https://i.ytimg.com/vi/{f['id']}/mqdefault.jpg"} for f in dane.get("youtube", [])]
    twitch = dane.get("twitch") or {}
    return {"twitch_login": dane.get("twitch_login"), "live": twitch.get("live"), "twitch": twitch, "filmy": filmy,
            "platforma": dane.get("platforma", "twitch"), "yt_live": dane.get("youtube_live") or {},
            "kanal_yt": f"https://www.youtube.com/channel/{dane['youtube_kanal']}" if dane.get("youtube_kanal") else None}


# ================= HALL OF FAME =================

@app.route("/najlepsze")
def najlepsze():
    baza = wczytaj_baze()
    sortuj = request.args.get("sort", "nowe")
    wpisy = []
    for msg_id, w in wczytaj_meta().get("starboard", {}).items():
        if "tresc" not in w or baza.get(str(w.get("autor")), {}).get("ukryty"):
            continue  # starsze wpisy bez treści i osoby ukryte w ustawieniach nie trafiają na stronę
        wpisy.append({**w, "osoba": discord_cache.czlonek(w["autor"])})
    wpisy.sort(key=lambda w: (w.get("gwiazdki", 0), w["data"]) if sortuj == "gwiazdki" else w["data"], reverse=True)
    return render_template("najlepsze.html", wpisy=wpisy[:100], sortuj=sortuj)


# ================= HISTORIA KAR (ADMIN) =================

@app.route("/admin/kary")
@wymaga_admina
def historia_kar():
    wszystkie = list(reversed(wczytaj_meta().get("kary", [])))
    osoba, rodzaj = request.args.get("osoba", ""), request.args.get("typ", "")
    try:
        strona = max(1, int(request.args.get("strona", 1)))
    except ValueError:
        strona = 1
    lista = [k for k in wszystkie if (not osoba or k["id"] == osoba) and (not rodzaj or k["typ"] == rodzaj)]
    na_strone = 50
    stron = max(1, (len(lista) + na_strone - 1) // na_strone)
    strona = min(strona, stron)
    kary = [{**k, "osoba": discord_cache.czlonek(k["id"])} for k in lista[(strona - 1) * na_strone:strona * na_strone]]
    ukarani = {}
    for k in wszystkie:
        ukarani[k["id"]] = ukarani.get(k["id"], 0) + 1
    osoby = sorted(({"id": i, "liczba": n, **discord_cache.czlonek(i)} for i, n in ukarani.items()),
                   key=lambda o: o["nazwa"].lower())
    wyciszen = sum(1 for k in lista if k["minuty"])
    return render_template("kary.html", kary=kary, osoby=osoby, osoba=osoba, typ=rodzaj, strona=strona, stron=stron,
                           razem=len(lista), wyciszen=wyciszen, minut=sum(k["minuty"] for k in lista))


@app.errorhandler(403)
def brak_dostepu(_):
    return render_template("404.html", kod=403, komunikat="Ta strona jest tylko dla administracji serwera."), 403


@app.errorhandler(404)
def nie_znaleziono(_):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
