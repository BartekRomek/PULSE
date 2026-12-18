"""Local finance adapters with explicit freshness and free-tier limits."""
from __future__ import annotations
import json, os, sqlite3, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic, sleep

DB_PATH=Path(__file__).resolve().parent/'pulse.db'; NBP='https://api.nbp.pl/api'; ALPHA='https://www.alphavantage.co/query'; COINGECKO='https://api.coingecko.com/api/v3'; COOLDOWN=15*60

class FinanceStore:
    def __init__(self,path=DB_PATH): self.path,self.last=path,0; self.init()
    def db(self): c=sqlite3.connect(self.path); c.row_factory=sqlite3.Row; return c
    def init(self):
        with self.db() as d:
            d.execute('CREATE TABLE IF NOT EXISTS finance_quotes (id TEXT PRIMARY KEY, category TEXT, symbol TEXT, value REAL, unit TEXT, change_pct REAL, as_of TEXT, freshness TEXT, source TEXT, raw_json TEXT)')
            d.execute('CREATE TABLE IF NOT EXISTS finance_fetches (resource TEXT PRIMARY KEY, fetched_at TEXT, status TEXT, error TEXT)')
            d.execute('CREATE TABLE IF NOT EXISTS finance_history_cache (cache_key TEXT PRIMARY KEY, fetched_at TEXT, payload TEXT)')
    def fetch(self,url,headers=None):
        req=urllib.request.Request(url,headers={'User-Agent':'PULSE/0.1',**(headers or {})})
        with urllib.request.urlopen(req,timeout=8) as r: return json.loads(r.read())
    def save(self,item):
        with self.db() as d: d.execute('INSERT OR REPLACE INTO finance_quotes VALUES (?,?,?,?,?,?,?,?,?,?)',tuple(item.values()))
    def record(self,resource,now,status,error=None):
        with self.db() as d: d.execute('INSERT OR REPLACE INTO finance_fetches VALUES (?,?,?,?)',(resource,now,status,error))
    def refresh(self,force=False):
        persisted=False
        if not force:
            with self.db() as d:
                row=d.execute("SELECT fetched_at FROM finance_fetches WHERE status='ok' ORDER BY fetched_at DESC LIMIT 1").fetchone()
                if row:
                    try: persisted=(datetime.now(timezone.utc)-datetime.fromisoformat(row['fetched_at'])).total_seconds()<COOLDOWN
                    except ValueError: pass
        if not force and (persisted or monotonic()-self.last<COOLDOWN): return {'status':'cooldown','message':'Dane są aktualne; odświeżanie ograniczone do 15 minut.'}
        self.last=monotonic(); now=datetime.now(timezone.utc).isoformat(); items=[]; errors=[]
        for loader in (self.refresh_nbp,self.refresh_market,self.refresh_metals,self.refresh_crypto):
            try: items.extend(loader(now))
            except Exception as e: errors.append(str(e))
        return {'status':'ok' if items else 'error','items':len(items),'updated_at':now,'errors':errors}
    def refresh_nbp(self,now):
        table=self.fetch(f'{NBP}/exchangerates/tables/a/?format=json')[0]; wanted={'EUR':'EUR/PLN','USD':'USD/PLN','GBP':'GBP/PLN','CHF':'CHF/PLN'}; items=[]
        for rate in table.get('rates',[]):
            if rate['code'] in wanted:
                item={'id':f"nbp:{rate['code']}",'category':'currency','symbol':wanted[rate['code']],'value':rate['mid'],'unit':'PLN','change_pct':None,'as_of':table['effectiveDate'],'freshness':'ostatnia tabela referencyjna NBP','source':'NBP','raw_json':json.dumps(rate)}; self.save(item); items.append(item)
        eur=next((item for item in items if item['symbol']=='EUR/PLN'),None); usd=next((item for item in items if item['symbol']=='USD/PLN'),None)
        if eur and usd:
            self.save({'id':'nbp:EURUSD','category':'currency','symbol':'EUR/USD','value':eur['value']/usd['value'],'unit':'USD','change_pct':None,'as_of':table['effectiveDate'],'freshness':'kurs pochodny z tabeli NBP; nie live','source':'NBP (EUR/PLN ÷ USD/PLN)','raw_json':json.dumps({'eur_pln':eur['value'],'usd_pln':usd['value']})})
        try:
            gold=self.fetch(f'{NBP}/cenyzlota/?format=json')[0]
            self.save({'id':'nbp:XAU','category':'metal','symbol':'XAU','value':gold['cena'],'unit':'PLN/g','change_pct':None,'as_of':gold['data'],'freshness':'ostatnia cena złota NBP','source':'NBP Gold','raw_json':json.dumps(gold)})
        except Exception: pass
        self.record('nbp',now,'ok'); return items
    def refresh_market(self,now):
        key=os.getenv('ALPHAVANTAGE_API_KEY')
        if not key: return []
        stocks=[s.strip().upper() for s in os.getenv('FINANCE_STOCK_SYMBOLS','AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,BRK.B').split(',') if s.strip()]
        indices=[s.strip().upper() for s in os.getenv('FINANCE_INDEX_SYMBOLS','SPX,DJI,IXIC').split(',') if s.strip()]
        items=[]
        errors=[]; symbols=[(s,'stock') for s in stocks[:8]]+[(s,'index') for s in indices[:3]]
        for index,symbol in enumerate(symbols):
            symbol, category = symbol
            try:
                if index: sleep(1.1)
                data=self.fetch(f'{ALPHA}?'+urllib.parse.urlencode({'function':'GLOBAL_QUOTE','symbol':symbol,'apikey':key})); q=data.get('Global Quote',{})
                if not q.get('05. price'): raise RuntimeError(data.get('Note') or data.get('Information') or f'Brak notowań dla {symbol}.')
                item={'id':f'alpha:{category}:{symbol}','category':category,'symbol':symbol,'value':float(q['05. price']),'unit':q.get('08. currency','USD'),'change_pct':float(q.get('10. change percent','0%').strip('%')),'as_of':q.get('07. latest trading day',''),'freshness':'ostatnia sesja; nie oznacza danych live','source':'Alpha Vantage','raw_json':json.dumps(q)}; self.save(item); items.append(item)
            except Exception as error: errors.append(symbol)
        self.record('market',now,'ok' if items else 'error','Brak danych dla: '+','.join(errors) if errors else None); return items
    def refresh_metals(self,now):
        key=os.getenv('ALPHAVANTAGE_API_KEY')
        if not key: return []
        data=self.fetch(f'{ALPHA}?'+urllib.parse.urlencode({'function':'GOLD_SILVER_SPOT','symbol':'XAG','apikey':key})); price=data.get('price') or data.get('value')
        if price is None: self.record('metals',now,'empty'); return []
        item={'id':'alpha:XAG','category':'metal','symbol':'XAG','value':float(price),'unit':'USD/oz','change_pct':None,'as_of':data.get('timestamp') or now,'freshness':'spot API; nie oznacza danych live','source':'Alpha Vantage','raw_json':json.dumps(data)}; self.save(item); self.record('metals',now,'ok'); return [item]
    def refresh_crypto(self,now):
        key=os.getenv('COINGECKO_API_KEY')
        if not key: return []
        ids=os.getenv('FINANCE_CRYPTO_IDS','bitcoin,ethereum,solana'); data=self.fetch(f'{COINGECKO}/simple/price?'+urllib.parse.urlencode({'ids':ids,'vs_currencies':'usd','include_24hr_change':'true'}),{'x-cg-demo-api-key':key}); items=[]
        for coin,q in data.items():
            item={'id':f'coingecko:{coin}','category':'crypto','symbol':f'{coin.upper()}/USD','value':q['usd'],'unit':'USD','change_pct':q.get('usd_24h_change'),'as_of':now,'freshness':'snapshot API; nie oznacza danych live','source':'CoinGecko Demo','raw_json':json.dumps(q)}; self.save(item); items.append(item)
        self.record('crypto',now,'ok'); return items
    def quotes(self):
        with self.db() as d: rows=d.execute('SELECT * FROM finance_quotes ORDER BY category,symbol').fetchall(); updated=d.execute("SELECT MAX(fetched_at) FROM finance_fetches WHERE status='ok'").fetchone()[0]
        return {'items':[dict(r) for r in rows],'updated_at':updated,'provider':'mixed','status':'ok' if rows else 'empty'}
    def history(self,symbol,period='1M'):
        periods={'1D':1,'1W':7,'1M':30,'3M':90,'1Y':365,'MAX':3650}
        if period not in periods: return {'status':'error','items':[],'message':'Nieobsługiwany przedział czasu.'}
        with self.db() as d: row=d.execute('SELECT * FROM finance_quotes WHERE symbol=? ORDER BY as_of DESC LIMIT 1',(symbol,)).fetchone()
        if not row: return {'status':'unavailable','items':[],'message':'Brak skonfigurowanego instrumentu lub historii dla tego symbolu.'}
        cache_key=f'v2:{symbol}:{period}'
        with self.db() as d:
            cached=d.execute('SELECT fetched_at,payload FROM finance_history_cache WHERE cache_key=?',(cache_key,)).fetchone()
        if cached:
            try:
                if (datetime.now(timezone.utc)-datetime.fromisoformat(cached['fetched_at'])).total_seconds() < COOLDOWN:
                    result=json.loads(cached['payload']); result['cached']=True; return result
            except (ValueError,json.JSONDecodeError): pass
        end=datetime.now(timezone.utc).date(); start=end-timedelta(days=periods[period]); category=row['category']; items=[]
        try:
            if symbol=='EUR/USD':
                if periods[period]>93: return {'status':'unavailable','items':[],'message':'Historia EUR/USD z NBP jest dostępna w tym adapterze maksymalnie przez 3 miesiące.'}
                eur_data=self.fetch(f'{NBP}/exchangerates/rates/a/eur/{start.isoformat()}/{end.isoformat()}/?format=json').get('rates',[]); usd_data=self.fetch(f'{NBP}/exchangerates/rates/a/usd/{start.isoformat()}/{end.isoformat()}/?format=json').get('rates',[])
                usd_by_date={rate['effectiveDate']:rate['mid'] for rate in usd_data}
                items=[{'date':rate['effectiveDate'],'value':rate['mid']/usd_by_date[rate['effectiveDate']],'unit':row['unit']} for rate in eur_data if rate['effectiveDate'] in usd_by_date]
            elif category=='currency':
                if periods[period]>93: return {'status':'unavailable','items':[],'message':'NBP udostępnia w tym adapterze maksymalnie 3 miesiące historii.'}
                code=symbol.split('/')[0]; data=self.fetch(f'{NBP}/exchangerates/rates/a/{code}/{start.isoformat()}/{end.isoformat()}/?format=json')
                items=[{'date':rate['effectiveDate'],'value':rate['mid'],'unit':row['unit']} for rate in data.get('rates',[])]
            elif symbol=='XAU' and row['source']=='NBP Gold':
                if periods[period]>93: return {'status':'unavailable','items':[],'message':'NBP udostępnia w tym adapterze maksymalnie 3 miesiące historii złota.'}
                data=self.fetch(f'{NBP}/cenyzlota/{start.isoformat()}/{end.isoformat()}/?format=json')
                items=[{'date':point['data'],'value':point['cena'],'unit':row['unit']} for point in data]
            elif symbol=='XAG':
                data=self.fetch(f'{ALPHA}?'+urllib.parse.urlencode({'function':'GOLD_SILVER_HISTORY','symbol':'XAG','interval':'daily','apikey':os.getenv('ALPHAVANTAGE_API_KEY','')})); series=data.get('data',data.get('prices',[]))
                for point in series:
                    day=point.get('date') or point.get('timestamp','')[:10]
                    value=point.get('value') or point.get('price')
                    if day and value is not None and start.isoformat()<=day<=end.isoformat(): items.append({'date':day,'value':float(value),'unit':row['unit']})
            elif category=='stock':
                data=self.fetch(f'{ALPHA}?'+urllib.parse.urlencode({'function':'TIME_SERIES_DAILY','symbol':symbol,'outputsize':'compact','apikey':os.getenv('ALPHAVANTAGE_API_KEY','')})); series=data.get('Time Series (Daily)',{})
                items=[{'date':day,'value':float(values['4. close']),'unit':row['unit']} for day,values in sorted(series.items()) if start.isoformat()<=day<=end.isoformat()]
            elif category=='crypto':
                coin=symbol.split('/')[0].lower(); data=self.fetch(f'{COINGECKO}/coins/{coin}/market_chart?'+urllib.parse.urlencode({'vs_currency':'usd','days':periods[period]}),{'x-cg-demo-api-key':os.getenv('COINGECKO_API_KEY','')})
                items=[{'date':datetime.fromtimestamp(point[0]/1000,timezone.utc).date().isoformat(),'value':point[1],'unit':'USD'} for point in data.get('prices',[])]
            else: return {'status':'unavailable','items':[],'message':'Dostawca nie udostępnia historii dla tego instrumentu.'}
            result={'status':'ok' if items else 'unavailable','items':items,'symbol':symbol,'period':period,'source':row['source'],'freshness':row['freshness'],'message':None if items else 'Dostawca nie zwrócił punktów historii.'}
            with self.db() as d: d.execute('INSERT OR REPLACE INTO finance_history_cache VALUES (?,?,?)',(cache_key,datetime.now(timezone.utc).isoformat(),json.dumps(result)))
            return result
        except Exception: return {'status':'error','items':[],'symbol':symbol,'period':period,'message':'Nie udało się pobrać historii od dostawcy.'}
    def status(self):
        alpha=bool(os.getenv('ALPHAVANTAGE_API_KEY')); cg=bool(os.getenv('COINGECKO_API_KEY'))
        return {'nbp':{'enabled':True,'authorized':True,'message':'Publiczne kursy referencyjne walut NBP.'},'markets':{'enabled':alpha,'authorized':alpha,'message':'Alpha Vantage: dane ostatniej sesji; klucz free tier wymagany.' if alpha else 'Adapter gotowy; wymaga własnego bezpłatnego klucza Alpha Vantage. Nie oznaczamy danych jako live.'},'crypto':{'enabled':cg,'authorized':cg,'message':'CoinGecko Demo: snapshot z limitami planu bezpłatnego.' if cg else 'Adapter gotowy; wymaga własnego klucza CoinGecko Demo.'}}
store=FinanceStore()
