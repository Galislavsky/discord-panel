"""Generowanie karty profilu (PNG 1200×630) do podglądów linków na Discordzie i w innych serwisach."""

import io
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps

SCIEZKI_CZCIONEK = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]

TLO = (17, 18, 20)
PANEL = (30, 31, 34)
PASEK_TLO = (43, 45, 49)
AKCENT = (88, 101, 242)
BIALY = (242, 243, 245)
SZARY = (165, 169, 177)


def czcionka(rozmiar):
    for sciezka in SCIEZKI_CZCIONEK:
        if os.path.exists(sciezka):
            return ImageFont.truetype(sciezka, rozmiar)
    return ImageFont.load_default(size=rozmiar)


def skroc(draw, tekst, font, max_szer):
    if draw.textlength(tekst, font=font) <= max_szer:
        return tekst
    while tekst and draw.textlength(tekst + "…", font=font) > max_szer:
        tekst = tekst[:-1]
    return tekst + "…"


def okragly_avatar(avatar_bytes, rozmiar, litera):
    try:
        avatar = ImageOps.fit(Image.open(io.BytesIO(avatar_bytes)).convert("RGBA"), (rozmiar, rozmiar))
    except Exception:
        avatar = Image.new("RGBA", (rozmiar, rozmiar), (*AKCENT, 255))
        d = ImageDraw.Draw(avatar)
        f = czcionka(int(rozmiar * 0.45))
        d.text((rozmiar / 2, rozmiar / 2), litera, font=f, fill=BIALY, anchor="mm")
    maska = Image.new("L", (rozmiar, rozmiar), 0)
    ImageDraw.Draw(maska).ellipse((0, 0, rozmiar, rozmiar), fill=255)
    return avatar, maska


def liczba(n):
    return f"{n:,}".replace(",", " ")


def rysuj(avatar_bytes, nazwa, serwer, ranga, xp, monthly_xp, miejsce, postep, nastepna, brakuje, seria):
    W, H = 1200, 630
    img = Image.new("RGB", (W, H), TLO)
    d = ImageDraw.Draw(img)

    # karta z akcentem po lewej
    d.rounded_rectangle((40, 40, W - 40, H - 40), radius=36, fill=PANEL)
    d.rounded_rectangle((40, 40, 58, H - 40), radius=9, fill=AKCENT)

    # avatar
    rozm = 210
    ax, ay = 110, 100
    d.ellipse((ax - 9, ay - 9, ax + rozm + 9, ay + rozm + 9), fill=AKCENT)
    avatar, maska = okragly_avatar(avatar_bytes, rozm, (nazwa or "?")[0].upper())
    img.paste(avatar, (ax, ay), maska)

    f_xl, f_l, f_m, f_s = czcionka(64), czcionka(40), czcionka(32), czcionka(26)
    x0 = ax + rozm + 60
    prawa = W - 100

    # miejsce w rankingu
    if miejsce:
        tekst = f"#{miejsce}"
        d.text((prawa, 110), tekst, font=czcionka(80), fill=AKCENT, anchor="ra")
        d.text((prawa, 200), "MIEJSCE", font=f_s, fill=SZARY, anchor="ra")

    d.text((x0, 105), skroc(d, nazwa, f_xl, prawa - x0 - 200), font=f_xl, fill=BIALY)
    d.text((x0, 188), f"Ranga: {ranga}", font=f_l, fill=SZARY)
    d.text((x0, 246), skroc(d, serwer, f_m, prawa - x0), font=f_m, fill=AKCENT)

    # pasek postępu
    by, bh = 430, 38
    d.rounded_rectangle((110, by, prawa, by + bh), radius=bh // 2, fill=PASEK_TLO)
    if postep > 0:
        koniec = 110 + max(bh, int((prawa - 110) * postep / 100))
        d.rounded_rectangle((110, by, koniec, by + bh), radius=bh // 2, fill=AKCENT)
    d.text((110, by - 48), f"{liczba(xp)} XP", font=f_m, fill=BIALY)
    opis = f"{liczba(brakuje)} XP do rangi {nastepna}" if nastepna else "Najwyższa ranga"
    d.text((prawa, by - 46), opis, font=f_s, fill=SZARY, anchor="ra")

    # dolne statystyki
    dol = f"W tym miesiącu: {liczba(monthly_xp)} pkt"
    if seria:
        dol += f"     Seria daily: {seria} dni"
    d.text((110, by + bh + 40), dol, font=f_s, fill=SZARY)

    bufor = io.BytesIO()
    img.save(bufor, "PNG", optimize=True)
    return bufor.getvalue()
