"""TMDB adapter for trending, search, releases and movie/TV details."""
from __future__ import annotations
import json, os, sqlite3, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from time import time
DB_PATH=Path(__file__).resolve().parent/'pulse.db'; BASE='https://api.themoviedb.org/3'; IMAGE='https://image.tmdb.org/t/p/w500'; CACHE_TTL=15*60
class EntertainmentStore:
    def __init__(self,path=DB_PATH): self.path=path; self.init()
    def db(self): c=sqlite3.connect(self.path); c.row_factory=sqlite3.Row; return c
    def init(self):
        with self.db() as d: d.execute('CREATE TABLE IF NOT EXISTS entertainment_cache (resource TEXT PRIMARY KEY,payload TEXT,fetched_at TEXT)')
    def status(self):
        enabled=bool(os.getenv('TMDB_READ_ACCESS_TOKEN')); return {'enabled':enabled,'authorized':enabled,'provider':'TMDB','message':'TMDB oczekuje na TMDB_READ_ACCESS_TOKEN.' if not enabled else 'TMDB jest skonfigurowane.','image_base':IMAGE}
    def request(self,resource,params=None):
        token=os.getenv('TMDB_READ_ACCESS_TOKEN')
        if not token: return {'status':'authorization_required','items':[],'message':self.status()['message']}
        url=f'{BASE}/{resource.lstrip("/")}' + (('?'+urllib.parse.urlencode(params)) if params else '')
        with self.db() as d:
            cached=d.execute('SELECT payload,fetched_at FROM entertainment_cache WHERE resource=?',(url,)).fetchone()
        if cached:
            try:
                age=(datetime.now(timezone.utc)-datetime.fromisoformat(cached['fetched_at'])).total_seconds()
                if age < CACHE_TTL:
                    data=json.loads(cached['payload'])
                    return {'status':'cached','items':[self.normalize(x) for x in data.get('results',[])],'updated_at':cached['fetched_at'],'source':'TMDB','page':data.get('page'),'total_pages':data.get('total_pages')}
            except (ValueError, json.JSONDecodeError): pass
        req=urllib.request.Request(url,headers={'Authorization':f'Bearer {token}','Accept':'application/json','User-Agent':'PULSE/0.1'})
        try:
            with urllib.request.urlopen(req,timeout=8) as r: data=json.loads(r.read())
            now=datetime.now(timezone.utc).isoformat()
            with self.db() as d: d.execute('INSERT OR REPLACE INTO entertainment_cache VALUES (?,?,?)',(url,json.dumps(data),now))
            return {'status':'ok','items':[self.normalize(x) for x in data.get('results',[])],'updated_at':now,'source':'TMDB','page':data.get('page'),'total_pages':data.get('total_pages')}
        except Exception as e: return {'status':'error','items':[],'message':str(e),'source':'TMDB'}
    def normalize(self,item):
        result=dict(item); path=result.get('poster_path') or result.get('backdrop_path'); result['image_url']=f'{IMAGE}{path}' if path else None; return result
    def trending(self,kind='all',window='week'): return self.request(f'trending/{kind}/{window}',{'language':'pl-PL','region':'PL'})
    def upcoming(self,kind='movie',page=1,region='PL'):
        return self.request('movie/upcoming' if kind=='movie' else 'tv/on_the_air',{'page':page,'region':region,'language':'pl-PL'} if kind=='movie' else {'page':page,'language':'pl-PL'})
    def search(self,query,kind='multi',page=1):
        if not query.strip(): return {'status':'empty','items':[],'message':'Podaj frazę wyszukiwania.'}
        return self.request(f'search/{kind}',{'query':query.strip(),'page':page,'include_adult':'false','language':'pl-PL','region':'PL'})
    def details(self,kind,item_id): return self.request(f'{kind}/{int(item_id)}',{'language':'pl-PL','append_to_response':'credits,videos'})
    def catalog(self,filter_name='all'):
        if filter_name=='all': return self.trending('all','week')
        if filter_name=='cinema': return self.request('movie/now_playing',{'language':'pl-PL','region':'PL','page':1})
        if filter_name in {'netflix','disney'}:
            provider='8' if filter_name=='netflix' else '337'
            movie=self.request('discover/movie',{'language':'pl-PL','region':'PL','watch_region':'PL','with_watch_providers':provider,'with_watch_monetization_types':'flatrate','sort_by':'popularity.desc','include_adult':'false','page':1})
            tv=self.request('discover/tv',{'language':'pl-PL','watch_region':'PL','with_watch_providers':provider,'with_watch_monetization_types':'flatrate','sort_by':'popularity.desc','page':1})
            return {'status':'ok' if movie.get('status') in {'ok','cached'} or tv.get('status') in {'ok','cached'} else movie.get('status'),'items':(movie.get('items',[])[:10]+tv.get('items',[])[:10]),'source':'TMDB · watch providers PL','updated_at':movie.get('updated_at') or tv.get('updated_at')}
        params={'language':'pl-PL','sort_by':'popularity.desc','include_adult':'false','page':1}
        if filter_name=='marvel': params['with_companies']='420'
        if filter_name=='star-wars': params['with_keywords']='2095'
        movie=self.request('discover/movie',params); tv=self.request('discover/tv',params)
        return {'status':'ok','items':movie.get('items',[])[:10]+tv.get('items',[])[:10],'source':'TMDB · metadane produkcji','updated_at':movie.get('updated_at') or tv.get('updated_at')}
    def get(self,resource='trending/all/week'):
        if resource=='trending/all/week': return self.trending()
        if resource=='movie/upcoming': return self.upcoming('movie')
        return self.request(resource)
store=EntertainmentStore()
