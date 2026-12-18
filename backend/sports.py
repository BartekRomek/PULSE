"""Sports Center adapters with a shared local cache.

Football uses the documented football-data.org v4 API when configured.
MMA/NFL deliberately expose an unavailable-provider state until a legal,
documented provider is configured; they never fall back to scraping.
"""
from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

DB_PATH = Path(__file__).resolve().parent / "pulse.db"
FOOTBALL_API = "https://api.football-data.org/v4"
REFRESH_COOLDOWN = 15 * 60
FOOTBALL_COMPETITIONS = {
    "PL": "Premier League", "ELC": "I liga angielska", "SA": "Serie A",
    "CL": "Liga Mistrzów", "BL1": "Bundesliga", "PD": "La Liga", "FL1": "Ligue 1",
}
FAVORITES = [{"name": "Wisła Kraków", "source": "football-data.org", "available": False}, {"name": "AC Milan", "source": "football-data.org", "available": True}]

class SportsStore:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self._last_refresh = 0.0
        self._init_db()

    @property
    def football_token(self) -> str: return os.getenv("FOOTBALL_DATA_TOKEN", "")
    @property
    def football_enabled(self) -> bool: return os.getenv("SPORTS_FOOTBALL_ENABLED", "false").lower() == "true" and bool(self.football_token)

    def _connect(self):
        db = sqlite3.connect(self.path); db.row_factory = sqlite3.Row; return db

    def _init_db(self):
        with self._connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sports_matches (
                id TEXT PRIMARY KEY, sport TEXT NOT NULL, competition TEXT, home_team TEXT NOT NULL,
                away_team TEXT NOT NULL, kickoff TEXT, status TEXT, home_score INTEGER, away_score INTEGER,
                venue TEXT, raw_json TEXT, fetched_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sports_standings (
                id TEXT PRIMARY KEY, sport TEXT NOT NULL, competition TEXT NOT NULL, table_json TEXT NOT NULL, fetched_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sports_fetches (
                resource TEXT PRIMARY KEY, fetched_at TEXT, status TEXT NOT NULL, item_count INTEGER DEFAULT 0, error TEXT
            );
            """)

    def status(self) -> dict:
        return {"football": {"enabled": self.football_enabled, "provider": "football-data.org", "message": "Gotowe po dodaniu bezpłatnego tokena football-data.org." if not self.football_enabled else "Połączono z football-data.org."}, "mma": {"enabled": False, "provider": None, "message": "Brak oficjalnego publicznego UFC API; adapter oczekuje na legalnego dostawcę."}, "nfl": {"enabled": False, "provider": None, "message": "Brak stabilnego, publicznie udokumentowanego NFL API w obecnej konfiguracji."}}

    def _get_football(self, path: str, params: dict | None = None):
        query = urllib.parse.urlencode(params or {})
        request = urllib.request.Request(f"{FOOTBALL_API}{path}?{query}", headers={"X-Auth-Token": self.football_token, "User-Agent": "PULSE/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=8) as response: return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"football-data.org {error.code}: {error.read().decode('utf-8', errors='replace')[:300]}") from error

    def refresh(self, force: bool = False) -> dict:
        if not self.football_enabled: return {"status": "authorization_required", "message": "Sports Center oczekuje na FOOTBALL_DATA_TOKEN. MMA i NFL pozostają bez dostawcy."}
        if not force and monotonic() - self._last_refresh < REFRESH_COOLDOWN: return {"status": "cooldown", "message": "Dane sportowe są aktualne; odświeżanie jest ograniczone do 15 minut."}
        self._last_refresh = monotonic(); now = datetime.now(timezone.utc).isoformat(); total = 0; errors = []
        for competition in ("PL", "SA", "CL", "BL1", "PD"):
            try:
                data = self._get_football(f"/competitions/{competition}/matches", {"status": "SCHEDULED,LIVE,IN_PLAY,PAUSED,FINISHED", "limit": 20})
                matches = data.get("matches", []); total += len(matches)
                with self._connect() as db:
                    for match in matches:
                        score = match.get("score", {}).get("fullTime", {})
                        db.execute("""INSERT INTO sports_matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status,home_score=excluded.home_score,away_score=excluded.away_score,raw_json=excluded.raw_json,fetched_at=excluded.fetched_at""", (str(match["id"]), "football", competition, match.get("homeTeam", {}).get("name", ""), match.get("awayTeam", {}).get("name", ""), match.get("utcDate"), match.get("status"), score.get("home"), score.get("away"), match.get("venue"), json.dumps(match), now))
                    db.execute("INSERT INTO sports_fetches VALUES (?,?,?,?,?) ON CONFLICT(resource) DO UPDATE SET fetched_at=excluded.fetched_at,status=excluded.status,item_count=excluded.item_count,error=excluded.error", (f"football:{competition}:matches", now, "ok", len(matches), None))
            except Exception as error:
                errors.append({"competition": competition, "error": str(error)})
                self._record(f"football:{competition}:matches", "error", 0, str(error))
        return {"status": "ok" if not errors else "partial", "matches": total, "errors": errors, "updated_at": now}

    def _record(self, resource: str, status: str, count: int, error: str | None):
        with self._connect() as db: db.execute("INSERT INTO sports_fetches VALUES (?,?,?,?,?) ON CONFLICT(resource) DO UPDATE SET fetched_at=excluded.fetched_at,status=excluded.status,item_count=excluded.item_count,error=excluded.error", (resource, datetime.now(timezone.utc).isoformat(), status, count, error))

    def matches(self, competition: str | None = None, limit: int = 30) -> dict:
        with self._connect() as db:
            if competition: rows = db.execute("SELECT * FROM sports_matches WHERE sport='football' AND competition=? ORDER BY kickoff ASC LIMIT ?", (competition, min(limit, 100))).fetchall()
            else: rows = db.execute("SELECT * FROM sports_matches WHERE sport='football' ORDER BY kickoff ASC LIMIT ?", (min(limit, 100),)).fetchall()
            last = db.execute("SELECT MAX(fetched_at) FROM sports_fetches WHERE status='ok'").fetchone()[0]
        return {"items": [dict(row) for row in rows], "updated_at": last, "provider": "football-data.org"}

    def standings(self, competition: str = "PL") -> dict:
        with self._connect() as db: row = db.execute("SELECT * FROM sports_standings WHERE competition=?", (competition,)).fetchone()
        return {"competition": competition, "items": json.loads(row["table_json"]) if row else [], "updated_at": row["fetched_at"] if row else None, "provider": "football-data.org"}

    def overview(self) -> dict:
        return {"status": self.status(), "favorites": FAVORITES, "matches": self.matches(limit=6)["items"], "updated_at": self.matches(limit=1)["updated_at"]}

store = SportsStore()
