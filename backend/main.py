"""PULSE local API and News Center endpoints."""
from datetime import datetime, timezone
import json
from typing import Optional
from pydantic import BaseModel, Field
from fastapi import Body, FastAPI, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from .news import CATEGORIES, SOURCES, store
from .sports import FOOTBALL_COMPETITIONS, store as sports_store
from .finance import store as finance_store
from .weather import store as weather_store
from .entertainment import store as entertainment_store
from .integrations import status as integrations_status, analytics_properties
from .private_integrations import begin_google_auth, google_callback, oauth_result_page, gmail_messages, gmail_status, analytics_report, calendar_events, calendar_status, discover_calendars, _ics_sources, CalendarAuthError, CalendarConnectionError
from .jarvis import JarvisCore
app=FastAPI(title="PULSE API",version="0.1.0")
jarvis_core = JarvisCore()
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173"],allow_methods=["*"],allow_headers=["*"])
@app.get("/api/health")
def health(): return {"status":"ok","service":"api","storage":"local","updated_at":datetime.now(timezone.utc).isoformat()}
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

class JarvisConfirmRequest(BaseModel):
    confirmation_id: str = Field(..., min_length=10, max_length=100)
    conversation_id: Optional[str] = Field(default=None, max_length=100)


class JarvisResetResponse(BaseModel):
    status: str
    conversation_id: str
    reset: bool


class SportsFavoriteRequest(BaseModel):
    sport: str = Field(..., min_length=2, max_length=40)
    provider: str = Field(..., min_length=2, max_length=40)
    provider_id: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=160)
    country: Optional[str] = Field(default=None, max_length=100)
    league: Optional[str] = Field(default=None, max_length=160)
    season: Optional[str] = Field(default=None, max_length=40)
    crest_url: Optional[str] = Field(default=None, max_length=500)
    metadata: dict = Field(default_factory=dict)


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

@app.post("/api/jarvis/confirm")
def jarvis_confirm(payload: JarvisConfirmRequest):
    return jarvis_core.confirm(payload.confirmation_id, payload.conversation_id)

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

@app.get("/api/sports/status")
def sports_status(): return sports_store.status()

@app.get("/api/sports/overview")
def sports_overview(): return sports_store.overview()

@app.get("/api/sports/teams/search")
def sports_team_search(q: str = Query(..., min_length=2, max_length=100), sport: Optional[str] = Query(default=None, max_length=40)):
    return sports_store.search_teams(q, sport)

@app.get("/api/sports/teams/{provider_id}")
def sports_team(provider_id: str): return sports_store.team(provider_id)

@app.get("/api/sports/teams/{provider_id}/profile")
def sports_team_profile(provider_id: str): return sports_store.team_profile(provider_id)

@app.get("/api/sports/favorites")
def sports_favorites(sport: Optional[str] = Query(default=None, max_length=40)): return {"items": sports_store.favorites(sport)}

@app.post("/api/sports/favorites")
def sports_add_favorite(payload: SportsFavoriteRequest): return sports_store.add_favorite(payload.model_dump())

@app.delete("/api/sports/favorites/{favorite_id}")
def sports_remove_favorite(favorite_id: int): return sports_store.remove_favorite(favorite_id)

@app.get("/api/sports/football/matches")
def football_matches(view: str = Query(default="all"), team_id: Optional[str] = Query(default=None), competition: Optional[str] = Query(default=None), limit: int = Query(default=30, ge=1, le=100)):
    if view != "stored":
        result = sports_store.matchday(view=view, team_id=team_id, competition=competition)
        result["items"] = result.get("items", [])[:limit]
        return result
    return sports_store.matches(competition=competition, limit=limit)

@app.get("/api/sports/football/matches/{event_id}")
def football_match_detail(event_id: str): return sports_store.match_detail(event_id)

@app.get("/api/sports/football/competitions")
def football_competitions(): return sports_store.competitions()

@app.get("/api/sports/football/competitions/{competition_id}")
def football_competition(competition_id: str): return sports_store.competition(competition_id)

@app.get("/api/sports/football/competitions/{competition_id}/table")
def football_competition_table(competition_id: str, season: Optional[str] = Query(default=None)): return sports_store.competition_table(competition_id, season)

@app.get("/api/sports/football/competitions/{competition_id}/matches")
def football_competition_matches(competition_id: str, season: Optional[str] = Query(default=None), matchday: Optional[int] = Query(default=None, ge=1), status: Optional[str] = Query(default=None)): return sports_store.competition_matches(competition_id, season, matchday, status)

@app.get("/api/sports/football/competitions/{competition_id}/seasons")
def football_competition_seasons(competition_id: str):
    result = sports_store.competition(competition_id)
    return {"status": result.get("status"), "items": (result.get("item") or {}).get("seasons", []), "message": result.get("message")}

@app.get("/api/sports/football/standings")
def football_standings(competition: str = Query(default="PL")):
    if competition not in FOOTBALL_COMPETITIONS: return {"items": [], "competition": competition, "error": "Nieznane rozgrywki."}
    return sports_store.standings(competition)

@app.get("/api/sports/football/teams")
def football_teams(): return {"items": sports_store.favorites("football"), "provider": "TheSportsDB"}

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
    try: return {"status":"ok","items":discover_calendars()+[{key:value for key,value in source.items() if key != 'url'} for source in _ics_sources()],"source":"CalDAV/ICS"}
    except (CalendarAuthError, CalendarConnectionError) as error: return {"status":"error","items":[],"message":str(error),"source":"iCloud CalDAV"}
@app.get("/api/integrations/calendar/status")
def calendar_status_endpoint(): return calendar_status()
