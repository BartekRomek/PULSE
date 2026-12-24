"""Open-Meteo weather adapter with geocoding and local cache."""
from __future__ import annotations
import json,sqlite3,urllib.parse,urllib.request
from datetime import datetime,timezone
from pathlib import Path
from time import monotonic
DB_PATH=Path(__file__).resolve().parent/'pulse.db'; COOLDOWN=15*60
class WeatherStore:
    def __init__(self,path=DB_PATH): self.path=path; self.last=0; self.init()
    def db(self): c=sqlite3.connect(self.path); c.row_factory=sqlite3.Row; return c
    def init(self):
        with self.db() as d: d.execute('CREATE TABLE IF NOT EXISTS weather_cache (location TEXT PRIMARY KEY, payload TEXT, fetched_at TEXT)')
    def get(self,location='Skawina',force=False,latitude=None,longitude=None):
        if not force and monotonic()-self.last<COOLDOWN:
            with self.db() as d:
                row=d.execute('SELECT * FROM weather_cache WHERE location=?',(location,)).fetchone()
                if row: return {**json.loads(row['payload']),'updated_at':row['fetched_at'],'status':'cached'}
        self.last=monotonic()
        try:
            if latitude is not None and longitude is not None:
                geo=self.fetch('https://geocoding-api.open-meteo.com/v1/reverse?'+urllib.parse.urlencode({'latitude':latitude,'longitude':longitude,'count':1,'language':'pl','format':'json'}))
            else:
                geo=self.fetch('https://geocoding-api.open-meteo.com/v1/search?'+urllib.parse.urlencode({'name':location,'count':1,'language':'pl','format':'json'}))
        except Exception as error:
            return {'status':'error','message':f'Nie udało się pobrać geolokalizacji.'}
        place=(geo.get('results') or [None])[0]
        if not place: return {'status':'empty','message':'Nie znaleziono lokalizacji.'}
        params={'latitude':place['latitude'],'longitude':place['longitude'],'current':'temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m,wind_direction_10m,surface_pressure,cloud_cover,uv_index','hourly':'temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code,wind_speed_10m,wind_direction_10m,cloud_cover,uv_index','daily':'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,uv_index_max,sunrise,sunset,moonrise,moonset,moon_phase','forecast_days':7,'timezone':'Europe/Warsaw'}
        try:
            payload=self.fetch('https://api.open-meteo.com/v1/forecast?'+urllib.parse.urlencode(params))
        except Exception:
            return {'status':'error','message':'Nie udało się pobrać prognozy.'}
        data={'status':'ok','location':{'name':place['name'],'country':place.get('country')},'current':payload.get('current',{}),'hourly':payload.get('hourly',{}),'daily':payload.get('daily',{}),'source':'Open-Meteo'}; now=datetime.now(timezone.utc).isoformat()
        with self.db() as d: d.execute('INSERT OR REPLACE INTO weather_cache VALUES (?,?,?)',(location,json.dumps(data),now))
        return {**data,'updated_at':now}
    def fetch(self,url):
        req=urllib.request.Request(url,headers={'User-Agent':'PULSE/0.1'})
        with urllib.request.urlopen(req,timeout=8) as r: return json.loads(r.read())
store=WeatherStore()
