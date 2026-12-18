# Integracje prywatne

- Gmail: oficjalny Gmail API, OAuth 2.0 i zakres read-only `gmail.readonly`. Użyj `/api/integrations/google/auth-url?scope=...`; Google wraca na `/api/integrations/google/callback`, gdzie backend weryfikuje jednorazowy `state`, wymienia code i zapisuje `GMAIL_REFRESH_TOKEN` do lokalnego `.env` atomowo z uprawnieniami `0600`. Endpoint `/api/integrations/gmail/messages` korzysta wyłącznie z backendowego tokena.
- Google Analytics 4: analogiczny, niezależny przepływ z zakresem `analytics.readonly`; callback zapisuje wspólny `GA_REFRESH_TOKEN`. Wiele właściwości definiuje `GA_PROPERTIES` w formacie `Nazwa|ID;Nazwa|ID`; `GA_PROPERTY_ID` pozostaje obsługiwanym fallbackiem jednej właściwości. Endpoint `/api/integrations/analytics/properties` zwraca konfigurację, a `/api/integrations/analytics/report?property_id=...` pobiera raport dla wybranej właściwości. Konto Google musi mieć dostęp do każdej właściwości.
- Apple Calendar: przygotowane pod CalDAV/iCloud. Używaj app-specific password w `CALDAV_APP_PASSWORD`; nie używaj zwykłego hasła Apple ID.
- Apple Calendar: read-only iCloud CalDAV z hasłem aplikacyjnym Apple. `/api/integrations/calendar/status` zwraca stan bez sekretów, `/api/integrations/calendar/calendars` wykrywa kalendarze, a `/api/integrations/calendar/events?start=YYYY-MM-DD&end=YYYY-MM-DD` pobiera wydarzenia z zakresu dat. Discovery używa `PROPFIND`, wydarzenia `REPORT`; obsługiwane są wydarzenia całodniowe, TZID, RRULE, EXDATE i RECURRENCE-ID. Nie ma operacji tworzenia, edycji ani usuwania.
- TMDB: przygotowane pod TMDB API Bearer token w `TMDB_READ_ACCESS_TOKEN`. Dla niekomercyjnego użycia wymagane jest przypisanie źródła TMDB.

Żaden z tych przepływów nie loguje użytkownika automatycznie ani nie zapisuje sekretów w frontendzie.

Callback OAuth przechowuje oczekujące `state` tylko w pamięci procesu, maksymalnie przez 10 minut i tylko dla jednego zakresu. Po użyciu state jest usuwany, więc ponowne użycie callbacku jest odrzucane. Odpowiedź callbacku jest lokalną stroną HTML z wynikiem i nie pokazuje authorization code ani tokenów.

Wymagane zakresy Google są read-only. Google Cloud OAuth consent screen musi mieć włączone Gmail API oraz Google Analytics Data API; przy aplikacji testowej Google może ograniczać liczbę użytkowników testowych. Nie umieszczaj refresh tokenów w `.env` commitowanym do repozytorium.
