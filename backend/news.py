"""Local RSS/Atom aggregation for PULSE News Center."""
from __future__ import annotations

import hashlib
import html
import re
import sqlite3
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import monotonic
from typing import Optional

DB_PATH = Path(__file__).resolve().parent / "pulse.db"
FETCH_TIMEOUT = 8
REFRESH_COOLDOWN = 15 * 60
MAX_PER_FEED = 30

CATEGORIES = ["Polska", "Świat", "Polityka", "Gospodarka", "Biznes", "Technologia", "AI", "Nauka"]

SOURCES = [
    {"id": "pap-general", "name": "PAP MediaRoom", "url": "https://pap-mediaroom.pl/rss.xml", "category": "Polska"},
    {"id": "pap-politics", "name": "PAP MediaRoom", "url": "https://pap-mediaroom.pl/kategoria/polityka-i-spo%C5%82ecze%C5%84stwo/rss.xml", "category": "Polityka"},
    {"id": "pap-business", "name": "PAP MediaRoom", "url": "https://pap-mediaroom.pl/kategoria/biznes-i-finanse/rss.xml", "category": "Biznes"},
    {"id": "pap-tech", "name": "PAP MediaRoom", "url": "https://pap-mediaroom.pl/kategoria/nauka-i-technologie/rss.xml", "category": "Technologia"},
    {"id": "bbc-world", "name": "BBC News", "url": "https://feeds.bbci.co.uk/news/rss.xml", "category": "Świat"},
    {"id": "wp-news", "name": "WP Wiadomości", "url": "https://wiadomosci.wp.pl/rss.xml", "category": "Polska"},
]

AI_TERMS = re.compile(r"\b(ai|sztuczn|generatywn|model język|chatgpt|openai|deepmind|machine learning)\b", re.I)

@dataclass
class Article:
    title: str
    source: str
    source_id: str
    url: str
    published_at: str
    description: str
    category: str
    image_url: Optional[str]
    guid: str

def _clean(value: Optional[str], limit: int = 420) -> str:
    if not value:
        return ""
    value = html.unescape(re.sub(r"<[^>]+>", " ", value))
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit]

def _text(node: Optional[ET.Element], *names: str) -> str:
    if node is None:
        return ""
    for name in names:
        found = node.find(name)
        if found is not None and found.text:
            return found.text
    return ""

def _atom_or_rss(raw: bytes, source: dict) -> list[Article]:
    root = ET.fromstring(raw)
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    articles: list[Article] = []
    atom = root.tag.endswith("entry") or "{http://www.w3.org/2005/Atom}" in root.tag
    for item in items[:MAX_PER_FEED]:
        title = _clean(_text(item, "title", "{http://www.w3.org/2005/Atom}title"), 240)
        link = _text(item, "link", "{http://www.w3.org/2005/Atom}link")
        if atom and not link:
            link_node = item.find("{http://www.w3.org/2005/Atom}link")
            link = link_node.attrib.get("href", "") if link_node is not None else ""
        guid = _text(item, "guid", "{http://www.w3.org/2005/Atom}id") or link or title
        published = _text(item, "pubDate", "published", "updated", "{http://www.w3.org/2005/Atom}published", "{http://www.w3.org/2005/Atom}updated")
        published_at = _date_iso(published)
        description = _clean(_text(item, "description", "summary", "{http://www.w3.org/2005/Atom}summary", "{http://purl.org/rss/1.0/modules/content/}encoded"))
        image = None
        enclosure = item.find("enclosure")
        if enclosure is not None and enclosure.attrib.get("type", "").startswith("image"):
            image = enclosure.attrib.get("url")
        media = item.find("{http://search.yahoo.com/mrss/}content") or item.find("{http://search.yahoo.com/mrss/}thumbnail")
        if media is not None:
            image = media.attrib.get("url") or image
        if title and link:
            category = source["category"]
            if category in {"Technologia", "Nauka"} and AI_TERMS.search(f"{title} {description}"):
                category = "AI"
            articles.append(Article(title, source["name"], source["id"], link, published_at, description, category, image, guid))
    return articles

def _date_iso(value: str) -> str:
    if not value:
        return datetime.now(timezone.utc).isoformat()
    custom = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})\s*-\s*(\d{2}):(\d{2})", value)
    if custom:
        month, day, year, hour, minute = (int(part) for part in custom.groups())
        return datetime(year, month, day, hour, minute, tzinfo=timezone.utc).isoformat()
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return parsed.astimezone(timezone.utc).isoformat()

class NewsStore:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self._last_refresh = 0.0
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS news_articles (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL, source_id TEXT NOT NULL,
                url TEXT NOT NULL, published_at TEXT NOT NULL, description TEXT, category TEXT NOT NULL,
                image_url TEXT, first_seen_at TEXT NOT NULL, UNIQUE(source_id, url)
            );
            CREATE TABLE IF NOT EXISTS news_fetches (
                source_id TEXT PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL, fetched_at TEXT,
                status TEXT NOT NULL, article_count INTEGER NOT NULL DEFAULT 0, error TEXT
            );
            DELETE FROM news_articles WHERE rowid NOT IN (SELECT MIN(rowid) FROM news_articles GROUP BY url);
            """)

    def refresh(self, force: bool = False) -> dict:
        if not force and monotonic() - self._last_refresh < REFRESH_COOLDOWN:
            return {"status": "cooldown", "message": "Dane są aktualne; ręczne odświeżanie będzie dostępne za chwilę."}
        self._last_refresh = monotonic()
        totals = 0
        errors = []
        now = datetime.now(timezone.utc).isoformat()
        for source in SOURCES:
            try:
                request = urllib.request.Request(source["url"], headers={"User-Agent": "PULSE/0.1 (local news reader)"})
                with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
                    articles = _atom_or_rss(response.read(), source)
                with self._connect() as db:
                    for article in articles:
                        article_id = hashlib.sha256(article.url.strip().split("#", 1)[0].encode()).hexdigest()
                        db.execute("""INSERT INTO news_articles (id,title,source,source_id,url,published_at,description,category,image_url,first_seen_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,description=excluded.description,image_url=excluded.image_url""",
                                   (article_id, article.title, article.source, article.source_id, article.url, article.published_at, article.description, article.category, article.image_url, now))
                    db.execute("INSERT INTO news_fetches VALUES (?,?,?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET fetched_at=excluded.fetched_at,status=excluded.status,article_count=excluded.article_count,error=excluded.error",
                               (source["id"], source["name"], source["url"], now, "ok", len(articles), None))
                totals += len(articles)
            except Exception as exc:
                errors.append({"source": source["name"], "source_id": source["id"], "error": str(exc)})
                with self._connect() as db:
                    db.execute("INSERT INTO news_fetches VALUES (?,?,?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET fetched_at=excluded.fetched_at,status=excluded.status,error=excluded.error",
                               (source["id"], source["name"], source["url"], now, "error", 0, str(exc)))
        return {"status": "ok" if not errors else "partial", "articles_fetched": totals, "errors": errors, "updated_at": now}

    def list_articles(self, category: Optional[str] = None, limit: int = 40, offset: int = 0) -> dict:
        limit = min(max(limit, 1), 100)
        with self._connect() as db:
            where, params = ("WHERE category = ?", [category]) if category else ("", [])
            rows = db.execute(f"SELECT * FROM news_articles {where} ORDER BY published_at DESC LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
            total = db.execute(f"SELECT COUNT(*) FROM news_articles {where}", params).fetchone()[0]
            last = db.execute("SELECT MAX(fetched_at) FROM news_fetches WHERE status='ok'").fetchone()[0]
        return {"items": [dict(row) for row in rows], "total": total, "category": category, "updated_at": last}

    def sources(self) -> list[dict]:
        with self._connect() as db:
            fetches = {row["source_id"]: dict(row) for row in db.execute("SELECT * FROM news_fetches").fetchall()}
        return [{**source, **{key: fetches.get(source["id"], {}).get(key) for key in ("fetched_at", "status", "article_count", "error")}} for source in SOURCES]

store = NewsStore()
