"""Additive competition registry for Contract 58321.

A registry entry is scope, not a claim of data availability. Every competition
starts UNKNOWN/UNVERIFIED until a provider adapter supplies season-level evidence.
No source, team ID, match ID, or historical result is inferred from a name.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable


@dataclass(frozen=True)
class Competition:
    competition_id: str
    canonical_name: str
    country: str | None
    region: str
    competition_type: str
    tier: int | None = None
    gender: str = "MEN"
    age_group: str = "SENIOR"
    aliases: tuple[str, ...] = ()
    source_status: str = "UNKNOWN"
    historical_seasons_status: str = "UNKNOWN"
    team_identity_status: str = "UNKNOWN"
    fixture_identity_status: str = "UNKNOWN"
    run1_status: str = "NOT_VALIDATED"
    run2l_status: str = "NOT_VALIDATED"
    notes: str = "Catalogued scope only; source and season evidence not yet verified."


def _league(cid: str, name: str, country: str, region: str, tier: int,
            *aliases: str, age_group: str = "SENIOR") -> Competition:
    return Competition(
        competition_id=cid, canonical_name=name, country=country,
        region=region, competition_type="DOMESTIC_LEAGUE", tier=tier,
        age_group=age_group, aliases=tuple(aliases),
    )


_ENTRIES = [
    _league("ENG_L2", "English League Two", "England", "EUROPE", 4, "League Two", "League Two England", "لیگ دو انگلیس"),
    _league("ENG_L1", "English League One", "England", "EUROPE", 3, "League One", "League One England", "لیگ سه انگلیس"),
    _league("ENG_U20", "England U20 League", "England", "EUROPE", 0, "لیگ زیر بیست سال انگلیس", age_group="U20"),
    _league("ITA_SERIE_B", "Italy Serie B", "Italy", "EUROPE", 2, "Serie B", "لیگ دو ایتالیا"),
    _league("ITA_SERIE_C", "Italy Serie C (Groups A and B)", "Italy", "EUROPE", 3, "Serie C", "سری C ایتالیا"),
    _league("ITA_SERIE_C_GROUP_A", "Italy Serie C Group A", "Italy", "EUROPE", 3, "Serie C - Group A"),
    _league("ITA_SERIE_C_GROUP_B", "Italy Serie C Group B", "Italy", "EUROPE", 3, "Serie C - Group B"),
    _league("POR_LIGA2", "Liga Portugal 2", "Portugal", "EUROPE", 2, "Liga 2", "لیگ دو پرتغال"),
    _league("POR_LIGA3", "Liga Portugal 3", "Portugal", "EUROPE", 3, "Liga 3", "لیگ سه پرتغال"),
    _league("ESP_SEGUNDA", "Segunda División", "Spain", "EUROPE", 2, "LaLiga 2", "LaLiga2", "لیگ دو اسپانیا"),
    _league("ESP_PRIMERA_RFEF", "Primera Federación (Groups 1 and 2)", "Spain", "EUROPE", 3, "Primera RFEF", "لیگ سه اسپانیا"),
    _league("ESP_PRIMERA_RFEF_GROUP_1", "Primera Federación Group 1", "Spain", "EUROPE", 3, "Primera RFEF - Group 1"),
    _league("ESP_PRIMERA_RFEF_GROUP_2", "Primera Federación Group 2", "Spain", "EUROPE", 3, "Primera RFEF - Group 2"),
    _league("FRA_LIGUE2", "Ligue 2", "France", "EUROPE", 2, "لیگ دو فرانسه"),
    _league("FRA_NATIONAL", "Championnat National", "France", "EUROPE", 3, "National 1", "National", "لیگ سه فرانسه"),
    _league("TUR_1_LIG", "TFF 1. Lig", "Türkiye", "EUROPE", 2, "Turkish First League", "لیگ دو ترکیه"),
    _league("BRA_SERIE_A", "Campeonato Brasileiro Série A", "Brazil", "SOUTH_AMERICA", 1, "Brasileirão Série A", "Serie A", "Serie A Betano", "سری A برزیل"),
    _league("BRA_SERIE_B", "Campeonato Brasileiro Série B", "Brazil", "SOUTH_AMERICA", 2, "Brasileirão Série B", "Serie B", "Serie B Superbet", "سری B برزیل"),
    _league("BRA_SERIE_C", "Campeonato Brasileiro Série C", "Brazil", "SOUTH_AMERICA", 3, "Brasileirão Série C", "سری C برزیل"),
    _league("BRA_U20", "Campeonato Brasileiro Sub-20", "Brazil", "SOUTH_AMERICA", 0, "Brasileiro U20", "لیگ زیر بیست سال برزیل", age_group="U20"),
    _league("USA_MLS", "Major League Soccer", "United States", "NORTH_AMERICA", 1, "MLS", "لیگ MLS آمریکا"),
    _league("USA_USL", "USL Championship", "United States", "NORTH_AMERICA", 2, "USL Championship", "لیگ USL آمریکا"),
    _league("USA_USL_LEAGUE_ONE", "USL League One", "United States", "NORTH_AMERICA", 3, "USL1"),
    _league("USA_USL_LEAGUE_TWO", "USL League Two", "United States", "NORTH_AMERICA", 4, "USL2", age_group="SENIOR/DEVELOPMENT"),
    Competition("USA_USL_SYSTEM", "United Soccer League competition system", "United States", "NORTH_AMERICA", "LEAGUE_FAMILY", notes="Umbrella scope for USL Championship, USL League One, USL League Two and future divisions; resolve each season and division independently."),
    _league("CRC_PRIMERA", "Costa Rica Primera División", "Costa Rica", "NORTH_AMERICA", 1, "Liga Promerica", "لیگ کاستاریکا"),
    _league("CHI_PRIMERA", "Chilean Primera División", "Chile", "SOUTH_AMERICA", 1, "Liga de Primera", "لیگ شیلی"),
    _league("MEX_LIGA_MX", "Liga MX", "Mexico", "NORTH_AMERICA", 1, "Primera División de México", "لیگ مکزیک"),
    _league("MEX_LIGA_EXPANSION", "Liga de Expansión MX", "Mexico", "NORTH_AMERICA", 2, "Ascenso MX", "Mexican second division"),

    _league("PAR_PRIMERA", "Paraguayan Primera División", "Paraguay", "SOUTH_AMERICA", 1, "División Profesional", "لیگ پاراگوئه"),
    _league("URU_PRIMERA", "Uruguayan Primera División", "Uruguay", "SOUTH_AMERICA", 1, "Primera División Uruguay", "لیگ اروگوئه"),
    _league("ARG_PRIMERA", "Argentine Primera División", "Argentina", "SOUTH_AMERICA", 1, "Liga Profesional", "Liga Profesional Argentina", "لیگ یک آرژانتین"),
    _league("ARG_PRIMERA_NACIONAL", "Primera Nacional", "Argentina", "SOUTH_AMERICA", 2, "Primera B Nacional", "لیگ دو آرژانتین"),
    _league("ARG_RESERVA", "Torneo Proyección (Reserve)", "Argentina", "SOUTH_AMERICA", 0, "Reserva", "لیگ رزرو آرژانتین", age_group="RESERVE"),
    _league("KSA_PRO", "Saudi Pro League", "Saudi Arabia", "ASIA", 1, "Roshn Saudi League", "Saudi Professional League", "لیگ عربستان"),
    _league("KSA_DIV1", "Saudi First Division League", "Saudi Arabia", "ASIA", 2, "Division 1", "Saudi Division 1"),
    _league("UAE_PRO", "UAE Pro League", "United Arab Emirates", "ASIA", 1, "ADNOC Pro League", "لیگ امارات"),
    _league("QAT_STARS", "Qatar Stars League", "Qatar", "ASIA", 1, "QSL", "لیگ قطر"),
    _league("IRN_PG", "Persian Gulf Pro League", "Iran", "ASIA", 1, "Iran Pro League", "لیگ یک ایران"),
    _league("JAM_PREMIER", "Jamaica Premier League", "Jamaica", "NORTH_AMERICA", 1, "JPL", "لیگ جامائیکا"),
    _league("EGY_PREMIER", "Egyptian Premier League", "Egypt", "AFRICA", 1, "Egyptian League", "Premier League", "لیگ مصر"),
    _league("MAR_BOTOLA", "Botola Pro", "Morocco", "AFRICA", 1, "Botola", "لیگ مراکش"),
    _league("BOL_DIV_PRO", "Bolivian División Profesional", "Bolivia", "SOUTH_AMERICA", 1, "Primera División Bolivia", "لیگ بولیوی"),
    _league("ALG_L1", "Algerian Ligue Professionnelle 1", "Algeria", "AFRICA", 1, "Ligue 1 Algeria", "Ligue 1", "لیگ الجزایر"),
    _league("ECU_LIGAPRO", "Ecuador LigaPro Serie A", "Ecuador", "SOUTH_AMERICA", 1, "LigaPro", "لیگ اکوادور"),
    _league("COL_PRIMERA_A", "Categoría Primera A", "Colombia", "SOUTH_AMERICA", 1, "Liga BetPlay", "لیگ کلمبیا"),
    _league("CMR_ELITE1", "Cameroon Elite One", "Cameroon", "AFRICA", 1, "MTN Elite One", "لیگ کامرون"),
    _league("PER_LIGA1", "Peruvian Liga 1", "Peru", "SOUTH_AMERICA", 1, "Liga 1 Perú", "لیگ پرو"),
    _league("RSA_PREMIERSHIP", "South African Premiership", "South Africa", "AFRICA", 1, "Betway Premiership", "لیگ آفریقای جنوبی"),
    _league("NGA_PREMIER", "Nigeria Premier Football League", "Nigeria", "AFRICA", 1, "NPFL", "لیگ نیجریه"),
    _league("NGA_SECOND", "Nigeria National League", "Nigeria", "AFRICA", 2, "Nigerian second division"),

    _league("CAN_PREMIER", "Canadian Premier League", "Canada", "NORTH_AMERICA", 1, "CPL", "لیگ کانادا"),
    Competition("UEFA_NATIONAL_TEAMS", "UEFA member national teams", None, "EUROPE", "NATIONAL_TEAMS", notes="All 55 UEFA associations; individual team and match coverage must be verified per competition and date."),
    Competition("FIFA_NATIONAL_TEAMS", "FIFA member national teams", None, "GLOBAL", "NATIONAL_TEAMS", notes="All FIFA member associations; do not assume every association has equivalent historical coverage."),
    Competition("UEFA_CHAMPIONS_LEAGUE", "UEFA Champions League", None, "EUROPE", "CONTINENTAL_CLUB", aliases=("Champions League",)),
    Competition("UEFA_EUROPA_LEAGUE", "UEFA Europa League", None, "EUROPE", "CONTINENTAL_CLUB", aliases=("لیگ یوفا",)),
    Competition("UEFA_CONFERENCE_LEAGUE", "UEFA Conference League", None, "EUROPE", "CONTINENTAL_CLUB"),
    Competition("CONMEBOL_LIBERTADORES", "CONMEBOL Libertadores", None, "SOUTH_AMERICA", "CONTINENTAL_CLUB"),
    Competition("CAF_CHAMPIONS_LEAGUE", "CAF Champions League", None, "AFRICA", "CONTINENTAL_CLUB"),
    Competition("AFRICAN_FOOTBALL_LEAGUE", "African Football League", None, "AFRICA", "REGIONAL_CLUB"),
    Competition("CONMEBOL_SUDAMERICANA", "CONMEBOL Sudamericana", None, "SOUTH_AMERICA", "CONTINENTAL_CLUB"),
    Competition("LATAM_CLUB_COMPETITIONS", "Other Latin American club competitions", None, "LATIN_AMERICA", "REGIONAL_CLUB", notes="Umbrella discovery scope; resolve into named competitions before ingestion."),
    Competition("CONCACAF_CHAMPIONS_CUP", "CONCACAF Champions Cup", None, "NORTH_AMERICA", "CONTINENTAL_CLUB"),
    Competition("CONCACAF_CENTRAL_AMERICA", "CONCACAF Central American Cup", None, "CENTRAL_AMERICA", "REGIONAL_CLUB"),
    Competition("CONCACAF_CARIBBEAN", "CONCACAF Caribbean Cup", None, "CARIBBEAN", "REGIONAL_CLUB"),
]


# The requested domestic cup scope is represented separately from league seasons.
# These are discovery families, not assertions that a specific cup edition exists.
_CUP_COUNTRIES = {
    "England": "ENG", "Italy": "ITA", "Portugal": "POR", "Spain": "ESP",
    "France": "FRA", "Türkiye": "TUR", "Brazil": "BRA",
    "United States": "USA", "Costa Rica": "CRC", "Chile": "CHI",
    "Mexico": "MEX", "Paraguay": "PAR", "Uruguay": "URU",
    "Argentina": "ARG", "Saudi Arabia": "KSA",
    "United Arab Emirates": "UAE", "Qatar": "QAT", "Iran": "IRN",
    "Jamaica": "JAM", "Egypt": "EGY", "Morocco": "MAR",
    "Bolivia": "BOL", "Algeria": "ALG", "Ecuador": "ECU",
    "Colombia": "COL", "Cameroon": "CMR", "Peru": "PER",
    "South Africa": "RSA", "Nigeria": "NGA", "Canada": "CAN",
}
_EUROPEAN_CUP_COUNTRIES = {
    "Albania": "ALB", "Andorra": "AND", "Armenia": "ARM", "Austria": "AUT",
    "Azerbaijan": "AZE", "Belarus": "BLR", "Belgium": "BEL",
    "Bosnia and Herzegovina": "BIH", "Bulgaria": "BUL", "Croatia": "CRO",
    "Cyprus": "CYP", "Czechia": "CZE", "Denmark": "DEN", "England": "ENG",
    "Estonia": "EST", "Faroe Islands": "FRO", "Finland": "FIN", "France": "FRA",
    "Georgia": "GEO", "Germany": "GER", "Gibraltar": "GIB", "Greece": "GRE",
    "Hungary": "HUN", "Iceland": "ISL", "Israel": "ISR", "Italy": "ITA",
    "Kazakhstan": "KAZ", "Kosovo": "KOS", "Latvia": "LVA", "Liechtenstein": "LIE",
    "Lithuania": "LTU", "Luxembourg": "LUX", "Malta": "MLT", "Moldova": "MDA",
    "Montenegro": "MNE", "Netherlands": "NED", "North Macedonia": "MKD",
    "Northern Ireland": "NIR", "Norway": "NOR", "Poland": "POL", "Portugal": "POR",
    "Republic of Ireland": "IRL", "Romania": "ROU", "Russia": "RUS",
    "San Marino": "SMR", "Scotland": "SCO", "Serbia": "SRB", "Slovakia": "SVK",
    "Slovenia": "SVN", "Spain": "ESP", "Sweden": "SWE", "Switzerland": "SUI",
    "Türkiye": "TUR", "Ukraine": "UKR", "Wales": "WAL",
}
_CUP_COUNTRIES = {**_EUROPEAN_CUP_COUNTRIES, **_CUP_COUNTRIES}

_CUP_ENTRIES = [
    Competition(
        competition_id=f"{code}_DOMESTIC_CUP_FAMILY",
        canonical_name=f"{country} domestic cup competitions",
        country=country, region="DOMESTIC", competition_type="DOMESTIC_CUP_FAMILY",
        notes="Discover each official senior cup and season separately; no cup name, source, or result is presumed.",
    )
    for country, code in _CUP_COUNTRIES.items()
]

COMPETITIONS: tuple[Competition, ...] = tuple(_ENTRIES + _CUP_ENTRIES)
_BY_ID = {item.competition_id: item for item in COMPETITIONS}


def get_competition(competition_id: str) -> Competition:
    """Return one exact registry entry; unknown IDs raise KeyError."""
    return _BY_ID[competition_id]


def find_competitions(query: str) -> list[Competition]:
    """Case-insensitive exact/substring lookup over IDs, names, and aliases."""
    needle = query.strip().casefold()
    if not needle:
        return []
    return [
        item for item in COMPETITIONS
        if needle in item.competition_id.casefold()
        or needle in item.canonical_name.casefold()
        or any(needle in alias.casefold() for alias in item.aliases)
    ]


def export_catalog() -> dict:
    """Machine-readable catalogue with explicit non-verified acquisition state."""
    return {
        "contract": "58321",
        "amendment": "AMD274",
        "catalog_version": 1,
        "policy": [
            "ADDITIVE", "ZERO_DELETION", "ZERO_FABRICATION",
            "ZERO_SILENT_DEFAULT", "FULL_INHERITANCE",
            "INDEPENDENT_RUNS", "EVIDENCE_LINEAGE_INTEGRITY",
        ],
        "entry_count": len(COMPETITIONS),
        "status": "CATALOG_SCOPE_REGISTERED_DATA_COVERAGE_UNVERIFIED",
        "competitions": [asdict(item) for item in COMPETITIONS],
    }


def coverage_summary(entries: Iterable[Competition] = COMPETITIONS) -> dict:
    rows = list(entries)
    return {
        "catalogued": len(rows),
        "source_verified": sum(x.source_status == "VERIFIED" for x in rows),
        "historical_seasons_verified": sum(x.historical_seasons_status == "VERIFIED" for x in rows),
        "run1_validated": sum(x.run1_status == "VALIDATED" for x in rows),
        "run2l_validated": sum(x.run2l_status == "VALIDATED" for x in rows),
        "unknown_source": sum(x.source_status == "UNKNOWN" for x in rows),
        "release_authorized": False,
    }
