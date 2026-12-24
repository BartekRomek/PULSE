# PULSE

<p align="center">
  <strong>Personal digital command center with a local-first AI assistant.</strong><br />
  Jedno spokojne środowisko dla informacji, produktywności, danych i J.A.R.V.I.S.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-active%20development-8B5CF6" alt="Status: active development" />
  <img src="https://img.shields.io/badge/frontend-React%20%2B%20Vite-2563EB" alt="Frontend: React and Vite" />
  <img src="https://img.shields.io/badge/backend-FastAPI-059669" alt="Backend: FastAPI" />
  <img src="https://img.shields.io/badge/AI-local--first-10B981" alt="AI: local first" />
  <img src="https://img.shields.io/badge/language-Polish%20%7C%20English-64748B" alt="Languages: Polish and English" />
</p>

> PULSE jest w aktywnym rozwoju. Ten dokument opisuje stan wynikający z aktualnego kodu, a nie docelowe obietnice produktu.

## Spis treści

- [Czym jest PULSE](#czym-jest-pulse)
- [Moduły](#moduły)
- [J.A.R.V.I.S.](#jarvis)
- [Stan funkcji](#stan-funkcji)
- [Architektura](#architektura)
- [Technologie](#technologie)
- [Local First, prywatność i bezpieczeństwo](#local-first-prywatność-i-bezpieczeństwo)
- [Budżet](#budżet)
- [Uruchomienie](#uruchomienie)
- [Testy](#testy)
- [Roadmapa JARVIS 2.0](#roadmapa-jarvis-20)

## Czym jest PULSE

PULSE to modularny dashboard osobisty. Zamiast przełączać się między wieloma aplikacjami, użytkownik może przeglądać najważniejsze informacje, dane rynkowe, pogodę, kalendarz, pocztę i rozrywkę w jednym interfejsie.

Projekt jest rozwijany według trzech zasad:

1. **Centralizacja** — jeden spokojny widok dla wielu źródeł danych.
2. **Inteligencja** — J.A.R.V.I.S. pomaga interpretować informacje i korzystać z narzędzi PULSE.
3. **Modularność** — integracje pozostają odseparowane, z własnymi stanami błędów, cache i ograniczeniami.

## Moduły

### Dashboard

Główny widok PULSE z konfigurowalnymi kafelkami:

- przegląd dnia;
- wiadomości;
- rynki z tygodniowym wykresem, tooltipem i ręcznym przełączaniem instrumentów;
- pogoda;
- kalendarz;
- ostatnie wiadomości Gmail.

Odnośniki na kafelkach prowadzą do właściwych modułów. Dane nie są zastępowane fikcyjnymi wartościami — brak źródła jest pokazywany jako stan oczekiwania lub błąd.

### News

News Center agreguje kanały RSS/Atom z PAP MediaRoom, BBC News i WP Wiadomości. Artykuły są normalizowane, kategoryzowane i zapisywane w lokalnym cache SQLite. Dostępne są kategorie m.in. Polska, Świat, Polityka, Gospodarka, Biznes, Technologia, AI i Nauka.

### Sports

Sports Center ma wspólny dashboard trzech dyscyplin: piłki nożnej, MMA/UFC i NFL. Piłka nożna korzysta z adaptera football-data.org dla meczów i tabel po skonfigurowaniu bezpłatnego tokena, a TheSportsDB dostarcza legalne wyszukiwanie drużyn, metadane i herby w lokalnym CRUD ulubionych. Ulubione drużyny są zapisywane w SQLite i nie są już zahardkodowane.

Interfejs rozdziela sekcje Piłka nożna, MMA i NFL, pokazuje status źródła oraz nie udaje aktualnych wydarzeń tam, gdzie nie ma zweryfikowanego darmowego feedu. UFC nie ma obecnie wiarygodnego publicznego API bez scrapingu. NFLverse jest źródłem danych analitycznych/historycznych, ale nie jest używane jako live-score API.

### Finance

Finance Center łączy dane z kilku źródeł i jawnie pokazuje ich świeżość:

- NBP — waluty, złoto i historia;
- Alpha Vantage — akcje, indeksy oraz adapter XAG, zależnie od limitów dostawcy;
- CoinGecko Demo — snapshoty kryptowalut i dostępna historia.

Moduł obsługuje zakresy 1D, 1W, 1M, 3M, 1Y i MAX, o ile wybrane źródło udostępnia dany zakres. Dane bez gwarancji czasu rzeczywistego nie są oznaczane jako live.

### Weather

Weather Center korzysta z Open-Meteo. Pokazuje bieżące parametry, prognozę godzinową i dzienną, opady, wiatr, UV oraz sunrise/sunset. Lokalizacja może pochodzić z geolokalizacji przeglądarki albo ręcznego fallbacku. Odpowiedzi są cache’owane lokalnie.

### Entertainment

Entertainment Center korzysta z TMDB dla regionu PL. Obsługuje trending, premiery, wyszukiwanie, szczegóły produkcji, credits i videos oraz katalog filtrów: Wszystko, Netflix, Disney+, Marvel, Star Wars i Teraz w kinach.

Oryginalne lokalne znaki usług są używane wyłącznie przy filtrach Entertainment. Dla kina używana jest neutralna ikona klapsa filmowego.

### Analytics

Analytics Center korzysta z Google Analytics 4 przez read-only OAuth. Raport obejmuje m.in. użytkowników, sesje, odsłony, zaangażowanie, źródła ruchu, podstrony, urządzenia i kraje. Obsługiwany jest wybór właściwości oraz okresu 7, 30 lub 90 dni.

### Gmail

Gmail Center używa read-only Gmail OAuth. Pokazuje nagłówki, nadawcę, temat, datę, status nieprzeczytania i bezpieczny podgląd metadanych/snippetu. Moduł nie wysyła, nie usuwa, nie archiwizuje i nie pobiera pełnej treści wiadomości.

### Calendar

Calendar Center używa read-only iCloud CalDAV. Obsługuje discovery kalendarzy, widoki dziś/jutro/tydzień, wydarzenia całodniowe, strefy czasowe, RRULE, EXDATE i RECURRENCE-ID. Operacje zapisu nie są dostępne.

## J.A.R.V.I.S.

J.A.R.V.I.S. jest osobistym asystentem PULSE, a nie osobną aplikacją ani chatbotem oderwanym od środowiska. Domyślnym lokalnym profilem szybkościowym jest Qwen3 1.7B, a Qwen3 8B pozostaje modelem awaryjnym; tożsamością widoczną dla użytkownika pozostaje JARVIS.

### Obecna architektura

Backend znajduje się w `backend/jarvis/` i składa się z:

- `JarvisCore` — orkiestracja rozmowy, kontekstu i wywołań narzędzi;
- `ProviderInterface` i `ProviderRegistry` — warstwa dostawcy modelu;
- `OllamaProvider` — aktywny adapter lokalnego Ollama;
- `ConversationManager` — niezależne sesje rozmów przechowywane tymczasowo w pamięci procesu;
- `ToolRegistry` — rejestracja, walidacja i ograniczenie czasu narzędzi;
- `PermissionPolicy` — polityka read-only.

FastAPI udostępnia:

```text
POST /api/jarvis/chat
POST /api/jarvis/chat/stream
GET  /api/jarvis/status
POST /api/jarvis/reset
POST /api/jarvis/confirm
```

Kontrakt rozmowy ma jawny schemat Pydantic. Odpowiedź zawiera status, identyfikator sesji, końcową odpowiedź tekstową, model/provider oraz listę użytych narzędzi.

### Model i provider

- runtime: lokalne Ollama;
- model domyślny: `qwen3:1.7b` Q4_K_M;
- model awaryjny: `qwen3:8b` Q4_K_M;
- transport: lokalny endpoint Ollama `/api/chat`;
- generowanie odbywa się w backendzie, nigdy w frontendzie;
- dla Qwen 3 wysyłane jest `think: false`, a dodatkowo backend usuwa ewentualne znaczniki thinking z końcowej odpowiedzi;
- adaptery OpenAI, Anthropic i Gemini są przygotowane architektonicznie, ale nie są aktywowane i nie zawierają kluczy.

### Tożsamość i komunikacja

System prompt definiuje JARVIS jako spokojnego, profesjonalnego i rzeczowego asystenta, domyślnie odpowiadającego po polsku. Model nie przedstawia się jako Qwen i nie ujawnia technicznych metadanych bez pytania użytkownika.

Interfejs obsługuje:

- rozmowę tekstową z kontekstem;
- historię bieżącej sesji i jej reset;
- stany IDLE, LISTENING, THINKING, SPEAKING i ERROR;
- lokalne STT przez Web Speech API (`pl-PL`), z obsługą wariantu Safari `webkitSpeechRecognition`;
- TTS przez `SpeechSynthesis` w przeglądarce;
- wybór dostępnego polskiego głosu, tempo, głośność, odtwarzanie ponowne i zatrzymanie;
- automatyczny odczyt odpowiedzi, który można wyłączyć.

STT uruchamia się dopiero po kliknięciu mikrofonu i przekazuje transkrypcję do pola tekstowego, gdzie można ją poprawić przed wysłaniem. Nagrania nie są zapisywane przez PULSE.

### Dostępne narzędzia JARVIS

JARVIS może wywoływać wyłącznie narzędzia odczytowe, o ile model uzna je za potrzebne:

| Narzędzie | Źródło |
|---|---|
| `weather.read` | istniejący adapter Weather/Open-Meteo |
| `calendar.read` | istniejący read-only iCloud CalDAV |
| `news.read` | istniejący News Center i lokalny cache |
| `finance.read` | istniejący Finance Center |
| `analytics.read` | istniejący read-only GA4 |
| `pulse.read` | kontrolowany odczyt stanu modułów PULSE przez istniejące serwisy |
| `pulse.modify` | przygotowanie zmiany wymagające osobnego potwierdzenia użytkownika |

Nazwy, argumenty, uprawnienia i czas wykonania są sprawdzane przez backend. JARVIS nie otrzymuje sekretów, surowych danych OAuth ani bezpośredniego dostępu do SQLite. Operacje zapisu i wysyłania pozostają poza zakresem obecnej fazy.
`pulse.modify` nie wykonuje zmiany w tej samej wiadomości: backend tworzy jednorazowe potwierdzenie, a dopiero osobne potwierdzenie użytkownika może wykonać obecnie obsługiwaną zmianę ulubionej drużyny sportowej.

## Stan funkcji

| Obszar | Stan |
|---|---|
| Dashboard i nawigacja modułów | Zaimplementowane |
| News, Finance, Weather, Entertainment | Zaimplementowane z ograniczeniami dostawców |
| Sports | Football adapter gotowy; MMA/NFL oczekują legalnego dostawcy |
| Gmail, Calendar, Analytics | Zaimplementowane jako integracje read-only wymagające konfiguracji/autoryzacji |
| JARVIS tekstowy | Zaimplementowany i testowany |
| JARVIS tool calling | Zaimplementowane dla narzędzi read-only i testowane |
| JARVIS streaming Ollama → FastAPI → React | Zaimplementowane; zachowano kompatybilny endpoint JSON |
| JARVIS STT/TTS | Zaimplementowane przez API przeglądarki; test manualny zależny od urządzenia/przeglądarki |
| Piper TTS | Zainstalowany lokalnie i oceniony na trzech polskich głosach; głos domyślny nie został jeszcze wybrany |
| Voice Assistant z obsługą „Jarvis/Hej Jarvis” | Zaimplementowane jako opt-in browser fallback; lokalność zależy od silnika przeglądarki |
| Pamięć długoterminowa | Planowane; obecnie tylko kontekst sesji w pamięci procesu |
| Lokalny wake word, VAD i ciągła rozmowa bez browser fallbacku | Planowane |
| Neuronowy TTS i lokalne STT | Planowane |

### Miejsca na screenshoty

<!-- Dodaj po zatwierdzeniu aktualne zrzuty, bez danych prywatnych. -->

| Widok | Plik do dodania |
|---|---|
| Dashboard | `docs/screenshots/pulse-dashboard.png` |
| Finance | `docs/screenshots/pulse-finance.png` |
| Entertainment | `docs/screenshots/pulse-entertainment.png` |
| Analytics | `docs/screenshots/pulse-analytics.png` |
| Calendar | `docs/screenshots/pulse-calendar.png` |
| JARVIS | `docs/screenshots/jarvis-interface.png` |

## Architektura

```text
React + Vite
    │
    ├── Dashboard i moduły PULSE
    ├── JARVIS UI
    │     ├── SpeechRecognition / webkitSpeechRecognition
    │     └── SpeechSynthesis
    │
    ▼
FastAPI
    ├── istniejące endpointy modułów
    └── /api/jarvis/chat (+ /stream, /confirm)
          │
          ├── JarvisCore
          ├── ConversationManager
          ├── PermissionPolicy + ToolRegistry
          └── OllamaProvider
                │
                ▼
             Ollama / Qwen 3 8B
```

Integracje danych pozostają po stronie backendu. JARVIS używa istniejących adapterów i endpointów zamiast tworzyć ich kopie.

## Technologie

| Warstwa | Technologia |
|---|---|
| Frontend | React, TypeScript, Vite, lucide-react |
| Backend | Python, FastAPI, Uvicorn |
| Dane lokalne | SQLite cache |
| AI | Ollama, Qwen 3 1.7B + awaryjny Qwen 3 8B |
| STT | Browser Web Speech API, `webkitSpeechRecognition` fallback |
| TTS | Browser SpeechSynthesis API |
| News | RSS/Atom: PAP, BBC, WP |
| Pogoda | Open-Meteo |
| Rozrywka | TMDB |
| Rynki | NBP, Alpha Vantage, CoinGecko Demo |
| Prywatne integracje | Gmail/GA4 OAuth read-only, iCloud CalDAV read-only |

## Local First, prywatność i bezpieczeństwo

- generowanie JARVIS odbywa się lokalnie przez Ollama;
- tekst rozmów nie jest zapisywany jako pamięć długoterminowa;
- sesje rozmów są tymczasowe i przechowywane w pamięci procesu backendu;
- tokeny i sekrety pozostają poza README oraz kodem frontendowym;
- narzędzia JARVIS domyślnie są read-only, a każda obsługiwana modyfikacja ma osobną politykę uprawnień i bramkę potwierdzenia;
- backend waliduje nazwy i argumenty narzędzi oraz ogranicza ich czas wykonania;
- logika nie przekazuje modelowi sekretów, surowych danych OAuth ani bezpośredniego dostępu do bazy;
- integracje prywatne używają minimalnych zakresów read-only;
- mikrofon jest uruchamiany dopiero po działaniu użytkownika i nie zapisuje nagrań w PULSE;
- brak danych dostawcy nie jest zastępowany danymi demonstracyjnymi.

## Budżet

Aktualny cel projektu to **0 zł miesięcznie**:

- JARVIS używa lokalnego Ollama i lokalnego modelu;
- nie są aktywowane płatne providery AI;
- moduły zewnętrzne korzystają z darmowych lub bezpłatnych planów tylko wtedy, gdy są skonfigurowane;
- ograniczenia i limity bezpłatnych API mogą zmniejszać zakres lub częstotliwość danych.

W przyszłości architektura może obsłużyć opcjonalnych płatnych providerów, ale wymagałoby to osobnej, świadomej decyzji i konfiguracji użytkownika.

## Uruchomienie

Wymagania:

- macOS/Linux lub środowisko z Pythonem 3;
- Node.js i npm;
- lokalne Ollama oraz pobrane modele `qwen3:1.7b` i/lub `qwen3:8b`, jeśli ma być używany JARVIS;
- opcjonalne credentials poszczególnych integracji, przechowywane lokalnie poza repozytorium.

### Jeden start dla całego środowiska

```bash
./start.sh
```

Launcher uruchamia Ollama (jeśli nie działa), FastAPI na `http://127.0.0.1:8000` z `--reload` oraz Vite na `http://127.0.0.1:5173` z HMR. Pierwsze uruchomienie tworzy lokalne `.venv`, instaluje brakujące zależności i — tylko gdy plik nie istnieje — kopiuje `.env.example` do `.env`. Nie usuwa bazy SQLite, konfiguracji ani danych. Jeśli Ollama nie jest zainstalowana, pozostałe moduły nadal wystartują, ale JARVIS pokaże kontrolowany komunikat niedostępności modelu.

```bash
./stop.sh
```

Status i logi:

```bash
curl http://127.0.0.1:8000/api/health
tail -f .pulse-dev/logs/backend.log
tail -f .pulse-dev/logs/frontend.log
tail -f .pulse-dev/logs/ollama.log
```

PID-y i logi procesu są przechowywane w ignorowanym katalogu `.pulse-dev/`. Porty można zmienić bez modyfikowania kodu, np. `PULSE_BACKEND_PORT=8001 PULSE_FRONTEND_PORT=5174 ./start.sh`.

Po ponownym uruchomieniu komputera wystarczy ponownie wykonać `./start.sh`; konfiguracja `.env` i lokalna baza pozostają na miejscu.

### Uruchomienie ręczne

Frontend:

```bash
npm install
npm run dev
```

Backend:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --reload
```

Jeżeli Ollama nie działa lub model nie jest dostępny, JARVIS pokazuje kontrolowany błąd zamiast tworzyć fikcyjną odpowiedź. Po zmianie backendu należy go zrestartować.

## Testy

Testy backendu obejmują m.in. niezależność i reset sesji rozmów, odpowiedź bez lokalnego modelu, kontekst kolejnych wiadomości, walidację uprawnień i argumentów narzędzi, tool calls pogody, format odpowiedzi Qwen, ukrywanie thinking oraz jawny schemat OpenAPI/Pydantic endpointu rozmowy.

```bash
python3 -m unittest discover -s tests
npm run build
```

Rozpoznawanie mikrofonu i głos zależą od uprawnień systemowych, urządzenia audio, wersji przeglądarki i dostępnych głosów systemowych, dlatego wymagają dodatkowego testu manualnego w docelowym Safari lub Chrome.

## Roadmapa JARVIS 2.0

Poniższe elementy są planowane i **nie są obecnie przedstawiane jako gotowe funkcje**.

1. **Continuous Voice Conversation** — rozmowa bez ręcznego wysyłania każdej transkrypcji.
2. **Wake Word** — aktywacja przez „Jarvis” lub „Hej Jarvis”.
3. **Lokalne STT** — wymiana browserowego rozpoznawania na lokalny silnik działający bez zależności od usług przeglądarki.
4. **Neuronowy TTS** — naturalniejszy, lokalny głos polski o spokojnym profilu JARVIS.
5. **VAD** — wykrywanie aktywności mowy i ciszy.
6. **Barge-in** — przerwanie odczytu głosem i natychmiastowy powrót do nasłuchiwania.
7. **Streaming TTS i dalsza optymalizacja odpowiedzi** — streaming tekstu Ollama → FastAPI → React jest już dostępny; naturalne fragmentowanie do lokalnego TTS pozostaje kolejnym krokiem.
8. **Optymalizacja wydajności** — pomiar opóźnień, zużycia pamięci, kolejkowania i obciążenia MacBooka Apple Silicon.
9. **Działanie w tle na macOS** — lokalny proces lub aplikacja desktopowa bez otwartej karty przeglądarki.
10. **Pamięć długoterminowa** — jawna, kontrolowana i opcjonalna pamięć użytkownika z polityką retencji.

Roadmapa nie obejmuje automatycznego pobierania modeli, aktywacji płatnych usług ani działań zewnętrznych bez autoryzacji.

## Status projektu

PULSE pozostaje projektem w aktywnym rozwoju. Szczegółowy dziennik zmian znajduje się w [PROJECT_STATUS.md](PROJECT_STATUS.md). Konfiguracja integracji jest opisana w dokumentach [docs/INTEGRATIONS_SETUP.md](docs/INTEGRATIONS_SETUP.md) i [docs/SPORTS_DATA_SOURCES.md](docs/SPORTS_DATA_SOURCES.md).
