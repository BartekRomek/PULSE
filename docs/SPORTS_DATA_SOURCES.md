# Sports Center — źródła danych

- Football: [football-data.org](https://www.football-data.org/) v4. Darmowy plan obejmuje 12 rozgrywek, terminarze i tabele; wyniki są opóźnione, a limit to 10 zapytań/min. Live scores są w osobnym płatnym wariancie. Wymaga bezpłatnego tokena.
- MMA/UFC: brak oficjalnego publicznego UFC API. Sports Center nie używa scrapingu ani nieudokumentowanych endpointów; adapter pozostaje w stanie oczekiwania na legalnego dostawcę.
- NFL: brak wybranego stabilnego, publicznie udokumentowanego źródła w obecnej konfiguracji. Nie używamy nieoficjalnych endpointów ESPN ani scrapingu.

Konfiguracja football:

```env
SPORTS_FOOTBALL_ENABLED=true
FOOTBALL_DATA_TOKEN=...
```

Token pozostaje wyłącznie po stronie backendu. Odświeżanie jest buforowane przez 15 minut.
