import unittest

from contract58321_openmatchday import (
    OpenMatchdayError, build_five_match_features, parse_results_csv,
)


HEADER = "date,home,away,ft_home,ft_away,home_shots,away_shots,home_xg,away_xg,source\n"


def row(day, home, away, hg, ag, hs="", aas="", hxg="", axg="", source="espn"):
    return f"{day},{home},{away},{hg},{ag},{hs},{aas},{hxg},{axg},{source}\n"


class OpenMatchdayAdapterTests(unittest.TestCase):
    def setUp(self):
        csv_text = HEADER
        # Five home fixtures for Home FC, plus one future match that must be excluded.
        for i in range(1, 6):
            csv_text += row(f"2026-11-{i:02d}", "Home FC", f"Opponent {i}", i % 3, 1,
                            12 + i, 4 + i, "", 0.4)
        csv_text += row("2026-11-06", "Opponent A", "Away FC", 0, 1, 8, 10, 0.3, 1.1)
        csv_text += row("2026-11-07", "Opponent B", "Away FC", 2, 2, 9, 11, 0.7, "")
        csv_text += row("2026-11-08", "Opponent C", "Away FC", 1, 0, 13, 6, 1.4, 0.2)
        csv_text += row("2026-11-09", "Opponent D", "Away FC", 0, 2, 6, 15, 0.2, 1.6)
        csv_text += row("2026-11-10", "Opponent E", "Away FC", 1, 3, 7, 17, "", 2.0)
        csv_text += row("2026-12-22", "Home FC", "Away FC", 9, 0, 99, 1, 9.9, 0.1)
        self.rows = parse_results_csv(csv_text)
        self.snapshot = {
            "provider": "Open-Matchday",
            "source_url": "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data/TEST/results_2627.csv",
            "retrieved_at_utc": "2026-12-21T00:00:00+00:00",
            "matches": self.rows,
        }

    def test_builds_five_separate_venue_samples_and_excludes_future(self):
        result = build_five_match_features(
            self.snapshot, "Home FC", "Away FC", "2026-12-22T18:00:00Z"
        )
        self.assertEqual(result["status"], "EXECUTED_PARTIAL_FEATURE_BUILD")
        self.assertTrue(result["sample_gate"]["passed"])
        self.assertEqual(result["run2l_samples"]["home_team_home"]["sample_size"], 5)
        self.assertEqual(result["run2l_samples"]["away_team_away"]["sample_size"], 5)
        self.assertNotIn("2026-12-22", [
            x["date"] for x in result["run2l_samples"]["home_team_home"]["match_evidence"]
        ])
        self.assertFalse(result["four_engine_ready"])
        self.assertEqual(result["source"]["t10_status"], "NOT_VERIFIED")

    def test_blank_statistics_remain_unknown_not_zero(self):
        result = build_five_match_features(
            self.snapshot, "Home FC", "Away FC", "2026-12-22T18:00:00Z"
        )
        xg = result["run2l_samples"]["home_team_home"]["metrics"]["xg"]
        self.assertIsNone(xg["mean"])
        self.assertEqual(xg["observed"], 0)
        self.assertEqual(xg["status"], "UNKNOWN")

    def test_insufficient_samples_report_partial_not_fabricate(self):
        small = {"matches": self.rows[:3], "provider": "Open-Matchday"}
        result = build_five_match_features(
            small, "Home FC", "Away FC", "2026-12-22T18:00:00Z"
        )
        self.assertEqual(result["status"], "PARTIAL_INSUFFICIENT_VENUE_SAMPLE")
        self.assertFalse(result["sample_gate"]["passed"])

    def test_invalid_csv_header_rejected(self):
        with self.assertRaises(OpenMatchdayError):
            parse_results_csv("date,home,away\n2026-11-01,A,B\n")


if __name__ == "__main__":
    unittest.main()
