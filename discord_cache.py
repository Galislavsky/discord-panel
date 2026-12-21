"""Pamięć podręczna danych z Discorda: nazwa i ikona serwera oraz nicki i avatary członków.

Dane są pobierane w tle co kilka minut jednym zapytaniem o listę członków
(zamiast osobnego zapytania o każdego użytkownika) i zapisywane do pliku,
żeby po restarcie strona od razu miała co wyświetlić.
"""

import json
import os
import threading
import time

import requests

API = "https://discord.com/api/v10"
CDN = "https://cdn.discordapp.com"


def domyslny_avatar(user_id):
    return f"{CDN}/embed/avatars/{(int(user_id) >> 22) % 6}.png"


class DiscordCache:
    def __init__(self, token, plik_cache, co_ile_sekund=600):
        self.token = token
        self.plik_cache = plik_cache
        self.co_ile = co_ile_sekund
        self._lock = threading.Lock()
        self._serwer = {}
        self._czlonkowie = {}
        self._wczytaj_z_pliku()

    # ---------- odczyt ----------

    def serwer(self):
        with self._lock:
            return dict(self._serwer)

    def zna_czlonkow(self):
        """True, gdy lista członków została już pobrana z Discorda."""
        with self._lock:
            return bool(self._czlonkowie)

    def czlonek(self, user_id):
        """Zwraca {'nazwa', 'avatar', 'na_serwerze'} dla podanego ID."""
        with self._lock:
            dane = self._czlonkowie.get(str(user_id))
        if dane:
            return {**dane, "na_serwerze": True}
        return {
            "nazwa": f"Użytkownik …{str(user_id)[-4:]}",
            "avatar": domyslny_avatar(user_id),
            "na_serwerze": False,
        }

    # ---------- odświeżanie ----------

    def uruchom(self):
        if not self.token:
            print("[Panel] Brak DISCORD_TOKEN – nicki i avatary nie będą pobierane.")
            return
        threading.Thread(target=self._petla, daemon=True).start()

    def _petla(self):
        while True:
            try:
                self.odswiez()
            except Exception as e:
                print(f"[Panel] Błąd pobierania danych z Discorda: {e}")
            time.sleep(self.co_ile)

    def _get(self, sciezka, params=None):
        for _ in range(3):
            r = requests.get(f"{API}{sciezka}", params=params, timeout=15,
                             headers={"Authorization": f"Bot {self.token}"})
            if r.status_code == 429:  # limit zapytań – czekamy tyle, ile każe Discord
                time.sleep(float(r.json().get("retry_after", 1)) + 0.5)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"Zbyt wiele prób dla {sciezka}")

    def odswiez(self):
        serwery = self._get("/users/@me/guilds")
        if not serwery:
            return
        g = self._get(f"/guilds/{serwery[0]['id']}", params={"with_counts": "true"})

        serwer = {
            "id": g["id"],
            "wlasciciel": g.get("owner_id"),
            "nazwa": g["name"],
            "ikona": f"{CDN}/icons/{g['id']}/{g['icon']}.png?size=128" if g.get("icon") else None,
            "czlonkowie": g.get("approximate_member_count"),
            "online": g.get("approximate_presence_count"),
        }

        czlonkowie = {}
        po = "0"
        while True:
            paczka = self._get(f"/guilds/{g['id']}/members", params={"limit": 1000, "after": po})
            for m in paczka:
                u = m["user"]
                if u.get("bot"):
                    continue
                czlonkowie[u["id"]] = {
                    "nazwa": m.get("nick") or u.get("global_name") or u["username"],
                    "avatar": self._avatar(g["id"], m, u),
                }
            if len(paczka) < 1000:
                break
            po = paczka[-1]["user"]["id"]

        with self._lock:
            self._serwer = serwer
            self._czlonkowie = czlonkowie
        self._zapisz_do_pliku()

    @staticmethod
    def _avatar(guild_id, member, user):
        if member.get("avatar"):  # avatar ustawiony tylko na tym serwerze
            return f"{CDN}/guilds/{guild_id}/users/{user['id']}/avatars/{member['avatar']}.png?size=128"
        if user.get("avatar"):
            return f"{CDN}/avatars/{user['id']}/{user['avatar']}.png?size=128"
        return domyslny_avatar(user["id"])

    # ---------- plik cache ----------

    def _wczytaj_z_pliku(self):
        try:
            with open(self.plik_cache, "r", encoding="utf-8") as f:
                dane = json.load(f)
            self._serwer = dane.get("serwer", {})
            self._czlonkowie = dane.get("czlonkowie", {})
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    def _zapisz_do_pliku(self):
        with self._lock:
            dane = {"serwer": self._serwer, "czlonkowie": self._czlonkowie}
        tmp = self.plik_cache + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dane, f, ensure_ascii=False)
        os.replace(tmp, self.plik_cache)
