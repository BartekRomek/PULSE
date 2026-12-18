"""Official X API adapter and local cache for PULSE X Center.

No scraping or unofficial endpoints are used. Billable calls are blocked unless
the operator explicitly enables them with X_API_ALLOW_BILLABLE=true.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Optional

DB_PATH = Path(__file__).resolve().parent / "pulse.db"
X_API_BASE = "https://api.x.com/2"
REFRESH_COOLDOWN = 15 * 60
MAX_RESULTS = 20

FILTERS = {
    "for-you": {"label": "For You", "query": "-is:retweet (AI OR technologia OR biznes OR sport)"},
    "polska": {"label": "Polska", "query": "lang:pl -is:retweet"},
    "swiat": {"label": "Świat", "query": "-is:retweet (world OR news OR global)"},
    "polityka": {"label": "Polityka", "query": "lang:pl -is:retweet (polityka OR rząd OR sejm OR senat)"},
    "sport": {"label": "Sport", "query": "lang:pl -is:retweet (sport OR piłka OR Wisła OR Real Madryt)"},
    "technologia": {"label": "Technologia", "query": "lang:pl -is:retweet (technologia OR AI OR programowanie OR startup)"},
    "following": {"label": "Following", "query": None},
}

class XStore:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self._last_refresh = 0.0
        self._init_db()

    @property
    def enabled(self) -> bool:
        return os.getenv("X_API_ENABLED", "false").lower() == "true"

    @property
    def billable_allowed(self) -> bool:
        return os.getenv("X_API_ALLOW_BILLABLE", "false").lower() == "true"

    @property
    def bearer_token(self) -> str:
        return os.getenv("X_BEARER_TOKEN", "")

    @property
    def user_token(self) -> str:
        return os.getenv("X_USER_ACCESS_TOKEN", "")

    def _connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def _init_db(self):
        with self._connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS x_posts (
                id TEXT PRIMARY KEY, author_id TEXT, author_name TEXT, author_username TEXT,
                author_avatar_url TEXT, text TEXT NOT NULL, created_at TEXT, url TEXT NOT NULL,
                like_count INTEGER DEFAULT 0, repost_count INTEGER DEFAULT 0, reply_count INTEGER DEFAULT 0,
                media_json TEXT, filter_key TEXT NOT NULL, first_seen_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS x_trends (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL, url TEXT,
                tweet_volume INTEGER, fetched_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS x_fetches (
                resource TEXT PRIMARY KEY, fetched_at TEXT, status TEXT NOT NULL,
                item_count INTEGER DEFAULT 0, error TEXT
            );
            """)

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "authorized": bool(self.bearer_token or self.user_token),
            "billable_allowed": self.billable_allowed,
            "following_available": bool(self.user_token),
            "message": self._status_message(),
        }

    def _status_message(self) -> str:
        if not self.enabled:
            return "Integracja X jest wyłączona."
        if not self.bearer_token and not self.user_token:
            return "Integracja X oczekuje na token API."
        if not self.billable_allowed:
            return "Wywołania X API są zablokowane do czasu jawnego włączenia kosztów."
        return "Integracja X jest gotowa do odczytu."

    def _headers(self, user=False):
        token = self.user_token if user else self.bearer_token
        return {"Authorization": f"Bearer {token}", "User-Agent": "PULSE/0.1"}

    def _get(self, path: str, params: dict, user=False) -> dict:
        query = urllib.parse.urlencode({key: value for key, value in params.items() if value is not None})
        request = urllib.request.Request(f"{X_API_BASE}{path}?{query}", headers=self._headers(user))
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"X API {error.code}: {body}") from error

    def _can_call(self, filter_key: str) -> Optional[dict]:
        if not self.enabled:
            return {"status": "disabled", "message": self._status_message()}
        if not self.bearer_token and filter_key != "following":
            return {"status": "authorization_required", "message": self._status_message()}
        if filter_key == "following" and not self.user_token:
            return {"status": "authorization_required", "message": "Following wymaga autoryzacji użytkownika OAuth 2.0 z dostępem do obserwowanych kont."}
        if not self.billable_allowed:
            return {"status": "cost_blocked", "message": self._status_message()}
        return None

    def refresh(self, force: bool = False, filter_key: str = "for-you") -> dict:
        if filter_key not in FILTERS:
            return {"status": "error", "message": "Nieznany filtr X."}
        blocked = self._can_call(filter_key)
        if blocked:
            return blocked
        if not force and monotonic() - self._last_refresh < REFRESH_COOLDOWN:
            return {"status": "cooldown", "message": "Dane X są aktualne; odświeżanie jest ograniczone do 15 minut."}
        self._last_refresh = monotonic()
        try:
            params = {"max_results": min(int(os.getenv("X_MAX_RESULTS", MAX_RESULTS)), 100), "tweet.fields": "created_at,public_metrics,author_id,attachments", "expansions": "author_id,attachments.media_keys", "user.fields": "name,username,profile_image_url", "media.fields": "type,url,preview_image_url,width,height"}
            if filter_key == "following":
                me = self._get("/users/me", {}, user=True)
                user_id = me.get("data", {}).get("id")
                data = self._get(f"/users/{user_id}/tweets", params, user=True)
            else:
                params["query"] = FILTERS[filter_key]["query"]
                data = self._get("/tweets/search/recent", params)
            posts = self._normalize_posts(data, filter_key)
            self._save_posts(posts)
            self._record_fetch(f"posts:{filter_key}", "ok", len(posts), None)
            return {"status": "ok", "items": len(posts), "filter": filter_key, "updated_at": datetime.now(timezone.utc).isoformat()}
        except Exception as error:
            self._record_fetch(f"posts:{filter_key}", "error", 0, str(error))
            return {"status": "error", "message": str(error), "filter": filter_key}

    def _normalize_posts(self, payload: dict, filter_key: str) -> list[dict]:
        users = {item["id"]: item for item in payload.get("includes", {}).get("users", [])}
        media = {item["media_key"]: item for item in payload.get("includes", {}).get("media", [])}
        result = []
        for post in payload.get("data", []):
            author = users.get(post.get("author_id"), {})
            metrics = post.get("public_metrics", {})
            attachments = [media[key] for key in post.get("attachments", {}).get("media_keys", []) if key in media]
            author_username = author.get("username", "")
            result.append({
                "id": post["id"], "author_id": post.get("author_id"), "author_name": author.get("name", ""),
                "author_username": author_username, "author_avatar_url": author.get("profile_image_url"),
                "text": post.get("text", ""), "created_at": post.get("created_at"),
                "url": f"https://x.com/{author_username}/status/{post['id']}" if author_username else f"https://x.com/i/web/status/{post['id']}",
                "like_count": metrics.get("like_count", 0), "repost_count": metrics.get("retweet_count", 0),
                "reply_count": metrics.get("reply_count", 0), "media_json": json.dumps(attachments), "filter_key": filter_key,
            })
        return result

    def _save_posts(self, posts: list[dict]):
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            for post in posts:
                db.execute("""INSERT INTO x_posts (id,author_id,author_name,author_username,author_avatar_url,text,created_at,url,like_count,repost_count,reply_count,media_json,filter_key,first_seen_at)
                VALUES (:id,:author_id,:author_name,:author_username,:author_avatar_url,:text,:created_at,:url,:like_count,:repost_count,:reply_count,:media_json,:filter_key,:first_seen_at)
                ON CONFLICT(id) DO UPDATE SET text=excluded.text,like_count=excluded.like_count,repost_count=excluded.repost_count,reply_count=excluded.reply_count,media_json=excluded.media_json,filter_key=excluded.filter_key""", {**post, "first_seen_at": now})

    def _record_fetch(self, resource: str, status: str, count: int, error: Optional[str]):
        with self._connect() as db:
            db.execute("INSERT INTO x_fetches VALUES (?,?,?,?,?) ON CONFLICT(resource) DO UPDATE SET fetched_at=excluded.fetched_at,status=excluded.status,item_count=excluded.item_count,error=excluded.error", (resource, datetime.now(timezone.utc).isoformat(), status, count, error))

    def list_posts(self, filter_key: str = "for-you", limit: int = 20, offset: int = 0) -> dict:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM x_posts WHERE filter_key=? ORDER BY created_at DESC LIMIT ? OFFSET ?", (filter_key, min(max(limit, 1), 100), max(offset, 0))).fetchall()
            updated = db.execute("SELECT fetched_at FROM x_fetches WHERE resource=?", (f"posts:{filter_key}",)).fetchone()
        return {"items": [{**dict(row), "media": json.loads(row["media_json"] or "[]")} for row in rows], "filter": filter_key, "updated_at": updated[0] if updated else None}

    def trends(self) -> dict:
        return {"status": "unavailable", "message": "Oficjalny dostęp do trendów zależy od uprawnień i endpointów aktywnych dla aplikacji X; nie używam nieoficjalnego scrapingu.", "items": []}

store = XStore()
