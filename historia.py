"""Dzienna historia XP i wykresy SVG.

Historia to lekki plik JSON: {"RRRR-MM-DD": {"id_uzytkownika": xp, ...}, ...}.
Uruchomione jako skrypt dopisuje dzisiejszy stan bazy (np. z crona raz dziennie)
i potrafi zaimportować starsze dni z kopii bazy bota.
"""

import glob
import json
import os
import re
import sys
from datetime import date
from html import escape


def wczytaj(plik):
    try:
        with open(plik, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def zapisz(plik, historia):
    tmp = plik + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(historia, f, separators=(",", ":"))
    os.replace(tmp, plik)


def migawka(plik_bazy):
    with open(plik_bazy, encoding="utf-8") as f:
        baza = json.load(f)
    return {k: v.get("xp", 0) for k, v in baza.items() if k.isdigit() and v.get("xp", 0) > 0}


# ================= DANE DO WYKRESÓW =================

def seria_uzytkownika(historia, user_id, dni=30):
    """[(data, xp)] dla jednej osoby – ostatnie `dni` dni z danymi."""
    punkty = [(d, h[user_id]) for d, h in sorted(historia.items()) if user_id in h]
    return punkty[-dni:]


def seria_serwera(historia, dni=30):
    """[(data, łączne_xp, aktywne_osoby)] – aktywna = przybyło jej XP od poprzedniego dnia."""
    wynik, poprzedni = [], None
    for d, h in sorted(historia.items()):
        aktywni = sum(1 for uid, xp in h.items() if poprzedni is not None and xp > poprzedni.get(uid, 0))
        wynik.append((d, sum(h.values()), aktywni if poprzedni is not None else None))
        poprzedni = h
    return wynik[-dni:]


# ================= WYKRES SVG =================

def _etykieta_daty(d):
    r, m, dz = d.split("-")
    return f"{int(dz)}.{m}"


def _skrot(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + " mln"
    if n >= 10_000:
        return f"{n / 1000:.0f} tys."
    if n >= 1000:
        return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + " tys."
    return str(n)


def wykres_liniowy(punkty, jednostka="XP", szer=880, wys=260):
    """Wykres liniowy z wypełnieniem. punkty: [(data 'RRRR-MM-DD', wartość)]. Zwraca kod SVG."""
    if len(punkty) < 2:
        return None
    ml, mr, mt, mb = 64, 18, 18, 34
    w, h = szer - ml - mr, wys - mt - mb
    wartosci = [v for _, v in punkty]
    lo, hi = min(wartosci), max(wartosci)
    if hi == lo:
        lo, hi = lo - 1, hi + 1
    zapas = (hi - lo) * 0.08
    lo, hi = max(0, lo - zapas), hi + zapas

    def x(i):
        return ml + w * i / (len(punkty) - 1)

    def y(v):
        return mt + h * (1 - (v - lo) / (hi - lo))

    linia = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, (_, v) in enumerate(punkty))
    pole = f"{x(0):.1f},{mt + h:.1f} {linia} {x(len(punkty) - 1):.1f},{mt + h:.1f}"

    czesci = [f'<svg viewBox="0 0 {szer} {wys}" class="wykres" role="img" aria-label="Wykres: {escape(jednostka)}">']
    for k in range(4):  # linie siatki i podpisy osi Y
        v = lo + (hi - lo) * k / 3
        yy = y(v)
        czesci.append(f'<line x1="{ml}" x2="{szer - mr}" y1="{yy:.1f}" y2="{yy:.1f}" class="wykres__siatka"/>')
        czesci.append(f'<text x="{ml - 8}" y="{yy + 4:.1f}" class="wykres__os" text-anchor="end">{_skrot(round(v))}</text>')
    krok = max(1, len(punkty) // 7)  # podpisy osi X – maks. ~7
    for i in range(0, len(punkty), krok):
        czesci.append(f'<text x="{x(i):.1f}" y="{wys - 10}" class="wykres__os" text-anchor="middle">{_etykieta_daty(punkty[i][0])}</text>')
    czesci.append(f'<polygon points="{pole}" class="wykres__pole"/>')
    czesci.append(f'<polyline points="{linia}" class="wykres__linia"/>')
    for i, (d, v) in enumerate(punkty):
        czesci.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3.5" class="wykres__punkt">'
                      f'<title>{_etykieta_daty(d)}: {v:,} {escape(jednostka)}'.replace(",", " ") + '</title></circle>')
    czesci.append("</svg>")
    return "".join(czesci)


def wykres_slupkowy(punkty, jednostka="", szer=880, wys=200):
    """Wykres słupkowy. punkty: [(data, wartość)]. Zwraca kod SVG."""
    if len(punkty) < 2:
        return None
    ml, mr, mt, mb = 40, 18, 14, 34
    w, h = szer - ml - mr, wys - mt - mb
    hi = max(1, max(v for _, v in punkty))
    sz = w / len(punkty)
    czesci = [f'<svg viewBox="0 0 {szer} {wys}" class="wykres" role="img" aria-label="Wykres: {escape(jednostka)}">']
    for k in range(3):
        v = hi * k / 2
        yy = mt + h * (1 - v / hi)
        czesci.append(f'<line x1="{ml}" x2="{szer - mr}" y1="{yy:.1f}" y2="{yy:.1f}" class="wykres__siatka"/>')
        czesci.append(f'<text x="{ml - 8}" y="{yy + 4:.1f}" class="wykres__os" text-anchor="end">{round(v)}</text>')
    krok = max(1, len(punkty) // 7)
    for i, (d, v) in enumerate(punkty):
        wy = h * v / hi
        x0 = ml + sz * i + sz * 0.18
        czesci.append(f'<rect x="{x0:.1f}" y="{mt + h - wy:.1f}" width="{sz * 0.64:.1f}" height="{max(wy, 1):.1f}" rx="4" class="wykres__slupek">'
                      f'<title>{_etykieta_daty(d)}: {v} {escape(jednostka)}</title></rect>')
        if i % krok == 0:
            czesci.append(f'<text x="{x0 + sz * 0.32:.1f}" y="{wys - 10}" class="wykres__os" text-anchor="middle">{_etykieta_daty(d)}</text>')
    czesci.append("</svg>")
    return "".join(czesci)


# ================= ZBIERANIE (cron) =================

if __name__ == "__main__":
    # Użycie: python historia.py <baza.json> <historia.json> [katalog_kopii_do_importu]
    plik_bazy, plik_historii = sys.argv[1], sys.argv[2]
    historia = wczytaj(plik_historii)

    if len(sys.argv) > 3:  # import starszych dni z kopii bazy (baza-RRRR-MM-DD.json)
        for kopia in sorted(glob.glob(os.path.join(sys.argv[3], "baza-*.json"))):
            m = re.search(r"baza-(\d{4}-\d{2}-\d{2})\.json$", kopia)
            if m and m.group(1) not in historia:
                historia[m.group(1)] = migawka(kopia)
                print("zaimportowano", m.group(1))

    historia[date.today().isoformat()] = migawka(plik_bazy)
    zapisz(plik_historii, historia)
    print(f"historia: {len(historia)} dni, dziś {len(historia[date.today().isoformat()])} osób")
