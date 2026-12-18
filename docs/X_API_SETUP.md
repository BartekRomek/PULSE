# X API — konfiguracja PULSE

Integracja jest domyślnie wyłączona i nie wykonuje wywołań do X.

1. Utwórz aplikację w oficjalnym [X Developer Console](https://console.x.com/).
2. Skopiuj Bearer Token wyłącznie do lokalnego `.env` jako `X_BEARER_TOKEN`.
3. Ustaw `X_API_ENABLED=true`.
4. Przed pierwszym odświeżeniem świadomie ustaw `X_API_ALLOW_BILLABLE=true` — X rozlicza odczyt danych według bieżącego cennika.
5. Dla `Following` skonfiguruj OAuth 2.0 user context i zapisz token jako `X_USER_ACCESS_TOKEN`.

Przykładowe ustawienia lokalne:

```env
X_API_ENABLED=true
X_API_ALLOW_BILLABLE=true
X_MAX_RESULTS=20
X_BEARER_TOKEN=...
X_USER_ACCESS_TOKEN=...
```

Tokenów nie wolno umieszczać w frontendzie ani commitować do repozytorium. PULSE nie wykonuje interakcji społecznościowych i nie używa scrapingu. Trendy pozostają niedostępne, dopóki X nie udostępni ich aktywnemu planowi/aplikacji przez oficjalny endpoint.
