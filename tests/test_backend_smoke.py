import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.entertainment import EntertainmentStore
from backend.finance import FinanceStore
from backend.main import app
import backend.private_integrations as private_integrations


class BackendSmokeTests(unittest.TestCase):
    def test_api_is_fail_closed_without_private_credentials(self):
        private_names = ['TMDB_READ_ACCESS_TOKEN', 'GMAIL_REFRESH_TOKEN', 'GA_REFRESH_TOKEN', 'CALDAV_APP_PASSWORD']
        with patch.dict(os.environ, {name: '' for name in private_names}):
            client = TestClient(app)
            self.assertEqual(client.get('/api/entertainment/trending').json()['status'], 'authorization_required')
            self.assertEqual(client.get('/api/integrations/gmail/messages').json()['status'], 'authorization_required')
            self.assertEqual(client.get('/api/integrations/analytics/report').json()['status'], 'authorization_required')
            self.assertEqual(client.get('/api/integrations/calendar/events').json()['status'], 'authorization_required')

    def test_entertainment_normalizes_image_url(self):
        with tempfile.TemporaryDirectory() as directory:
            store = EntertainmentStore(f'{directory}/test.db')
            item = store.normalize({'id': 7, 'title': 'Test', 'poster_path': '/poster.jpg'})
        self.assertEqual(item['image_url'], 'https://image.tmdb.org/t/p/w500/poster.jpg')

    def test_finance_labels_market_data_as_non_live(self):
        with tempfile.TemporaryDirectory() as directory:
            store = FinanceStore(f'{directory}/test.db')
            with patch.dict(os.environ, {'ALPHAVANTAGE_API_KEY': 'test'}, clear=False):
                store.fetch = lambda url, headers=None: {'Global Quote': {'05. price': '100', '07. latest trading day': '2026-12-17', '10. change percent': '1.00%'}}
                item = store.refresh_market('2026-12-17T00:00:00+00:00')[0]
        self.assertIn('nie oznacza danych live', item['freshness'])

    def test_google_callback_validates_state_and_writes_gmail_token_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / '.env'
            env_path.write_text('KEEP_ME=value\nGMAIL_REFRESH_TOKEN=old\n', encoding='utf-8')
            with patch.object(private_integrations, 'ENV_PATH', env_path), patch.dict(os.environ, {'GOOGLE_CLIENT_ID':'client','GOOGLE_REDIRECT_URI':'http://localhost:8000/api/integrations/google/callback'}):
                url, _ = private_integrations.begin_google_auth('gmail.readonly')
                state = parse_qs(urlparse(url).query)['state'][0]
                with patch.object(private_integrations, 'exchange_google_code', return_value='refresh-gmail'):
                    response = TestClient(app).get(f'/api/integrations/google/callback?code=one-time-code&state={state}')
                self.assertEqual(response.status_code, 200)
                self.assertIn('Autoryzacja Gmail zakończona', response.text)
                self.assertNotIn('refresh-gmail', response.text)
            self.assertIn('KEEP_ME=value', env_path.read_text(encoding='utf-8'))
            self.assertIn('GMAIL_REFRESH_TOKEN=refresh-gmail', env_path.read_text(encoding='utf-8'))
            self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)

    def test_google_callback_supports_independent_analytics_token(self):
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / '.env'
            with patch.object(private_integrations, 'ENV_PATH', env_path), patch.object(private_integrations, 'exchange_google_code', return_value='refresh-analytics'):
                url, _ = private_integrations.begin_google_auth('analytics.readonly')
                state = parse_qs(urlparse(url).query)['state'][0]
                response = TestClient(app).get(f'/api/integrations/google/callback?code=code&state={state}')
            self.assertEqual(response.status_code, 200)
            self.assertIn('Google Analytics zakończona', response.text)
            self.assertIn('GA_REFRESH_TOKEN=refresh-analytics', env_path.read_text(encoding='utf-8'))

    def test_google_callback_rejects_invalid_or_replayed_state_and_google_errors(self):
        client = TestClient(app)
        invalid = client.get('/api/integrations/google/callback?code=code&state=invalid')
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('nieudana', invalid.text)
        with patch.object(private_integrations, 'exchange_google_code', side_effect=private_integrations.GoogleOAuthError('Google odrzuciło autoryzację.')):
            url, _ = private_integrations.begin_google_auth('gmail.readonly')
            state = parse_qs(urlparse(url).query)['state'][0]
            failed = client.get(f'/api/integrations/google/callback?code=code&state={state}')
        self.assertIn('nieudana', failed.text)
        replay = client.get(f'/api/integrations/google/callback?code=code&state={state}')
        self.assertIn('nieudana', replay.text)

    def test_ga4_supports_multiple_properties_and_selected_report(self):
        properties='Fundacja Rehabilitacji Skawina|431135319;Mrozoversum|552177328;OSP Krzęcin|470590024'
        with patch.dict(os.environ, {'GA_PROPERTIES': properties, 'GA_REFRESH_TOKEN': 'refresh'}, clear=False):
            self.assertEqual([item['id'] for item in private_integrations.analytics_properties()], ['431135319','552177328','470590024'])
            with patch.object(private_integrations, 'google_access_token', return_value='access'), patch.object(private_integrations, '_json', return_value={'reports': [{'rows': []}, {'rows': []}, {'rows': []}, {'rows': []}, {'rows': []}, {'rows': []}]}) as request:
                result=private_integrations.analytics_report('552177328')
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(result['property']['name'], 'Mrozoversum')
            self.assertIn('/properties/552177328:batchRunReports', request.call_args.args[0])
            self.assertIn('timeseries', result['data'])

    def test_ga4_rejects_unconfigured_property_without_request(self):
        with patch.dict(os.environ, {'GA_PROPERTIES':'Only|111','GA_REFRESH_TOKEN':'refresh'}, clear=False):
            with patch.object(private_integrations, '_json') as request:
                result=private_integrations.analytics_report('999')
            self.assertEqual(result['status'], 'error')
            request.assert_not_called()

    def test_caldav_parser_handles_all_day_timezone_recurrence_and_exception(self):
        ics='''BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:weekly-1\nSUMMARY:Dyżur\nDTSTART;TZID=Europe/Warsaw:20261217T090000\nDTEND;TZID=Europe/Warsaw:20261217T100000\nRRULE:FREQ=WEEKLY;COUNT=3\nLOCATION:Biuro\nEND:VEVENT\nBEGIN:VEVENT\nUID:day-1\nSUMMARY:Święto\nDTSTART;VALUE=DATE:20261218\nDTEND;VALUE=DATE:20261219\nEND:VEVENT\nBEGIN:VEVENT\nUID:weekly-1\nRECURRENCE-ID;TZID=Europe/Warsaw:20261224T090000\nSUMMARY:Dyżur zmieniony\nDTSTART;TZID=Europe/Warsaw:20261224T110000\nDTEND;TZID=Europe/Warsaw:20261224T120000\nEND:VEVENT\nEND:VCALENDAR'''
        calendar={'id':'https://caldav.test/calendar/','name':'Test'}
        parsed=private_integrations._ical_events(ics,calendar)
        events=private_integrations._expand_events(parsed, datetime(2026,12,17,tzinfo=timezone.utc), datetime(2026,12,27,tzinfo=timezone.utc))
        self.assertEqual(len(events), 3)
        self.assertTrue(any(event['all_day'] for event in events))
        self.assertTrue(any(event['title']=='Dyżur zmieniony' for event in events))

    def test_calendar_events_does_not_expose_credentials_when_not_configured(self):
        with patch.dict(os.environ, {'CALDAV_URL':'', 'CALDAV_USERNAME':'', 'CALDAV_APP_PASSWORD':''}):
            result=private_integrations.calendar_events()
        self.assertEqual(result['status'], 'authorization_required')
        self.assertNotIn('CALDAV_APP_PASSWORD', result.get('message',''))

    def test_calendar_events_accepts_configured_ics_sources_read_only(self):
        source={'id':'ics:0','name':'Test ICS','url':'https://calendar.test/feed.ics','source':'ICS'}
        event={'uid':'ics-1','title':'Mecz','location':None,'start':datetime(2026,12,17,18,0,tzinfo=timezone.utc),'end':datetime(2026,12,17,20,0,tzinfo=timezone.utc),'all_day':False,'calendar_id':source['id'],'calendar_name':source['name'],'rrule':None,'exdates':[],'recurrence_id':None}
        with patch.dict(os.environ, {'CALDAV_URL':'', 'CALDAV_USERNAME':'', 'CALDAV_APP_PASSWORD':'', 'PULSE_ICS_CALENDARS':'Test ICS|https://calendar.test/feed.ics'}), patch.object(private_integrations, '_fetch_ics_events', return_value=[event]):
            result=private_integrations.calendar_events('2026-12-17T00:00:00+00:00','2026-12-18T00:00:00+00:00')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['items'][0]['calendar_name'], 'Test ICS')
        self.assertNotIn('url', result['items'][0])


if __name__ == '__main__':
    unittest.main()
