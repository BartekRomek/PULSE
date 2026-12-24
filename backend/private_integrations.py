"""Opt-in read-only Google and iCloud clients plus local Google OAuth callback."""
from __future__ import annotations
import base64, html, json, os, secrets, sqlite3, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, time as dt_time, timedelta, timezone
from zoneinfo import ZoneInfo
from .integrations import analytics_properties
from pathlib import Path

GOOGLE_TOKEN='https://oauth2.googleapis.com/token'; GMAIL_API='https://gmail.googleapis.com/gmail/v1/users/me'; GA_API='https://analyticsdata.googleapis.com/v1beta'
GOOGLE_SCOPES={'gmail.readonly':('https://www.googleapis.com/auth/gmail.readonly','GMAIL_REFRESH_TOKEN','Gmail'),'analytics.readonly':('https://www.googleapis.com/auth/analytics.readonly','GA_REFRESH_TOKEN','Google Analytics')}
STATE_TTL=600; ENV_PATH=Path(os.getenv('PULSE_ENV_FILE',Path(__file__).resolve().parents[1]/'.env')); _PENDING={}; _LOCK=threading.Lock()

class GoogleOAuthError(Exception): pass

def _json(url,method='GET',headers=None,body=None):
    req=urllib.request.Request(url,data=body,headers={'User-Agent':'PULSE/0.1',**(headers or {})},method=method)
    with urllib.request.urlopen(req,timeout=8) as response: return json.loads(response.read())

def _redirect_uri(): return os.getenv('GOOGLE_REDIRECT_URI','http://localhost:8000/api/integrations/google/callback')

def _scope_key(scope):
    for key,(url,_,_) in GOOGLE_SCOPES.items():
        if scope in {key,url}: return key
    raise ValueError('Niedozwolony zakres Google OAuth.')

def google_auth_url(scope,state=None):
    key=_scope_key(scope); url=GOOGLE_SCOPES[key][0]
    params={'client_id':os.getenv('GOOGLE_CLIENT_ID',''),'redirect_uri':_redirect_uri(),'response_type':'code','access_type':'offline','prompt':'consent','scope':url}
    if state: params['state']=state
    return 'https://accounts.google.com/o/oauth2/v2/auth?'+urllib.parse.urlencode(params)

def begin_google_auth(scope):
    key=_scope_key(scope); state=secrets.token_urlsafe(32); now=time.time()
    with _LOCK:
        for old,(_,created) in list(_PENDING.items()):
            if now-created>STATE_TTL: _PENDING.pop(old,None)
        _PENDING[state]=(key,now)
    return google_auth_url(key,state),state

def _consume_state(state):
    with _LOCK: entry=_PENDING.pop(state,None)
    if not entry or time.time()-entry[1]>STATE_TTL: raise GoogleOAuthError('Sesja autoryzacji wygasła lub jest nieprawidłowa.')
    return entry[0]

def exchange_google_code(code):
    body=urllib.parse.urlencode({'code':code,'client_id':os.getenv('GOOGLE_CLIENT_ID',''),'client_secret':os.getenv('GOOGLE_CLIENT_SECRET',''),'redirect_uri':_redirect_uri(),'grant_type':'authorization_code'}).encode()
    try: payload=_json(GOOGLE_TOKEN,'POST',{'Content-Type':'application/x-www-form-urlencoded'},body)
    except Exception as error: raise GoogleOAuthError('Nie udało się połączyć z usługą Google.') from error
    if payload.get('error'): raise GoogleOAuthError('Google odrzuciło autoryzację.')
    if not payload.get('refresh_token'): raise GoogleOAuthError('Google nie zwróciło refresh tokena. Spróbuj ponownie z prompt=consent.')
    return payload['refresh_token']

def persist_refresh_token(env_key,token,path=None):
    if env_key not in {value[1] for value in GOOGLE_SCOPES.values()}: raise ValueError('Niedozwolona zmienna tokena.')
    target=Path(path or ENV_PATH); target.parent.mkdir(parents=True,exist_ok=True)
    try: content=target.read_text(encoding='utf-8') if target.exists() else ''
    except OSError as error: raise GoogleOAuthError('Nie udało się odczytać lokalnego pliku konfiguracji.') from error
    lines=content.splitlines(); replacement=f'{env_key}={token}'; found=False
    for index,line in enumerate(lines):
        if line.startswith(env_key+'='): lines[index]=replacement; found=True; break
    if not found: lines.append(replacement)
    data=('\n'.join(lines)+'\n').encode('utf-8')
    try:
        with tempfile.NamedTemporaryFile('wb',dir=target.parent,prefix='.pulse-env-',delete=False) as file:
            temp=Path(file.name); os.chmod(temp,0o600); file.write(data); file.flush(); os.fsync(file.fileno())
        os.replace(temp,target); os.chmod(target,0o600)
    except OSError as error:
        try: temp.unlink(missing_ok=True)
        except (UnboundLocalError,OSError): pass
        raise GoogleOAuthError('Nie udało się bezpiecznie zapisać lokalnej konfiguracji.') from error

def google_callback(code=None,state=None,error=None):
    if not state: return {'status':'error','message':'Brak wymaganych danych autoryzacji.'}
    try: key=_consume_state(state)
    except GoogleOAuthError as exc: return {'status':'error','message':str(exc)}
    if error: return {'status':'error','message':'Autoryzacja Google została odrzucona.'}
    if not code: return {'status':'error','message':'Brak authorization code.'}
    try: token=exchange_google_code(code); env_key=GOOGLE_SCOPES[key][1]; label=GOOGLE_SCOPES[key][2]; persist_refresh_token(env_key,token)
    except GoogleOAuthError as exc: return {'status':'error','message':str(exc)}
    return {'status':'ok','provider':label,'message':f'Autoryzacja {label} zakończona. Możesz zamknąć tę kartę.'}

def oauth_result_page(result):
    success=result.get('status')=='ok'; title='Autoryzacja zakończona' if success else 'Autoryzacja nieudana'; color='#b791ff' if success else '#ff8f9c'
    return f'<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PULSE — {html.escape(title)}</title><body style="margin:0;background:#100d18;color:#f7f2ff;font:16px system-ui;display:grid;place-items:center;min-height:100vh"><main style="max-width:520px;padding:40px;border:1px solid #332846;border-radius:20px;background:#17121f;box-shadow:0 20px 70px #08060d"><div style="color:{color};letter-spacing:.14em;font-size:12px">PULSE / GOOGLE OAUTH</div><h1>{html.escape(title)}</h1><p>{html.escape(result.get('message','Wystąpił błąd.'))}</p><p style="color:#a89bb8;font-size:13px">Token i authorization code nie są wyświetlane.</p></main></body></html>'

def google_access_token(refresh_token):
    body=urllib.parse.urlencode({'client_id':os.getenv('GOOGLE_CLIENT_ID',''),'client_secret':os.getenv('GOOGLE_CLIENT_SECRET',''),'refresh_token':refresh_token,'grant_type':'refresh_token'}).encode()
    return _json(GOOGLE_TOKEN,'POST',{'Content-Type':'application/x-www-form-urlencoded'},body)['access_token']

def gmail_status():
    configured=bool(os.getenv('GMAIL_REFRESH_TOKEN'))
    return {'status':'configured' if configured else 'authorization_required','authorized':configured,'message':'Gmail jest skonfigurowany.' if configured else 'Brak GMAIL_REFRESH_TOKEN.','source':'Gmail API'}

def gmail_messages(limit=10):
    refresh=os.getenv('GMAIL_REFRESH_TOKEN')
    if not refresh: return {'status':'authorization_required','items':[],'message':'Brak GMAIL_REFRESH_TOKEN.'}
    try:
        token=google_access_token(refresh); data=_json(f'{GMAIL_API}/messages?maxResults={limit}',headers={'Authorization':f'Bearer {token}'})
        items=[]
        for message in data.get('messages',[])[:limit]:
            detail=_json(f"{GMAIL_API}/messages/{urllib.parse.quote(message.get('id',''))}?format=metadata&metadataHeaders=From&metadataHeaders=Subject&metadataHeaders=Date",headers={'Authorization':f'Bearer {token}'})
            headers={item.get('name','').lower():item.get('value','') for item in detail.get('payload',{}).get('headers',[])}
            items.append({'id':detail.get('id'),'thread_id':detail.get('threadId'),'sender':headers.get('from','Nieznany nadawca'),'subject':headers.get('subject','(brak tematu)'),'date':headers.get('date'),'unread':'UNREAD' in detail.get('labelIds',[]),'snippet':detail.get('snippet','')})
        return {'status':'ok','items':items,'source':'Gmail API','updated_at':datetime.now(timezone.utc).isoformat()}
    except urllib.error.HTTPError as error:
        if error.code in {401,403}: return {'status':'reauthorization_required','items':[],'message':'Autoryzacja Gmail wygasła lub została cofnięta. Połącz Gmail ponownie.','source':'Gmail API'}
        return {'status':'error','items':[],'message':'Nie udało się pobrać wiadomości z Gmail API.','source':'Gmail API'}
    except Exception: return {'status':'error','items':[],'message':'Nie udało się pobrać wiadomości z Gmail API.','source':'Gmail API'}

def analytics_report(property_id=None, days=7):
    refresh=os.getenv('GA_REFRESH_TOKEN'); configured=analytics_properties(); allowed={item['id'] for item in configured}
    property_id=str(property_id or (configured[0]['id'] if configured else ''))
    if not refresh or not configured: return {'status':'authorization_required','items':[],'message':'Wymagane GA_REFRESH_TOKEN i skonfigurowana właściwość GA4.'}
    if property_id not in allowed: return {'status':'error','items':[],'message':'Wybrana właściwość GA4 nie jest skonfigurowana w PULSE.'}
    if days not in {7,30,90}: return {'status':'error','items':[],'message':'Zakres GA4 musi wynosić 7, 30 albo 90 dni.'}
    try:
        token=google_access_token(refresh); previous=f'{days*2}daysAgo'; current=f'{days}daysAgo'; requests=[
            {'dateRanges':[{'startDate':current,'endDate':'today'}],'metrics':[{'name':'activeUsers'},{'name':'sessions'},{'name':'screenPageViews'},{'name':'engagementRate'},{'name':'averageSessionDuration'}],'dimensions':[{'name':'date'}]},
            {'dateRanges':[{'startDate':current,'endDate':'today'},{'startDate':previous,'endDate':f'{days+1}daysAgo'}],'metrics':[{'name':'activeUsers'},{'name':'sessions'},{'name':'screenPageViews'},{'name':'engagementRate'},{'name':'averageSessionDuration'}]},
            {'dateRanges':[{'startDate':current,'endDate':'today'}],'metrics':[{'name':'activeUsers'},{'name':'sessions'}],'dimensions':[{'name':'sessionSource'}],'limit':20},
            {'dateRanges':[{'startDate':current,'endDate':'today'}],'metrics':[{'name':'screenPageViews'},{'name':'activeUsers'}],'dimensions':[{'name':'pagePath'},{'name':'pageTitle'}],'limit':20},
            {'dateRanges':[{'startDate':current,'endDate':'today'}],'metrics':[{'name':'activeUsers'},{'name':'sessions'}],'dimensions':[{'name':'deviceCategory'},{'name':'country'}],'limit':100},
        ]; body=json.dumps({'requests':requests}).encode(); data=_json(f'{GA_API}/properties/{property_id}:batchRunReports','POST',{'Authorization':f'Bearer {token}','Content-Type':'application/json'},body)
        selected=next(item for item in configured if item['id']==property_id)
        reports=data.get('reports',[]); empty={'rows':[]}
        return {'status':'ok','property':selected,'data':{'timeseries':reports[0] if len(reports)>0 else empty,'periods':reports[1] if len(reports)>1 else empty,'sources':reports[2] if len(reports)>2 else empty,'pages':reports[3] if len(reports)>3 else empty,'devices':reports[4] if len(reports)>4 else empty,'countries':reports[4] if len(reports)>4 else empty},'source':'Google Analytics Data API','updated_at':datetime.now(timezone.utc).isoformat(),'days':days}
    except Exception: return {'status':'error','items':[],'message':'Nie udało się pobrać raportu GA4.','source':'Google Analytics Data API'}

class CalendarAuthError(Exception): pass
class CalendarConnectionError(Exception): pass

def _local(element): return element.tag.rsplit('}',1)[-1]
def _href(element):
    for child in element.iter():
        if _local(child)=='href' and child.text: return child.text.strip()
    return None
def _property_href(root, name):
    for element in root.iter():
        if _local(element)==name: return _href(element)
    return None
def _absolute(base, href): return urllib.parse.urljoin(base, href or '')

def _caldav_request(url, method, body, headers=None):
    user,password=os.getenv('CALDAV_USERNAME'),os.getenv('CALDAV_APP_PASSWORD')
    auth=base64.b64encode(f'{user}:{password}'.encode()).decode()
    request=urllib.request.Request(url,data=body.encode(),headers={'Authorization':f'Basic {auth}','Content-Type':'application/xml; charset=utf-8','User-Agent':'PULSE/0.1',**(headers or {})},method=method)
    try:
        with urllib.request.urlopen(request,timeout=10) as response: return response.read()
    except urllib.error.HTTPError as error:
        if error.code in (401,403): raise CalendarAuthError('Apple odrzuciło uwierzytelnienie CalDAV. Sprawdź hasło aplikacyjne.') from error
        raise CalendarConnectionError(f'iCloud CalDAV zwrócił błąd HTTP {error.code}.') from error
    except (urllib.error.URLError,TimeoutError) as error: raise CalendarConnectionError('Nie udało się połączyć z iCloud CalDAV.') from error

def _propfind(url, properties, depth):
    caldav_names={'calendar-home-set','supported-calendar-component-set'}
    tags=''.join(f'<{"c" if tag in caldav_names else "d"}:{tag}/>' for tag in properties)
    body='<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>'+tags+'</d:prop></d:propfind>'
    return ET.fromstring(_caldav_request(url,'PROPFIND',body,{'Depth':str(depth)}))

def _response_prop(response, name):
    for propstat in response.iter():
        if _local(propstat)=='prop':
            for child in propstat:
                if _local(child)==name: return child
    return None

def discover_calendars():
    base=os.getenv('CALDAV_URL'); user=os.getenv('CALDAV_USERNAME'); password=os.getenv('CALDAV_APP_PASSWORD')
    if not base or not user or not password: raise CalendarAuthError('Wymagane CALDAV_URL, CALDAV_USERNAME i hasło aplikacyjne Apple.')
    principal_root=_propfind(base,['current-user-principal'],0); principal=_property_href(principal_root,'current-user-principal')
    if not principal: raise CalendarConnectionError('iCloud nie zwrócił principal użytkownika.')
    principal_url=_absolute(base,principal); home_root=_propfind(principal_url,['calendar-home-set'],0); home=_property_href(home_root,'calendar-home-set')
    if not home: raise CalendarConnectionError('iCloud nie zwrócił calendar-home-set.')
    home_url=_absolute(principal_url,home); root=_propfind(home_url,['resourcetype','displayname','supported-calendar-component-set'],1); calendars=[]
    for response in root.iter():
        if _local(response)!='response': continue
        href=_href(response); prop=_response_prop(response,'resourcetype')
        if not href or prop is None or not any(_local(child)=='calendar' for child in prop.iter()): continue
        name_node=_response_prop(response,'displayname'); name=(name_node.text or '').strip() if name_node is not None else 'Kalendarz'
        calendars.append({'id':_absolute(home_url,href),'name':name})
    return calendars

def _parse_ical_value(value, params):
    value=value.strip(); tzid=params.get('TZID'); all_day=params.get('VALUE')=='DATE' or ('T' not in value)
    if all_day: return date(int(value[:4]),int(value[4:6]),int(value[6:8])),True
    if value.endswith('Z'): zone=timezone.utc; value=value[:-1]
    else:
        try: zone=ZoneInfo(tzid) if tzid else timezone.utc
        except Exception: zone=timezone.utc
    return datetime.strptime(value,'%Y%m%dT%H%M%S').replace(tzinfo=zone),False

def _ical_events(payload, calendar):
    lines=[]
    for line in payload.replace('\r\n','\n').replace('\r','\n').split('\n'):
        if line.startswith((' ','\t')) and lines: lines[-1]+=line[1:]
        else: lines.append(line)
    blocks=[]; current=None
    for line in lines:
        if line=='BEGIN:VEVENT': current={}
        elif line=='END:VEVENT' and current is not None: blocks.append(current); current=None
        elif current is not None and ':' in line:
            left,value=line.split(':',1); parts=left.split(';'); key=parts[0].upper(); params={}
            for part in parts[1:]:
                if '=' in part: k,v=part.split('=',1); params[k.upper()]=v.strip('"')
            current.setdefault(key,[]).append((value,params))
    parsed=[]
    for item in blocks:
        if 'DTSTART' not in item: continue
        start,all_day=_parse_ical_value(*item['DTSTART'][0]); end=(_parse_ical_value(*item['DTEND'][0])[0] if 'DTEND' in item else (start+timedelta(days=1) if all_day else start+timedelta(hours=1)))
        def text(key): return item.get(key,[('',{})])[0][0]
        exdates=[]
        for value,params in item.get('EXDATE',[]):
            for one in value.split(','): exdates.append(_parse_ical_value(one,params)[0])
        parsed.append({'uid':text('UID'),'title':text('SUMMARY') or 'Bez tytułu','location':text('LOCATION'),'start':start,'end':end,'all_day':all_day,'rrule':text('RRULE'),'exdates':exdates,'recurrence_id':(_parse_ical_value(*item['RECURRENCE-ID'][0])[0] if item.get('RECURRENCE-ID') else None),'calendar_id':calendar['id'],'calendar_name':calendar['name']})
    return parsed

def _as_datetime(value, end=False):
    if not value: return (datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1 if end else 0))
    if len(value)==10: parsed=datetime.fromisoformat(value).replace(tzinfo=timezone.utc); return parsed+timedelta(days=1) if end else parsed
    parsed=datetime.fromisoformat(value.replace('Z','+00:00')); return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

def _in_range(start,end,window_start,window_end):
    def utc(v): return datetime.combine(v,dt_time.min,tzinfo=timezone.utc) if isinstance(v,date) and not isinstance(v,datetime) else v.astimezone(timezone.utc)
    return utc(start)<window_end and utc(end)>window_start

def _expand_events(events, window_start, window_end):
    grouped={}
    for event in events: grouped.setdefault(event['uid'],[]).append(event)
    output=[]
    for uid,group in grouped.items():
        base=next((x for x in group if not x['recurrence_id']),group[0]); exceptions={x['recurrence_id'].isoformat():x for x in group if x['recurrence_id']}
        occurrences=[base]; rule=base['rrule']
        if rule:
            parts=dict(part.split('=',1) for part in rule.split(';') if '=' in part); freq=parts.get('FREQ'); interval=max(1,int(parts.get('INTERVAL','1'))); count=int(parts['COUNT']) if parts.get('COUNT','').isdigit() else 500; cursor=base['start']; generated=[]
            for index in range(min(count,500)):
                if index: cursor=cursor+({'DAILY':timedelta(days=interval),'WEEKLY':timedelta(days=7*interval),'MONTHLY':timedelta(days=28*interval)}.get(freq,timedelta(days=interval)))
                if cursor>=window_end+timedelta(days=370): break
                if parts.get('UNTIL') and cursor.strftime('%Y%m%dT%H%M%SZ')>parts['UNTIL'].replace('Z',''): break
                if freq=='WEEKLY' and parts.get('BYDAY') and cursor.strftime('%a')[:2].upper() not in parts['BYDAY'].split(','): continue
                generated.append({**base,'start':cursor,'end':cursor+(base['end']-base['start'])})
            occurrences=generated or occurrences
        for occurrence in occurrences:
            if occurrence['start'].isoformat() in {x.isoformat() for x in base['exdates']}: continue
            replacement=exceptions.get(occurrence['start'].isoformat()); event=replacement or occurrence
            if _in_range(event['start'],event['end'],window_start,window_end): output.append(event)
    def sort_key(event):
        value=event['start']
        return datetime.combine(value,dt_time.min,tzinfo=timezone.utc) if isinstance(value,date) and not isinstance(value,datetime) else value.astimezone(timezone.utc)
    return sorted(output,key=sort_key)

def _ics_sources():
    """Return configured public/private ICS feeds without exposing their URLs."""
    raw=os.getenv('PULSE_ICS_CALENDARS','')
    sources=[]
    for index,entry in enumerate(raw.split(';')):
        if '|' not in entry: continue
        name,url=entry.split('|',1)
        name=name.strip(); url=url.strip()
        if not name or not url.lower().startswith(('https://','http://')): continue
        sources.append({'id':f'ics:{index}','name':name,'url':url,'source':'ICS'})
    return sources

def _fetch_ics_events(source):
    request=urllib.request.Request(source['url'],headers={'User-Agent':'PULSE/0.1 calendar reader','Accept':'text/calendar,text/plain;q=0.9'})
    try:
        with urllib.request.urlopen(request,timeout=10) as response:
            payload=response.read().decode('utf-8-sig',errors='replace')
        return _ical_events(payload,source)
    except Exception as error:
        raise CalendarConnectionError(f'Nie udało się pobrać kalendarza ICS: {source["name"]}.') from error

def calendar_events(start=None,end=None,calendar_id=None):
    try:
        window_start=_as_datetime(start); window_end=_as_datetime(end,True)
        if window_end<=window_start: return {'status':'error','items':[],'message':'Parametr end musi być późniejszy niż start.'}
        if window_end-window_start>timedelta(days=366): return {'status':'error','items':[],'message':'Zakres kalendarza nie może przekraczać 366 dni.'}
        caldav_configured=bool(os.getenv('CALDAV_URL') and os.getenv('CALDAV_USERNAME') and os.getenv('CALDAV_APP_PASSWORD'))
        ics_calendars=_ics_sources()
        if not caldav_configured and not ics_calendars:
            return {'status':'authorization_required','items':[],'message':'Skonfiguruj iCloud CalDAV albo co najmniej jeden kalendarz ICS.','source':'CalDAV/ICS'}
        calendars=discover_calendars() if caldav_configured else []
        selected=[x for x in calendars+ics_calendars if not calendar_id or x['id']==calendar_id]
        if calendar_id and not selected: return {'status':'error','items':[],'message':'Nieznany kalendarz.'}
        all_events=[]; errors=[]
        caldav_selected=[calendar for calendar in selected if calendar.get('source')!='ICS']
        if caldav_selected:
            start_xml=window_start.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ'); end_xml=window_end.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            body=f'<?xml version="1.0"?><c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><d:getetag/><c:calendar-data/></d:prop><c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT"><c:time-range start="{start_xml}" end="{end_xml}"/></c:comp-filter></c:comp-filter></c:filter></c:calendar-query>'
            for calendar in caldav_selected:
                try:
                    root=ET.fromstring(_caldav_request(calendar['id'],'REPORT',body,{'Depth':'1'}))
                    for response in root.iter():
                        if _local(response)!='response': continue
                        data=_response_prop(response,'calendar-data')
                        if data is not None and data.text: all_events.extend(_ical_events(data.text,calendar))
                except (CalendarAuthError,CalendarConnectionError): errors.append(calendar['name'])
        for calendar in [item for item in selected if item.get('source')=='ICS']:
            try: all_events.extend(_fetch_ics_events(calendar))
            except CalendarConnectionError: errors.append(calendar['name'])
        status='partial' if errors else 'ok'
        result={'status':status,'items':[{'id':f"{event['uid']}:{event['start'].isoformat()}",'uid':event['uid'],'title':event['title'],'location':event['location'],'start':event['start'].isoformat() if isinstance(event['start'],datetime) else event['start'].isoformat(),'end':event['end'].isoformat() if isinstance(event['end'],datetime) else event['end'].isoformat(),'all_day':event['all_day'],'calendar_id':event['calendar_id'],'calendar_name':event['calendar_name']} for event in _expand_events(all_events,window_start,window_end)],'start':window_start.isoformat(),'end':window_end.isoformat(),'source':'CalDAV/ICS'}
        if errors: result['message']=f'Nie udało się odświeżyć {len(errors)} źródeł kalendarza.'
        return result
    except (CalendarAuthError,CalendarConnectionError) as error: return {'status':'error','items':[],'message':str(error),'source':'iCloud CalDAV'}
    except (ValueError,TypeError) as error: return {'status':'error','items':[],'message':f'Nieprawidłowy zakres dat: {error}.'}

def calendar_status():
    configured=bool(os.getenv('CALDAV_URL') and os.getenv('CALDAV_USERNAME') and os.getenv('CALDAV_APP_PASSWORD'))
    ics_count=len(_ics_sources())
    return {'enabled':bool(os.getenv('CALDAV_URL') and os.getenv('CALDAV_USERNAME')) or ics_count>0,'authorized':configured or ics_count>0,'read_only':True,'ics_count':ics_count,'message':'Brak skonfigurowanego źródła kalendarza.' if not configured and not ics_count else f'Aktywne źródła: {ics_count} ICS'+(' oraz iCloud CalDAV.' if configured else '.'),'source':'CalDAV/ICS'}
