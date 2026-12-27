from __future__ import annotations

import unittest

from contract58321_competition_catalog import (
    COMPETITIONS, coverage_summary, export_catalog, find_competitions,
    get_competition,
)


class CompetitionCatalogTests(unittest.TestCase):
    def test_registry_ids_are_unique(self):
        ids = [row.competition_id for row in COMPETITIONS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_required_european_lower_divisions_are_registered(self):
        required = {
            "ENG_L2", "ENG_L1", "ITA_SERIE_B", "ITA_SERIE_C",
            "ITA_SERIE_C_GROUP_A", "ITA_SERIE_C_GROUP_B",
            "ESP_PRIMERA_RFEF_GROUP_1", "ESP_PRIMERA_RFEF_GROUP_2", "KSA_DIV1",
            "POR_LIGA2", "POR_LIGA3", "ESP_SEGUNDA",
            "ESP_PRIMERA_RFEF", "FRA_LIGUE2", "FRA_NATIONAL",
            "TUR_1_LIG",
        }
        self.assertTrue(required.issubset({x.competition_id for x in COMPETITIONS}))

    def test_required_global_competitions_are_registered(self):
        required = {
            "BRA_SERIE_A", "BRA_SERIE_B", "BRA_SERIE_C", "USA_MLS",
            "USA_USL", "ARG_PRIMERA", "ARG_PRIMERA_NACIONAL",
            "ARG_RESERVA", "UEFA_NATIONAL_TEAMS", "FIFA_NATIONAL_TEAMS",
            "UEFA_CHAMPIONS_LEAGUE", "UEFA_EUROPA_LEAGUE",
            "CONMEBOL_LIBERTADORES", "CONCACAF_CHAMPIONS_CUP",
            "CAN_PREMIER", "BRA_U20", "ENG_U20", "USA_USL_LEAGUE_ONE",
            "USA_USL_LEAGUE_TWO", "USA_USL_SYSTEM",
            "CMR_ELITE1", "NGA_PREMIER", "NGA_SECOND", "RSA_PREMIERSHIP",
            "CRC_PRIMERA", "MEX_LIGA_EXPANSION", "CAF_CHAMPIONS_LEAGUE",
            "AFRICAN_FOOTBALL_LEAGUE",
        }
        self.assertTrue(required.issubset({x.competition_id for x in COMPETITIONS}))

    def test_every_requested_domestic_cup_country_has_a_discovery_family(self):
        countries = {x.country for x in COMPETITIONS
                     if x.competition_type == "DOMESTIC_CUP_FAMILY"}
        expected = {
            "England", "Italy", "Portugal", "Spain", "France", "Türkiye",
            "Brazil", "United States", "Costa Rica", "Chile", "Mexico",
            "Paraguay", "Uruguay", "Argentina", "Saudi Arabia",
            "United Arab Emirates", "Qatar", "Iran", "Jamaica", "Egypt",
            "Morocco", "Bolivia", "Algeria", "Ecuador", "Colombia",
            "Cameroon", "Peru", "South Africa", "Nigeria", "Canada",
        }
        self.assertTrue(expected.issubset(countries))

    def test_domestic_cup_discovery_covers_all_uefa_associations(self):
        rows = [x for x in COMPETITIONS if x.competition_type == "DOMESTIC_CUP_FAMILY"]
        countries = {x.country for x in rows}
        self.assertGreaterEqual(len(countries), 55)
        self.assertTrue({
            "England", "Scotland", "Wales", "Northern Ireland",
            "Republic of Ireland", "Liechtenstein", "Bosnia and Herzegovina",
            "Türkiye", "Kazakhstan", "Azerbaijan",
        }.issubset(countries))

    def test_duplicate_user_labels_resolve_to_one_competition(self):
        self.assertEqual(len(find_competitions("لیگ دو پرتغال")), 1)
        self.assertEqual(len(find_competitions("لیگ دو ترکیه")), 1)
        self.assertEqual(len(find_competitions("لیگ امارات")), 1)

    def test_all_new_entries_fail_closed_until_evidence_is_verified(self):
        self.assertTrue(all(x.source_status == "UNKNOWN" for x in COMPETITIONS))
        self.assertTrue(all(x.historical_seasons_status == "UNKNOWN" for x in COMPETITIONS))
        self.assertTrue(all(x.run1_status == "NOT_VALIDATED" for x in COMPETITIONS))
        self.assertTrue(all(x.run2l_status == "NOT_VALIDATED" for x in COMPETITIONS))

    def test_export_discloses_unverified_coverage_and_never_authorizes_release(self):
        payload = export_catalog()
        self.assertEqual(payload["entry_count"], len(COMPETITIONS))
        self.assertEqual(payload["status"], "CATALOG_SCOPE_REGISTERED_DATA_COVERAGE_UNVERIFIED")
        summary = coverage_summary()
        self.assertFalse(summary["release_authorized"])
        self.assertEqual(summary["unknown_source"], len(COMPETITIONS))

    def test_unknown_competition_id_is_not_silently_defaulted(self):
        with self.assertRaises(KeyError):
            get_competition("NOT_A_REAL_COMPETITION")


if __name__ == "__main__":
    unittest.main()
