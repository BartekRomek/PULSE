"""PULSE local API and News Center endpoints."""
from datetime import datetime, timezone
import json
from typing import Optional
from pydantic import BaseModel, Field
from fastapi import Body, FastAPI, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from .news import CATEGORIES, SOURCES, store
from .x_center import FILTERS, store as x_store
from .sports import FOOTBALL_COMPETITIONS, store as sports_store
from .finance import store as finance_store
from .weather import store as weather_store
from .entertainment import store as entertainment_store
from .integrations import status as integrations_status, analytics_properties
from .private_integrations import begin_google_auth, google_callback, oauth_result_page, gmail_messages, gmail_status, analytics_report, calendar_events, calendar_status, discover_calendars, CalendarAuthError, CalendarConnectionError
from .jarvis import JarvisCore
app=FastAPI(title="PULSE API",version="0.1.0")
jarvis_core = JarvisCore()
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173"],allow_methods=["*"],allow_headers=["*"])
@app.get("/api/health")
def health(): return {"status":"ok","updated_at":datetime.now(timezone.utc).isoformat()}
@app.get("/api/config")
def config(): return {"app":"PULSE","locale":"pl-PL","storage":"local"}

@app.get("/api/jarvis/status")
def jarvis_status(): return jarvis_core.status()

class JarvisChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000, description="Wiadomość użytkownika")
    conversation_id: Optional[str] = Field(default=None, max_length=100)
    provider: Optional[str] = Field(default=None, pattern="^(ollama|openai|anthropic|gemini)$")


class JarvisChatResponse(BaseModel):
    status: str
    conversation_id: Optional[str] = None
    answer: Optional[str] = None
    message: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    tools_used: list[str] = Field(default_factory=list)


class JarvisResetRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=100)


class JarvisResetResponse(BaseModel):
    status: str
    conversation_id: str
    reset: bool


@app.post("/api/jarvis/chat", response_model=JarvisChatResponse)
def jarvis_chat(payload: JarvisChatRequest):
    return jarvis_core.chat(payload.message, payload.conversation_id, payload.provider)


@app.post("/api/jarvis/chat/stream")
def jarvis_chat_stream(payload: JarvisChatRequest):
    def events():
        for event in jarvis_core.stream_chat(payload.message, payload.conversation_id, payload.provider):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@app.post("/api/jarvis/reset", response_model=JarvisResetResponse)
def jarvis_reset(payload: JarvisResetRequest):
    conversation_id = payload.conversation_id
    return {"status": "ok", "conversation_id": conversation_id, "reset": bool(conversation_id and jarvis_core.reset(conversation_id))}

@app.get("/api/news")
def news(category: Optional[str] = Query(default=None), limit: int = Query(default=40, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    if category and category not in CATEGORIES:
        return {"items": [], "total": 0, "category": category, "updated_at": None, "error": "Nieznana kategoria."}
    return store.list_articles(category=category, limit=limit, offset=offset)

@app.get("/api/news/categories")
def categories(): return {"items": CATEGORIES}

@app.get("/api/news/sources")
def sources(): return {"items": store.sources()}

@app.post("/api/news/refresh")
def refresh(force: bool = False): return store.refresh(force=force)

@app.get("/api/x/status")
def x_status(): return x_store.status()

@app.get("/api/x/filters")
def x_filters(): return {"items": [{"key": key, "label": value["label"]} for key, value in FILTERS.items()]}

@app.get("/api/x/posts")
def x_posts(filter: str = Query(default="for-you"), limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    if filter not in FILTERS: return {"items": [], "filter": filter, "error": "Nieznany filtr X."}
    return x_store.list_posts(filter_key=filter, limit=limit, offset=offset)

@app.get("/api/x/trends")
def x_trends(): return x_store.trends()

@app.post("/api/x/refresh")
def x_refresh(force: bool = False, filter: str = Query(default="for-you")): return x_store.refresh(force=force, filter_key=filter)

@app.get("/api/sports/status")
def sports_status(): return sports_store.status()

@app.get("/api/sports/overview")
def sports_overview(): return sports_store.overview()

@app.get("/api/sports/football/matches")
def football_matches(competition: Optional[str] = Query(default=None), limit: int = Query(default=30, ge=1, le=100)): return sports_store.matches(competition=competition, limit=limit)

@app.get("/api/sports/football/standings")
def football_standings(competition: str = Query(default="PL")):
    if competition not in FOOTBALL_COMPETITIONS: return {"items": [], "competition": competition, "error": "Nieznane rozgrywki."}
    return sports_store.standings(competition)

@app.get("/api/sports/football/teams")
def football_teams(): return {"items": [{"name": "Wisła Kraków", "favorite": True}, {"name": "AC Milan", "favorite": True}], "provider": "football-data.org"}

@app.get("/api/sports/mma/events")
def mma_events(): return {"items": [], "status": "provider_required", "message": sports_store.status()["mma"]["message"]}

@app.get("/api/sports/mma/fighters")
def mma_fighters(): return {"items": [], "status": "provider_required", "message": sports_store.status()["mma"]["message"]}

@app.get("/api/sports/nfl/schedule")
def nfl_schedule(): return {"items": [], "status": "provider_required", "message": sports_store.status()["nfl"]["message"]}

@app.get("/api/sports/nfl/standings")
def nfl_standings(): return {"items": [], "status": "provider_required", "message": sports_store.status()["nfl"]["message"]}

@app.post("/api/sports/refresh")
def sports_refresh(force: bool = False): return sports_store.refresh(force=force)

@app.get("/api/finance/status")
def finance_status(): return finance_store.status()
@app.get("/api/finance/quotes")
def finance_quotes(): return finance_store.quotes()
@app.get("/api/finance/history")
def finance_history(symbol: str, period: str = Query(default="1M")): return finance_store.history(symbol, period)
@app.post("/api/finance/refresh")
def finance_refresh(force: bool = False): return finance_store.refresh(force=force)

@app.get("/api/weather")
def weather(location: str = Query(default="Skawina"), force: bool = False, latitude: Optional[float] = Query(default=None, ge=-90, le=90), longitude: Optional[float] = Query(default=None, ge=-180, le=180)):
    if (latitude is None) != (longitude is None): return {"status":"error","message":"Podaj jednocześnie szerokość i długość geograficzną."}
    return weather_store.get(location=location, force=force, latitude=latitude, longitude=longitude)
@app.post("/api/weather/geolocation")
def weather_geolocation(payload: dict = Body(...)):
    latitude, longitude = payload.get('latitude'), payload.get('longitude')
    if not isinstance(latitude, (int,float)) or not isinstance(longitude, (int,float)) or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return {"status":"error","message":"Nieprawidłowe współrzędne lokalizacji."}
    return weather_store.get(location='Moja lokalizacja', force=False, latitude=latitude, longitude=longitude)

@app.get("/api/entertainment/status")
def entertainment_status(): return entertainment_store.status()
@app.get("/api/entertainment/trending")
def entertainment_trending(kind: str = Query(default="all"), window: str = Query(default="week")):
    if kind not in {"all", "movie", "tv"} or window not in {"day", "week"}: return {"status":"error","items":[],"message":"Nieprawidłowy zakres TMDB."}
    return entertainment_store.trending(kind, window)
@app.get("/api/entertainment/upcoming")
def entertainment_upcoming(kind: str = Query(default="movie"), page: int = Query(default=1, ge=1, le=20)):
    if kind not in {"movie", "tv"}: return {"status":"error","items":[],"message":"Nieprawidłowy typ produkcji."}
    return entertainment_store.upcoming(kind, page)
@app.get("/api/entertainment/search")
def entertainment_search(query: str, kind: str = Query(default="multi"), page: int = Query(default=1, ge=1, le=20)):
    if kind not in {"multi", "movie", "tv"}: return {"status":"error","items":[],"message":"Nieprawidłowy typ wyszukiwania."}
    return entertainment_store.search(query, kind, page)
@app.get("/api/entertainment/catalog")
def entertainment_catalog(filter: str = Query(default="all")):
    if filter not in {"all","netflix","disney","marvel","star-wars","cinema"}: return {"status":"error","items":[],"message":"Nieprawidłowy filtr rozrywki."}
    return entertainment_store.catalog(filter)
@app.get("/api/entertainment/{kind}/{item_id}")
def entertainment_details(kind: str, item_id: int):
    if kind not in {"movie", "tv"}: return {"status":"error","items":[],"message":"Nieprawidłowy typ produkcji."}
    return entertainment_store.details(kind, item_id)
@app.get("/api/integrations/status")
def integrations(): return integrations_status()
@app.get("/api/integrations/analytics/properties")
def analytics_properties_endpoint(): return {"status":"ok","items":analytics_properties()}
@app.get("/api/integrations/google/auth-url")
def google_auth(scope: str = Query(...)):
    requested = [item.strip() for item in scope.split() if item.strip()]
    if len(requested) != 1 or requested[0].rsplit('/', 1)[-1] not in {'gmail.readonly', 'analytics.readonly'}:
        return {"status":"error","message":"Dozwolone są wyłącznie zakresy read-only Gmail i Analytics."}
    try: url,_ = begin_google_auth(requested[0])
    except ValueError: return {"status":"error","message":"Nieprawidłowy zakres Google OAuth."}
    return {"status":"ok","url":url}
@app.get("/api/integrations/google/callback", response_class=HTMLResponse)
def google_callback_endpoint(code: Optional[str] = Query(default=None), state: Optional[str] = Query(default=None), error: Optional[str] = Query(default=None)):
    result = google_callback(code=code, state=state, error=error)
    return HTMLResponse(content=oauth_result_page(result), status_code=200 if result.get("status") == "ok" else 400)
@app.get("/api/integrations/gmail/messages")
def gmail_messages_endpoint(limit: int = Query(default=10, ge=1, le=50)): return gmail_messages(limit)
@app.get("/api/integrations/gmail/status")
def gmail_status_endpoint(): return gmail_status()
@app.get("/api/integrations/analytics/report")
def analytics_report_endpoint(property_id: Optional[str] = Query(default=None), days: int = Query(default=7)): return analytics_report(property_id, days)
@app.get("/api/integrations/calendar/events")
def calendar_events_endpoint(start: Optional[str] = Query(default=None), end: Optional[str] = Query(default=None), calendar_id: Optional[str] = Query(default=None)):
    return calendar_events(start=start, end=end, calendar_id=calendar_id)
@app.get("/api/integrations/calendar/calendars")
def calendar_calendars_endpoint():
    try: return {"status":"ok","items":discover_calendars(),"source":"iCloud CalDAV"}
    except (CalendarAuthError, CalendarConnectionError) as error: return {"status":"error","items":[],"message":str(error),"source":"iCloud CalDAV"}
@app.get("/api/integrations/calendar/status")
def calendar_status_endpoint(): return calendar_status()
