# Sports Center — źródła danych

- Football: [football-data.org](https://www.football-data.org/) v4. Darmowy plan obejmuje 12 rozgrywek, terminarze i tabele; wyniki są opóźnione, a limit to 10 zapytań/min. Live scores są w osobnym płatnym wariancie. Wymaga bezpłatnego tokena.
- Team metadata and crests: [TheSportsDB](https://www.thesportsdb.com/docs_api_guide) v1 with the shared public key `123`. It provides free team search and artwork with a documented free rate limit of 30 requests/min. The API terms distinguish API data from third-party imagery, so PULSE stores the source URL and uses a fallback instead of claiming ownership of club marks.
- Match Center: PULSE uses TheSportsDB `eventsnext.php`, `eventslast.php` and `lookupevent.php` only for selected favorite teams, with a 120-second match cache and no synthetic events. The free schedule endpoints are limited and may not provide complete live coverage; Live Center therefore shows only provider-reported live statuses.
- Competition Center: the competition list, seasons, standings and matchday fixtures are loaded dynamically from football-data.org v4 (`/competitions`, `/competitions/{id}`, `/standings` and `/matches`). The local SQLite cache uses 24 hours for the competition catalog, 30 minutes for standings and 5 minutes for fixtures. Filters are passed to the provider where supported; PULSE does not maintain a hardcoded competition catalog or invent missing seasons/matchdays.
- Competition coverage: only competitions returned for the configured free football-data.org token are shown. The free plan documents 12 competitions, delayed scores/schedules, fixtures and league tables, with a 10 calls/minute limit; live scores and deeper live data require a paid plan. Polish competitions are not assumed to be available and appear only if the provider returns them.
- Live/statistics limitation: football-data.org lists live scores and deeper match data outside the €0 plan; TheSportsDB documents stricter free limits for schedule/event-detail resources. PULSE does not activate either paid tier, so events, timeline and match statistics remain empty when the free source does not return them.
- MMA/UFC: brak oficjalnego publicznego UFC API. Sports Center nie używa scrapingu ani nieudokumentowanych endpointów; adapter pozostaje w stanie oczekiwania na legalnego dostawcę.
- NFL: [NFLverse](https://github.com/nflverse/nflverse-data) jest legalnym źródłem danych historycznych/analitycznych, ale nie jest używane jako live-score API. Licencję trzeba sprawdzać per dataset; bieżące wyniki i terminarze pozostają wyłączone bez stabilnego dostawcy live.

Konfiguracja football:

```env
SPORTS_FOOTBALL_ENABLED=true
FOOTBALL_DATA_TOKEN=...
```

Token pozostaje wyłącznie po stronie backendu. Odświeżanie jest buforowane zgodnie z typem zasobu: katalog 24 h, tabele 30 min, terminarze 5 min, a istniejący Match Center 120 s.
