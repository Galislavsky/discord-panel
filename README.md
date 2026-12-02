🇬🇧 **English** | 🇵🇱 [Polska wersja](README.pl.md)

# Discord Bot – Web Panel

A web leaderboard for my [Discord bot](https://github.com/Galislavsky/discord-bot), built with Python and Flask.
It reads the bot's XP database and shows rankings and member profiles in the browser.

> The interface is in Polish, since the bot runs on a Polish-speaking server.

## Features

- **All-time leaderboard** (`/ranking`) – podium for the top 3 and a full list with ranks
- **Monthly leaderboard** – the race for the VIP role
- **Member profiles** – XP, rank, progress bar to the next rank, monthly points, `!daily` streak, achievement badges with progress
- **VIP gallery** – every past "member of the month"
- **Upcoming birthdays** – the next birthdays of members who set them in the bot
- **Server stats** – active members, total XP, member count
- **Home page** – server description, live online count, invite button, top 3 podium, activity charts, rules and command list
- **Activity charts** – daily XP history collected by cron; server-side SVG charts (total XP, active members per day, per-member progress) – no JavaScript
- **Link previews** – Open Graph tags on every page; profile links get a 1200×630 card image rendered with Pillow
- **JSON API** – `/api/ranking` and `/api/ranking?typ=miesiac`
- **Discord data** – nicknames, avatars and server icon fetched from the Discord API in the background
  (one paginated request for the member list instead of one per user), cached on disk
- responsive dark theme, works on phones

## How it works

- The bot saves its database atomically (temp file + rename), so the panel can safely read it at any time – read-only.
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
