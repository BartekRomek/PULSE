"""Status and configuration for private integrations."""
import os

def analytics_properties():
    raw=os.getenv('GA_PROPERTIES','').strip(); properties=[]
    for entry in raw.split(';'):
        entry=entry.strip()
        if not entry: continue
        if '|' in entry: name,property_id=entry.rsplit('|',1)
        elif ':' in entry: name,property_id=entry.rsplit(':',1)
        else: name,property_id=f'Właściwość GA4 {entry}',entry
        property_id=property_id.strip()
        if property_id.isdigit(): properties.append({'id':property_id,'name':name.strip() or f'Właściwość GA4 {property_id}'})
    if not properties and os.getenv('GA_PROPERTY_ID','').strip().isdigit():
        property_id=os.getenv('GA_PROPERTY_ID').strip(); properties.append({'id':property_id,'name':f'Właściwość GA4 {property_id}'})
    return properties

def status():
    properties=analytics_properties()
    return {'gmail':{'enabled':bool(os.getenv('GOOGLE_CLIENT_ID') and os.getenv('GOOGLE_CLIENT_SECRET')),'authorized':bool(os.getenv('GMAIL_REFRESH_TOKEN')),'scope':'https://www.googleapis.com/auth/gmail.readonly','message':'Read-only Gmail OAuth 2.0 oczekuje na lokalne credentials/token.'},'calendar':{'enabled':bool(os.getenv('CALDAV_URL') and os.getenv('CALDAV_USERNAME')),'authorized':bool(os.getenv('CALDAV_APP_PASSWORD')),'message':'CalDAV read-only oczekuje na app-specific password; zwykłe hasło Apple ID nie jest używane.'},'analytics':{'enabled':bool(os.getenv('GOOGLE_CLIENT_ID') and os.getenv('GOOGLE_CLIENT_SECRET')),'authorized':bool(os.getenv('GA_REFRESH_TOKEN')),'scope':'https://www.googleapis.com/auth/analytics.readonly','properties':properties,'property_count':len(properties),'message':'GA4 OAuth 2.0 read-only oczekuje na lokalne credentials/token.'}}
