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
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
import time

DB_PATH = Path(__file__).resolve().parent / "pulse.db"
FOOTBALL_API = "https://api.football-data.org/v4"
SPORTSDB_API = "https://www.thesportsdb.com/api/v1/json/123"
REFRESH_COOLDOWN = 15 * 60
FOOTBALL_COMPETITIONS = {
    "PL": "Premier League", "ELC": "I liga angielska", "SA": "Serie A",
    "CL": "Liga Mistrzów", "BL1": "Bundesliga", "PD": "La Liga", "FL1": "Ligue 1",
}
FOOTBALL_COMPETITION_TYPES = {"PL": "liga krajowa", "ELC": "liga krajowa", "SA": "liga krajowa", "BL1": "liga krajowa", "PD": "liga krajowa", "FL1": "liga krajowa", "CL": "europejskie puchary"}
class SportsStore:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self._last_refresh = 0.0
        self._init_db()

    @property
    def football_token(self) -> str: return os.getenv("FOOTBALL_DATA_TOKEN", "")
    @property
    def football_enabled(self) -> bool: return os.getenv("SPORTS_FOOTBALL_ENABLED", "false").lower() == "true" and bool(self.football_token)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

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
            CREATE TABLE IF NOT EXISTS sports_favorites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sport TEXT NOT NULL,
                provider TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                name TEXT NOT NULL,
                country TEXT,
                competition TEXT,
                season TEXT,
                crest_url TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(sport, provider, provider_id)
            );
            CREATE TABLE IF NOT EXISTS sports_api_cache (
                resource TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                fetched_epoch REAL NOT NULL
            );
            """)

    def status(self) -> dict:
        return {
            "football": {"enabled": self.football_enabled, "provider": "football-data.org", "message": "Gotowe po dodaniu bezpłatnego tokena football-data.org." if not self.football_enabled else "Połączono z football-data.org."},
            "mma": {"enabled": False, "provider": None, "message": "Brak wiarygodnego, bezpłatnego publicznego UFC API; moduł pozostaje uczciwie niedostępny."},
            "nfl": {"enabled": False, "provider": "NFLverse", "message": "NFLverse udostępnia legalne dane analityczne i historyczne, ale nie jest źródłem wyników live w PULSE."},
        }

    def _get_football(self, path: str, params: dict | None = None):
        query = urllib.parse.urlencode(params or {})
        request = urllib.request.Request(f"{FOOTBALL_API}{path}?{query}", headers={"X-Auth-Token": self.football_token, "User-Agent": "PULSE/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=8) as response: return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"football-data.org {error.code}: {error.read().decode('utf-8', errors='replace')[:300]}") from error

    def _cached_football(self, resource: str, path: str, params: dict | None = None, ttl: int = 900) -> dict:
        now = time.time()
        with self._connect() as db:
            row = db.execute("SELECT payload_json, fetched_epoch FROM sports_api_cache WHERE resource=?", (resource,)).fetchone()
        if row and now - row["fetched_epoch"] < ttl:
            return json.loads(row["payload_json"])
        payload = self._get_football(path, params)
        with self._connect() as db:
            db.execute("INSERT INTO sports_api_cache VALUES (?,?,?,?) ON CONFLICT(resource) DO UPDATE SET payload_json=excluded.payload_json,fetched_at=excluded.fetched_at,fetched_epoch=excluded.fetched_epoch", (resource, json.dumps(payload, ensure_ascii=False), datetime.now(timezone.utc).isoformat(), now))
        return payload

    def competitions(self) -> dict:
        if not self.football_enabled:
            return {"status": "authorization_required", "items": [], "provider": "football-data.org", "message": "Lista rozgrywek wymaga bezpłatnego FOOTBALL_DATA_TOKEN."}
        data = self._cached_football("football:competitions", "/competitions", ttl=86400)
        items = [{"id": str(item.get("id")), "code": item.get("code"), "name": item.get("name"), "country": item.get("area", {}).get("name"), "type": "liga lub puchar", "emblem": item.get("emblem"), "current_season": item.get("currentSeason"), "seasons": item.get("seasons", []), "available": True} for item in data.get("competitions", [])]
        return {"status": "ok", "items": items, "provider": "football-data.org", "updated_at": datetime.now(timezone.utc).isoformat()}

    def competition(self, competition_id: str) -> dict:
        if not self.football_enabled:
            return {"status": "authorization_required", "message": "Rozgrywki wymagają bezpłatnego FOOTBALL_DATA_TOKEN."}
        data = self._cached_football(f"football:competition:{competition_id}", f"/competitions/{urllib.parse.quote(competition_id)}", ttl=86400)
        return {"status": "ok", "provider": "football-data.org", "item": {"id": str(data.get("id")), "code": data.get("code"), "name": data.get("name"), "country": data.get("area", {}).get("name"), "type": data.get("type"), "emblem": data.get("emblem"), "current_season": data.get("currentSeason"), "seasons": data.get("seasons", [])}}

    @staticmethod
    def _normalize_football_match(match: dict) -> dict:
        score = match.get("score", {})
        full = score.get("fullTime", {})
        return {"id": str(match.get("id")), "home_team": match.get("homeTeam", {}).get("name"), "away_team": match.get("awayTeam", {}).get("name"), "home_team_id": str(match.get("homeTeam", {}).get("id")) if match.get("homeTeam", {}).get("id") else None, "away_team_id": str(match.get("awayTeam", {}).get("id")) if match.get("awayTeam", {}).get("id") else None, "home_crest_url": match.get("homeTeam", {}).get("crest"), "away_crest_url": match.get("awayTeam", {}).get("crest"), "date": (match.get("utcDate") or "")[:10], "time": (match.get("utcDate") or "")[11:16], "competition": match.get("competition", {}).get("name"), "status": (match.get("status") or "").lower(), "home_score": full.get("home"), "away_score": full.get("away"), "venue": match.get("venue"), "round": match.get("matchday") or match.get("stage"), "referee": (match.get("referees") or [{}])[0].get("name") if match.get("referees") else None, "favorite": False}

    def competition_table(self, competition_id: str, season: str | None = None) -> dict:
        if not self.football_enabled:
            return {"status": "authorization_required", "items": [], "message": "Tabela wymaga bezpłatnego FOOTBALL_DATA_TOKEN."}
        params = {"season": season} if season else {}
        data = self._cached_football(f"football:competition:{competition_id}:table:{season or 'current'}", f"/competitions/{urllib.parse.quote(competition_id)}/standings", params, ttl=1800)
        standings = data.get("standings", [])
        table = standings[0].get("table", []) if standings else []
        favorites = {favorite["provider_id"] for favorite in self.favorites("football")}
        items = [{"position": row.get("position"), "team": row.get("team", {}).get("name"), "team_id": str(row.get("team", {}).get("id")), "crest_url": row.get("team", {}).get("crest"), "played": row.get("playedGames"), "wins": row.get("won"), "draws": row.get("draw"), "losses": row.get("lost"), "goals_for": row.get("goalsFor"), "goals_against": row.get("goalsAgainst"), "goal_difference": row.get("goalDifference"), "points": row.get("points"), "favorite": str(row.get("team", {}).get("id")) in favorites} for row in table]
        return {"status": "ok", "items": items, "competition": competition_id, "season": season, "provider": "football-data.org"}

    def competition_matches(self, competition_id: str, season: str | None = None, matchday: int | None = None, status: str | None = None) -> dict:
        if not self.football_enabled:
            return {"status": "authorization_required", "items": [], "message": "Terminarz wymaga bezpłatnego FOOTBALL_DATA_TOKEN."}
        params = {key: value for key, value in {"season": season, "matchday": matchday, "status": status}.items() if value is not None}
        cache_key = f"football:competition:{competition_id}:matches:{urllib.parse.urlencode(params)}"
        data = self._cached_football(cache_key, f"/competitions/{urllib.parse.quote(competition_id)}/matches", params, ttl=300)
        favorites = {favorite["provider_id"] for favorite in self.favorites("football")}
        items = [self._normalize_football_match(match) for match in data.get("matches", [])]
        for item in items: item["favorite"] = item.get("home_team_id") in favorites or item.get("away_team_id") in favorites
        return {"status": "ok", "items": items, "competition": competition_id, "season": season, "matchday": matchday, "provider": "football-data.org", "updated_at": datetime.now(timezone.utc).isoformat()}

    def _get_sportsdb(self, path: str, params: dict | None = None):
        query = urllib.parse.urlencode(params or {})
        request = urllib.request.Request(f"{SPORTSDB_API}/{path}?{query}", headers={"User-Agent": "PULSE/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"TheSportsDB {error.code}: {error.read().decode('utf-8', errors='replace')[:300]}") from error

    def search_teams(self, query: str, sport: str | None = None) -> dict:
        query = query.strip()
        if len(query) < 2:
            return {"items": [], "provider": "TheSportsDB", "message": "Wpisz co najmniej 2 znaki."}
        teams = self._get_sportsdb("searchteams.php", {"t": query}).get("teams") or []
        items = []
        for team in teams[:30]:
            team_sport = (team.get("strSport") or "").lower()
            normalized_sport = {"football": "soccer", "nfl": "american football"}.get((sport or "").lower())
            if normalized_sport and normalized_sport not in team_sport:
                continue
            items.append({
                "id": str(team.get("idTeam")), "sport": "football" if team_sport in {"soccer", "football"} else "nfl" if team_sport == "american football" else team.get("strSport"), "name": team.get("strTeam"),
                "country": team.get("strCountry"), "league": team.get("strLeague"), "league_id": team.get("idLeague"),
                "crest_url": team.get("strTeamBadge") or team.get("strTeamLogo"),
                "provider": "TheSportsDB",
            })
        return {"items": items, "provider": "TheSportsDB", "updated_at": datetime.now(timezone.utc).isoformat()}

    def team(self, provider_id: str) -> dict:
        teams = self._cached_sportsdb(f"team:{provider_id}", "lookupteam.php", {"id": provider_id}).get("teams") or []
        if not teams:
            return {"status": "not_found", "message": "Nie znaleziono drużyny."}
        team = teams[0]
        return {"status": "ok", "provider": "TheSportsDB", "item": {
            "id": str(team.get("idTeam")), "sport": "football" if (team.get("strSport") or "").lower() in {"soccer", "football"} else "nfl" if (team.get("strSport") or "").lower() == "american football" else team.get("strSport"), "name": team.get("strTeam"),
            "country": team.get("strCountry"), "league": team.get("strLeague"), "league_id": team.get("idLeague"),
            "crest_url": team.get("strTeamBadge") or team.get("strTeamLogo"), "stadium": team.get("strStadium"),
            "description": team.get("strDescriptionEN"),
        }}

    def _cached_sportsdb(self, resource: str, path: str, params: dict, ttl: int = 900) -> dict:
        now = time.time()
        with self._connect() as db:
            row = db.execute("SELECT payload_json, fetched_epoch FROM sports_api_cache WHERE resource=?", (resource,)).fetchone()
        if row and now - row["fetched_epoch"] < ttl:
            return json.loads(row["payload_json"])
        payload = self._get_sportsdb(path, params)
        fetched_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("INSERT INTO sports_api_cache VALUES (?,?,?,?) ON CONFLICT(resource) DO UPDATE SET payload_json=excluded.payload_json,fetched_at=excluded.fetched_at,fetched_epoch=excluded.fetched_epoch", (resource, json.dumps(payload, ensure_ascii=False), fetched_at, now))
        return payload

    @staticmethod
    def _normalize_event(event: dict) -> dict:
        def score(value):
            try:
                return int(value) if value is not None else None
            except (TypeError, ValueError):
                return None
        status = (event.get("strStatus") or "").lower()
        if not status:
            status = "finished" if event.get("intHomeScore") is not None and event.get("intAwayScore") is not None else "scheduled"
        status_map = {"not started": "scheduled", "ns": "scheduled", "match finished": "finished", "ft": "finished", "postponed": "postponed", "cancelled": "cancelled", "canceled": "cancelled", "in progress": "live", "live": "live", "1h": "live", "2h": "live", "ht": "live", "et": "live", "pen": "live"}
        return {
            "id": str(event.get("idEvent")), "home_team": event.get("strHomeTeam"), "away_team": event.get("strAwayTeam"),
            "home_team_id": str(event.get("idHomeTeam")) if event.get("idHomeTeam") else None,
            "away_team_id": str(event.get("idAwayTeam")) if event.get("idAwayTeam") else None,
            "home_crest_url": event.get("strHomeTeamBadge"), "away_crest_url": event.get("strAwayTeamBadge"),
            "date": event.get("dateEvent"), "time": event.get("strTimeLocal") or event.get("strTime"),
            "competition": event.get("strLeague"), "status": status_map.get(status, status),
            "minute": event.get("intProgress") or event.get("strProgress"),
            "venue": event.get("strVenue"), "round": event.get("intRound") or event.get("strRound"),
            "referee": event.get("strOfficial"),
            "home_score": score(event.get("intHomeScore")), "away_score": score(event.get("intAwayScore")),
            "halftime_home_score": score(event.get("intHalfTimeHomeScore")), "halftime_away_score": score(event.get("intHalfTimeAwayScore")),
        }

    def team_profile(self, provider_id: str) -> dict:
        team_result = self.team(provider_id)
        if team_result.get("status") != "ok":
            return team_result
        team = team_result["item"]
        next_data = self._cached_sportsdb(f"team:{provider_id}:next", "eventsnext.php", {"id": provider_id}).get("events") or []
        last_data = self._cached_sportsdb(f"team:{provider_id}:last", "eventslast.php", {"id": provider_id}).get("results") or []
        last = [self._normalize_event(event) for event in last_data[:10]]
        upcoming = [self._normalize_event(event) for event in next_data[:10]]
        form = []
        for event in last[:5]:
            home = event["home_score"]
            away = event["away_score"]
            if home is None or away is None:
                continue
            team_is_home = event.get("home_team_id") == provider_id
            team_score, opponent_score = (home, away) if team_is_home else (away, home)
            form.append("W" if team_score > opponent_score else "D" if team_score == opponent_score else "L")
        league_id = team.get("league_id")
        table = []
        if league_id:
            table_data = self._cached_sportsdb(f"league:{league_id}:table", "lookuptable.php", {"l": league_id}).get("table") or []
            table = [{"position": row.get("intRank"), "team": row.get("strTeam"), "team_id": row.get("idTeam"), "crest_url": row.get("strBadge") or row.get("strTeamBadge"), "played": row.get("intPlayed"), "wins": row.get("intWin"), "draws": row.get("intDraw"), "losses": row.get("intLoss"), "goals_for": row.get("intGoalsFor"), "goals_against": row.get("intGoalsAgainst"), "goal_difference": row.get("intGoalDifference"), "points": row.get("intPoints"), "description": row.get("strDescription")} for row in table_data]
        return {"status": "ok", "provider": "TheSportsDB", "team": team, "last_matches": last, "upcoming_matches": upcoming, "form": form, "table": table, "updated_at": datetime.now(timezone.utc).isoformat()}

    def matchday(self, view: str = "all", team_id: str | None = None, competition: str | None = None) -> dict:
        allowed = {"today", "tomorrow", "recent", "upcoming", "live", "all"}
        if view not in allowed:
            return {"status": "error", "items": [], "message": "Nieznany widok meczów."}
        favorites = self.favorites("football")
        if team_id:
            favorites = [favorite for favorite in favorites if favorite["provider_id"] == team_id]
        events: dict[str, dict] = {}
        for favorite in favorites:
            provider_id = favorite["provider_id"]
            if view in {"recent", "today", "live", "all"}:
                recent = self._cached_sportsdb(f"team:{provider_id}:last", "eventslast.php", {"id": provider_id}, ttl=120).get("results") or []
                for event in recent[:10]: events[str(event.get("idEvent"))] = self._normalize_event(event)
            if view in {"upcoming", "today", "tomorrow", "live", "all"}:
                upcoming = self._cached_sportsdb(f"team:{provider_id}:next", "eventsnext.php", {"id": provider_id}, ttl=120).get("events") or []
                for event in upcoming[:10]: events[str(event.get("idEvent"))] = self._normalize_event(event)
        now = datetime.now(timezone.utc).date()
        target_tomorrow = now.fromordinal(now.toordinal() + 1)
        items = []
        for event in events.values():
            if competition and (event.get("competition") or "") != competition:
                continue
            try: event_date = datetime.fromisoformat(event["date"]).date() if event.get("date") else None
            except ValueError: event_date = None
            if view == "today" and event_date != now: continue
            if view == "tomorrow" and event_date != target_tomorrow: continue
            if view == "recent" and event.get("status") not in {"finished", "postponed", "cancelled"}: continue
            if view == "upcoming" and event.get("status") not in {"scheduled", "postponed"}: continue
            if view == "live" and event.get("status") != "live": continue
            event["favorite"] = any(favorite["provider_id"] in {event.get("home_team_id"), event.get("away_team_id")} for favorite in favorites)
            items.append(event)
        items.sort(key=lambda item: (item.get("date") or "9999", item.get("time") or "99:99"), reverse=view == "recent")
        live_count = sum(item.get("status") == "live" for item in items)
        return {"status": "ok", "items": items[:100], "view": view, "live_count": live_count, "updated_at": datetime.now(timezone.utc).isoformat(), "provider": "TheSportsDB", "message": "Dane są pobierane tylko dla ulubionych drużyn." if not favorites else None}

    def match_detail(self, event_id: str) -> dict:
        events = self._cached_sportsdb(f"event:{event_id}", "lookupevent.php", {"id": event_id}, ttl=120).get("events") or []
        if not events:
            return {"status": "not_found", "message": "Nie znaleziono szczegółów meczu."}
        event = events[0]
        normalized = self._normalize_event(event)
        normalized.update({"venue": event.get("strVenue"), "round": event.get("intRound") or event.get("strRound"), "referee": event.get("strOfficial"), "result": event.get("strResult"), "events": event.get("events") if isinstance(event.get("events"), list) else [], "statistics": event.get("statistics") if isinstance(event.get("statistics"), list) else []})
        return {"status": "ok", "item": normalized, "provider": "TheSportsDB", "updated_at": datetime.now(timezone.utc).isoformat()}

    def favorites(self, sport: str | None = None) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM sports_favorites" + (" WHERE sport=?" if sport else "") + " ORDER BY name", ((sport,) if sport else ())).fetchall()
        return [dict(row) for row in rows]

    def add_favorite(self, payload: dict) -> dict:
        required = ("sport", "provider", "provider_id", "name")
        if any(not str(payload.get(key, "")).strip() for key in required):
            return {"status": "error", "message": "Brakuje wymaganych danych drużyny."}
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("""INSERT INTO sports_favorites (sport,provider,provider_id,name,country,competition,season,crest_url,metadata_json,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(sport,provider,provider_id) DO UPDATE SET name=excluded.name, country=excluded.country, competition=excluded.competition, season=excluded.season, crest_url=excluded.crest_url, metadata_json=excluded.metadata_json""", (
                payload["sport"], payload["provider"], str(payload["provider_id"]), payload["name"], payload.get("country"), payload.get("competition") or payload.get("league"), payload.get("season"), payload.get("crest_url"), json.dumps(payload.get("metadata") or {}, ensure_ascii=False), now))
            row = db.execute("SELECT * FROM sports_favorites WHERE sport=? AND provider=? AND provider_id=?", (payload["sport"], payload["provider"], str(payload["provider_id"]))).fetchone()
        return {"status": "ok", "item": dict(row)}

    def remove_favorite(self, favorite_id: int) -> dict:
        with self._connect() as db:
            result = db.execute("DELETE FROM sports_favorites WHERE id=?", (favorite_id,))
        return {"status": "ok" if result.rowcount else "not_found", "removed": bool(result.rowcount)}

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
        return {"status": self.status(), "favorites": self.favorites(), "matches": self.matches(limit=6)["items"], "updated_at": self.matches(limit=1)["updated_at"]}

store = SportsStore()
