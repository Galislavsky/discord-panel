🇬🇧 [English version](README.md) | 🇵🇱 **Polski**

# Discord Bot – panel www

[![CI](https://github.com/Galislavsky/discord-panel/actions/workflows/ci.yml/badge.svg)](https://github.com/Galislavsky/discord-panel/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)

Panel www dla mojego [bota na Discorda](https://github.com/Galislavsky/discord-bot), napisany w Pythonie we Flasku.
Rankingi, profile z odznakami, logowanie przez Discord, panel admina i monitoring serwera.

## Zrzuty ekranu

<sub>Wszystkie zrzuty pokazują zmyślone dane przykładowe.</sub>

| Strona główna | Wykresy i mapa aktywności |
|---|---|
| ![Strona główna](docs/strona-glowna.png) | ![Aktywność](docs/aktywnosc.png) |
| **Profil z odznakami** | **Ranking** |
| ![Profil](docs/profil.png) | ![Ranking](docs/ranking.png) |
| **Panel admina** (logowanie przez Discord) | **Wydarzenia, galeria VIP-ów i urodziny** |
| ![Panel admina](docs/panel-admina.png) | ![Wydarzenia i galeria VIP](docs/vip-urodziny.png) |

<p>
  <img src="docs/telefon.png" alt="Widok na telefonie" width="260">
  &nbsp;
  <img src="docs/karta-podglad.png" alt="Podgląd linku" width="480">
</p>

<sub>Widok na telefonie i obrazek generowany do podglądów linków na Discordzie (Open Graph).</sub>

## Funkcje

- **Ranking ogólny** (`/ranking`) – podium top 3 i pełna lista z rangami
- **Ranking miesięczny** – wyścig o rangę VIP
- **Profile członków** – XP, ranga, pasek postępu do następnej rangi, punkty miesięczne, seria `!daily`, odznaki z postępem
- **Galeria VIP-ów** – wszyscy dotychczasowi „użytkownicy miesiąca”
- **Najbliższe urodziny** – kolejne urodziny osób, które ustawiły datę w bocie
- **Na żywo na stronie głównej** – kto teraz siedzi na którym kanale głosowym (wyciszony / streamuje), status transmisji na YouTube lub Twitchu i ostatnie filmy z YouTube; dane z lokalnego API bota z krótką pamięcią podręczną
- **SEO** – `robots.txt`, `sitemap.xml`, linki kanoniczne, dane strukturalne JSON-LD (WebSite, Organization, FAQPage), sekcja FAQ na stronie głównej i opcjonalny tag weryfikacji Google Search Console (`google_site_verification` w configu); profile, galeria najlepszych wiadomości oraz strony konta i panelu admina mają `noindex`
- **Hall of fame** – wiadomości z tablicy gwiazdek, sortowane od najnowszych albo po ⭐
- **Historia kar** w panelu admina – filtrowanie po osobie i rodzaju, podział na strony
- **Nadchodzące wydarzenia** – ogłoszone przez bota (`/wydarzenie`), z liczbą zapisanych i linkiem do zapisów na Discordzie
- **Mapa aktywności** – kiedy serwer żyje najbardziej (dzień tygodnia × godzina, ostatnie 28 dni)
- **Logowanie przez Discord (OAuth2)** – członkowie logują się Discordem i mogą ustawić urodziny albo ukryć się na stronie
- **Panel admina** – dla właściciela i ról z uprawnieniem Administrator / Zarządzanie serwerem: status bota, ogłoszenia, korekta XP, zerowanie ostrzeżeń, ostatnie kary z automoderacji
- **Monitoring** (`monitor.py`, cron) – co 5 minut sprawdza bota, stronę, dysk i certyfikat HTTPS; wysyła wiadomość prywatną na Discordzie, gdy coś padnie i gdy wróci do normy; w poniedziałek raport tygodniowy
- **Statystyki serwera** – aktywne osoby, łączne XP, liczba członków
- **Strona główna** – opis, liczba osób online na żywo, przycisk zaproszenia, podium top 3, wykresy aktywności, regulamin i lista komend
- **Wykresy aktywności** – dzienna historia XP zbierana przez crona; wykresy SVG rysowane po stronie serwera (łączne XP, aktywne osoby, postęp każdej osoby) – bez JavaScriptu
- **Podglądy linków** – tagi Open Graph na każdej stronie; link do profilu pokazuje kartę 1200×630 generowaną w Pillow
- **API w JSON** – `/api/ranking` i `/api/ranking?typ=miesiac`
- **Dane z Discorda** – nicki, avatary i ikona serwera pobierane w tle przez Discord API
  (jedno stronicowane zapytanie o listę członków zamiast osobnego o każdą osobę), zapisywane w cache na dysku
- responsywny ciemny motyw, działa na telefonach

## Jak to działa

- Bot zapisuje bazę atomowo (plik tymczasowy + podmiana), więc panel może ją bezpiecznie czytać w każdej chwili – tylko do odczytu.
- Zmiany ze strony (ustawienia, XP, ogłoszenia) przechodzą przez lokalne API bota (127.0.0.1, wspólny token), więc bazę zapisuje zawsze tylko jeden proces.
- Sesje: podpisane ciasteczka (HttpOnly, Secure, SameSite=Lax), token CSRF w każdym formularzu, sprawdzanie `state` w OAuth2; strona prosi tylko o zakres `identify` i nie zapisuje tokenu Discorda.
- Wątek w tle co 10 minut odświeża dane z Discorda i obsługuje limity zapytań (`429 retry_after`).
- Na produkcji: **Gunicorn** za **nginx**, proces pilnowany przez **PM2**.

## Technologie

Python · Flask · Jinja2 · Pillow · Gunicorn · nginx · Discord REST API · HTML/CSS

## Uruchomienie

Panel powinien leżeć obok bota, np.:

```
discord-boty/
├── pierwszy-bot/     # bot (baza.json, .env)
└── discord-panel/    # to repozytorium
```

```bash
git clone https://github.com/Galislavsky/discord-panel.git
cd discord-panel
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp config.example.json config.json   # w razie potrzeby popraw ścieżki i nazwy rang
```

Token bota jest czytany z jego własnego `.env` (ścieżka w `config.json`), więc nie trzeba go nigdzie kopiować.

Uruchomienie pod PM2:

```bash
pm2 start "venv/bin/gunicorn -w 1 --threads 4 -b 127.0.0.1:8000 app:app" --name discord-panel
```

Dzienna historia XP do wykresów (cron, raz na dobę):

```bash
20 4 * * * cd ~/discord-boty/discord-panel && venv/bin/python historia.py ../pierwszy-bot/baza.json historia.json
```

Na koniec nginx jako pośrednik – zobacz [`nginx.conf.example`](nginx.conf.example).

## O projekcie

Projekt towarzyszący mojemu botowi, działa na tym samym VPS z Ubuntu.
Przy pisaniu kodu korzystałem z narzędzi AI – pomysły, testowanie i wdrożenie są moje.
