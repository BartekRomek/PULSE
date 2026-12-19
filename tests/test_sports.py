import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from backend.sports import SportsStore


class SportsStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SportsStore(Path(self.tmp.name) / "sports.sqlite")

    def tearDown(self):
        self.tmp.cleanup()

    def test_favorites_are_persistent_and_deduplicated(self):
        payload = {"sport": "football", "provider": "TheSportsDB", "provider_id": "133604", "name": "Arsenal", "country": "England", "league": "Premier League", "crest_url": "https://example.test/crest.png"}
        first = self.store.add_favorite(payload)
        self.store.add_favorite(payload)
        self.assertEqual(first["status"], "ok")
        self.assertEqual(len(self.store.favorites("football")), 1)
        reopened = SportsStore(self.store.path)
        self.assertEqual(reopened.favorites("football")[0]["provider_id"], "133604")
        self.assertTrue(reopened.remove_favorite(first["item"]["id"])["removed"])

    def test_search_normalizes_soccer_and_keeps_crest(self):
        self.store._get_sportsdb = lambda path, params: {"teams": [{"idTeam": "1", "strSport": "Soccer", "strTeam": "Wisła Kraków", "strCountry": "Poland", "strLeague": "Ekstraklasa", "idLeague": "999", "strTeamBadge": "https://example.test/wisla.png"}]}
        result = self.store.search_teams("Wisła", "football")
        self.assertEqual(result["items"][0]["sport"], "football")
        self.assertEqual(result["items"][0]["crest_url"], "https://example.test/wisla.png")

    def test_profile_normalizes_matches_form_and_table(self):
        responses = {
            ("lookupteam.php", "1"): {"teams": [{"idTeam": "1", "strSport": "Soccer", "strTeam": "Arsenal", "strCountry": "England", "strLeague": "Premier League", "idLeague": "4328", "strTeamBadge": "crest"}]},
            ("eventsnext.php", "1"): {"events": [{"idEvent": "next", "idHomeTeam": "1", "idAwayTeam": "2", "strHomeTeam": "Arsenal", "strAwayTeam": "Rivals", "dateEvent": "2026-01-02", "strTime": "15:00", "strStatus": "Not Started"}]},
            ("eventslast.php", "1"): {"results": [{"idEvent": "last", "idHomeTeam": "1", "idAwayTeam": "2", "strHomeTeam": "Arsenal", "strAwayTeam": "Rivals", "dateEvent": "2025-12-20", "intHomeScore": "2", "intAwayScore": "1", "strStatus": "Match Finished"}]},
            ("lookuptable.php", "4328"): {"table": [{"intRank": "1", "idTeam": "1", "strTeam": "Arsenal", "strBadge": "crest", "intPlayed": "10", "intWin": "8", "intDraw": "1", "intLoss": "1", "intPoints": "25"}]},
        }
        self.store._get_sportsdb = lambda path, params: responses[(path, str(params.get("id") or params.get("l")))]
        profile = self.store.team_profile("1")
        self.assertEqual(profile["status"], "ok")
        self.assertEqual(profile["form"], ["W"])
        self.assertEqual(profile["table"][0]["points"], "25")
        self.assertEqual(profile["upcoming_matches"][0]["status"], "scheduled")

    def test_matchday_filters_live_and_marks_favorite(self):
        self.store.add_favorite({"sport": "football", "provider": "TheSportsDB", "provider_id": "1", "name": "Arsenal"})
        def cached(resource, path, params, ttl=900):
            if path == "eventsnext.php":
                return {"events": [{"idEvent": "live-1", "idHomeTeam": "1", "idAwayTeam": "2", "strHomeTeam": "Arsenal", "strAwayTeam": "Rivals", "dateEvent": "2099-01-01", "strStatus": "2H", "intHomeScore": "2", "intAwayScore": "1"}]}
            return {"results": []}
        self.store._cached_sportsdb = cached
        result = self.store.matchday("live")
        self.assertEqual(result["live_count"], 1)
        self.assertTrue(result["items"][0]["favorite"])
        self.assertEqual(result["items"][0]["status"], "live")

    def test_match_detail_does_not_invent_events_or_statistics(self):
        self.store._cached_sportsdb = lambda resource, path, params, ttl=900: {"events": [{"idEvent": "42", "idHomeTeam": "1", "idAwayTeam": "2", "strHomeTeam": "A", "strAwayTeam": "B", "strStatus": "Match Finished", "intHomeScore": "1", "intAwayScore": "0"}]}
        detail = self.store.match_detail("42")
        self.assertEqual(detail["status"], "ok")
        self.assertEqual(detail["item"]["events"], [])
        self.assertEqual(detail["item"]["statistics"], [])

    def test_competitions_are_provider_driven_and_cached(self):
        payload = {"competitions": [{"id": 2021, "code": "PL", "name": "Premier League", "area": {"name": "England"}, "currentSeason": {"id": 999, "startDate": "2025-08-01", "endDate": "2026-05-24"}, "seasons": []}]}
        calls = []
        with patch.dict("os.environ", {"SPORTS_FOOTBALL_ENABLED": "true", "FOOTBALL_DATA_TOKEN": "test"}):
            self.store._get_football = lambda path, params=None: calls.append(path) or payload
            first = self.store.competitions()
            second = self.store.competitions()
        self.assertEqual(first["items"][0]["code"], "PL")
        self.assertEqual(second["items"][0]["name"], "Premier League")
        self.assertEqual(calls, ["/competitions"])

    def test_competition_table_and_matches_normalize_real_provider_shapes(self):
        self.store.add_favorite({"sport": "football", "provider": "football-data.org", "provider_id": "57", "name": "Arsenal"})
        responses = {
            "/competitions/2021/standings": {"standings": [{"table": [{"position": 1, "team": {"id": 57, "name": "Arsenal", "crest": "crest"}, "playedGames": 10, "won": 8, "draw": 1, "lost": 1, "goalsFor": 20, "goalsAgainst": 8, "goalDifference": 12, "points": 25}]}]},
            "/competitions/2021/matches": {"matches": [{"id": 42, "utcDate": "2026-01-02T15:00:00Z", "status": "SCHEDULED", "matchday": 20, "competition": {"name": "Premier League"}, "homeTeam": {"id": 57, "name": "Arsenal", "crest": "home"}, "awayTeam": {"id": 99, "name": "Rivals", "crest": "away"}, "score": {"fullTime": {"home": None, "away": None}}}]},
        }
        with patch.dict("os.environ", {"SPORTS_FOOTBALL_ENABLED": "true", "FOOTBALL_DATA_TOKEN": "test"}):
            self.store._cached_football = lambda resource, path, params=None, ttl=900: responses[path]
            table = self.store.competition_table("2021")
            matches = self.store.competition_matches("2021")
        self.assertEqual(table["items"][0]["points"], 25)
        self.assertTrue(table["items"][0]["favorite"])
        self.assertEqual(matches["items"][0]["status"], "scheduled")
        self.assertTrue(matches["items"][0]["favorite"])


if __name__ == "__main__":
    unittest.main()
