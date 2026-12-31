🇬🇧 **English** | 🇵🇱 [Polska wersja](README.pl.md)

# Discord Bot – Web Panel

[![CI](https://github.com/Galislavsky/discord-panel/actions/workflows/ci.yml/badge.svg)](https://github.com/Galislavsky/discord-panel/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)

A web panel for my [Discord bot](https://github.com/Galislavsky/discord-bot), built with Python and Flask.
Leaderboards, member profiles with badges, Discord login, an admin panel and server monitoring.

> The interface is in Polish, since the bot runs on a Polish-speaking server.

## Screenshots

<sub>All screenshots use made-up demo data.</sub>

| Home page | Activity charts and heatmap |
|---|---|
| ![Home page](docs/strona-glowna.png) | ![Activity](docs/aktywnosc.png) |
| **Member profile with badges** | **Leaderboard** |
| ![Profile](docs/profil.png) | ![Leaderboard](docs/ranking.png) |
| **Admin panel** (Discord login) | **Upcoming events, VIP gallery and birthdays** |
| ![Admin panel](docs/panel-admina.png) | ![Events and VIP gallery](docs/vip-urodziny.png) |

<p>
  <img src="docs/telefon.png" alt="Mobile view" width="260">
  &nbsp;
  <img src="docs/karta-podglad.png" alt="Link preview card" width="480">
</p>

<sub>Mobile view and the generated image used in Discord link previews (Open Graph).</sub>

## Features

- **All-time leaderboard** (`/ranking`) – podium for the top 3 and a full list with ranks
- **Monthly leaderboard** – the race for the VIP role
- **Member profiles** – XP, rank, progress bar to the next rank, monthly points, `!daily` streak, achievement badges with progress
- **VIP gallery** – every past "member of the month"
- **Upcoming birthdays** – the next birthdays of members who set them in the bot
- **Live on the home page** – who is on which voice channel right now (muted / streaming), the live status of the YouTube or Twitch stream and the latest YouTube videos, served by the bot's local API with a short cache
- **Hall of fame** – starboard messages sorted by date or by ⭐
- **Penalty history** in the admin panel – filter by member and type, pagination
- **Upcoming events** – events announced with the bot's `/wydarzenie`, with attendee counts and a link to sign up on Discord
- **Activity heatmap** – when the server is most active (day of week × hour, last 28 days)
- **Discord login (OAuth2)** – members log in with Discord and can set their birthday or hide themselves from the site
- **Admin panel** – for the server owner and roles with Administrator / Manage Server: bot status, update announcements, XP corrections, warning reset, recent penalties from auto-moderation
- **Monitoring** (`monitor.py`, cron) – checks the bot, the site, disk space and the HTTPS certificate every 5 minutes and sends a Discord DM when something breaks and when it recovers; weekly report every Monday
- **Server stats** – active members, total XP, member count
- **Home page** – server description, live online count, invite button, top 3 podium, activity charts, rules and command list
- **Activity charts** – daily XP history collected by cron; server-side SVG charts (total XP, active members per day, per-member progress) – no JavaScript
- **Link previews** – Open Graph tags on every page; profile links get a 1200×630 card image rendered with Pillow
- **SEO** – `robots.txt`, `sitemap.xml`, canonical links, JSON-LD structured data (WebSite, Organization, FAQPage), an FAQ section on the home page and an optional Google Search Console verification tag (`google_site_verification` in the config); profiles, the hall of fame and account/admin pages are marked `noindex`
- **JSON API** – `/api/ranking` and `/api/ranking?typ=miesiac`
- **Discord data** – nicknames, avatars and server icon fetched from the Discord API in the background
  (one paginated request for the member list instead of one per user), cached on disk
- responsive dark theme, works on phones

## How it works

- The bot saves its database atomically (temp file + rename), so the panel can safely read it at any time – read-only.
- Changes made on the site (settings, XP, announcements) go through the bot's local API (127.0.0.1, shared token), so only one process ever writes the database.
- Sessions: signed cookies (HttpOnly, Secure, SameSite=Lax), CSRF token on every form, OAuth2 `state` check; only the `identify` scope is requested and the Discord access token is not stored.
- A background thread refreshes Discord data every 10 minutes and handles rate limits (`429 retry_after`).
- Production setup: **Gunicorn** behind **nginx**, process managed by **PM2**.

## Tech stack

Python · Flask · Jinja2 · Pillow · Gunicorn · nginx · Discord REST API · HTML/CSS

## Setup

The panel expects to live next to the bot, e.g.:

```
discord-boty/
├── pierwszy-bot/     # bot (baza.json, .env)
└── discord-panel/    # this repository
```

```bash
git clone https://github.com/Galislavsky/discord-panel.git
cd discord-panel
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp config.example.json config.json   # adjust paths and rank names if needed
```

The bot token is read from the bot's own `.env` (path set in `config.json`), so it never has to be copied.

Run under PM2:

```bash
pm2 start "venv/bin/gunicorn -w 1 --threads 4 -b 127.0.0.1:8000 app:app" --name discord-panel
```

Daily XP history for the charts (cron, once a day):

```bash
20 4 * * * cd ~/discord-boty/discord-panel && venv/bin/python historia.py ../pierwszy-bot/baza.json historia.json
```

Then put nginx in front of it – see [`nginx.conf.example`](nginx.conf.example).

## About

A companion project to my Discord bot, running on the same Ubuntu VPS.
I used AI tools while writing the code – the ideas, testing and deployment are my own.
