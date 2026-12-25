"""Free Open-Matchday CSV adapter and venue-specific historical feature builder.

The source is refreshed daily, not at T-10. This module therefore creates
historical evidence/features only and explicitly refuses to label them as a
stadium T-10 snapshot. Empty CSV cells remain UNKNOWN (never zero).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

BASE_URL = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
SOURCE_REPOSITORY = "https://github.com/oladeeayo/open-matchday"
LICENSE = "non-commercial informational/research use; attribution required"

NUMERIC_FIELDS = (
    "ft_home", "ft_away", "ht_home", "ht_away",
    "home_shots", "away_shots", "home_target", "away_target",
    "home_fouls", "away_fouls", "home_corners", "away_corners",
    "home_yellow", "away_yellow", "home_red", "away_red",
    "home_possession", "away_possession", "home_blocked_shots",
    "away_blocked_shots", "home_offsides", "away_offsides",
    "home_saves", "away_saves", "home_passes", "away_passes",
    "home_passes_acc", "away_passes_acc", "home_crosses", "away_crosses",
    "home_crosses_acc", "away_crosses_acc", "home_xg", "away_xg",
    "home_xgot", "away_xgot", "home_xa", "away_xa",
    "home_big_chances", "away_big_chances", "home_box_shots",
    "away_box_shots", "home_box_touches", "away_box_touches",
)

TEAM_METRICS = {
    "goals_for": ("ft_home", "ft_away"),
    "goals_against": ("ft_away", "ft_home"),
    "shots": ("home_shots", "away_shots"),
    "shots_on_target": ("home_target", "away_target"),
    "fouls": ("home_fouls", "away_fouls"),
    "corners": ("home_corners", "away_corners"),
    "yellow_cards": ("home_yellow", "away_yellow"),
    "red_cards": ("home_red", "away_red"),
    "possession_pct": ("home_possession", "away_possession"),
    "blocked_shots": ("home_blocked_shots", "away_blocked_shots"),
    "offsides": ("home_offsides", "away_offsides"),
    "saves": ("home_saves", "away_saves"),
    "passes": ("home_passes", "away_passes"),
    "accurate_passes": ("home_passes_acc", "away_passes_acc"),
    "crosses": ("home_crosses", "away_crosses"),
    "accurate_crosses": ("home_crosses_acc", "away_crosses_acc"),
    "xg": ("home_xg", "away_xg"),
    "xgot": ("home_xgot", "away_xgot"),
    "xa": ("home_xa", "away_xa"),
    "big_chances": ("home_big_chances", "away_big_chances"),
    "box_shots": ("home_box_shots", "away_box_shots"),
    "box_touches": ("home_box_touches", "away_box_touches"),
}


class OpenMatchdayError(RuntimeError):
    pass


def _normalise_team(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value))
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _kickoff(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("kickoff_utc must be ISO-8601 with timezone") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("kickoff_utc must include timezone")
    return dt.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def parse_results_csv(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    required = {"date", "home", "away", "ft_home", "ft_away"}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
        raise OpenMatchdayError("CSV header missing required result fields")
    rows = []
    for row in reader:
        if not row.get("date") or not row.get("home") or not row.get("away"):
            continue
        try:
            datetime.strptime(row["date"], "%Y-%m-%d")
        except ValueError:
            continue
        h, a = _number(row.get("ft_home")), _number(row.get("ft_away"))
        if h is None or a is None:
            continue
        clean = dict(row)
        clean["ft_home"], clean["ft_away"] = h, a
        for key in NUMERIC_FIELDS:
            if key not in ("ft_home", "ft_away"):
                clean[key] = _number(row.get(key))
        clean["_match_key"] = hashlib.sha256(
            f'{row["date"]}|{_normalise_team(row["home"])}|{_normalise_team(row["away"])}'.encode()
        ).hexdigest()[:20]
        rows.append(clean)
    return rows


def fetch_results_csv(folder: str, season_code: str, timeout: int = 20) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Z0-9]+_[0-9]+_[a-z0-9-]+", folder):
        raise ValueError("invalid Open-Matchday competition folder")
    if not re.fullmatch(r"[0-9]{4}", str(season_code)):
        raise ValueError("season_code must be four digits, e.g. 2627")
    url = f"{BASE_URL}/{folder}/results_{season_code}.csv"
    req = urllib.request.Request(url, headers={"User-Agent": "Contract58321/1.3 (+non-commercial research)",
                                               "Accept": "text/csv"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                raise OpenMatchdayError(f"source returned HTTP {response.status}")
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise OpenMatchdayError(f"source returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise OpenMatchdayError(f"source network error: {exc.reason}") from exc
    retrieved = datetime.now(timezone.utc).isoformat()
    rows = parse_results_csv(raw.decode("utf-8-sig"))
    if not rows:
        raise OpenMatchdayError("source returned no valid finished matches")
    return {
        "provider": "Open-Matchday",
        "source_url": url,
        "repository": SOURCE_REPOSITORY,
        "license": LICENSE,
        "retrieved_at_utc": retrieved,
        "season_code": season_code,
        "competition_folder": folder,
        "row_count": len(rows),
        "matches": rows,
        "freshness": "DAILY_DATASET_NOT_T10",
    }


def _team_side(row: dict[str, Any], team_key: str) -> str:
    return "home" if _normalise_team(row["home"]) == team_key else "away"


def _metric_value(row: dict[str, Any], metric: str, side: str) -> float | None:
    home_key, away_key = TEAM_METRICS[metric]
    return row.get(home_key if side == "home" else away_key)


def _summarise(rows: list[dict[str, Any]], team_key: str, side: str) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    for metric in TEAM_METRICS:
        values = [_metric_value(row, metric, side) for row in rows]
        observed = [v for v in values if v is not None]
        metrics[metric] = {
            "mean": round(sum(observed) / len(observed), 6) if observed else None,
            "observed": len(observed),
            "missing": len(values) - len(observed),
            "status": "ESTIMATED" if observed else "UNKNOWN",
            "method": "arithmetic mean of observed venue-specific match values",
        }
    points = 0
    for row in rows:
        gf = _metric_value(row, "goals_for", side)
        ga = _metric_value(row, "goals_against", side)
        points += 3 if gf > ga else 1 if gf == ga else 0
    return {
        "team_key": team_key,
        "venue": side,
        "sample_size": len(rows),
        "points": points,
        "points_per_match": round(points / len(rows), 6) if rows else None,
        "metrics": metrics,
        "match_evidence": [{
            "match_key": row["_match_key"], "date": row["date"],
            "home": row["home"], "away": row["away"],
            "goals_for": _metric_value(row, "goals_for", side),
            "goals_against": _metric_value(row, "goals_against", side),
            "source_row_provider": row.get("source", "UNKNOWN"),
        } for row in rows],
    }


def build_five_match_features(snapshot: dict[str, Any], home_team: str, away_team: str,
                              kickoff_utc: str, minimum: int = 5) -> dict[str, Any]:
    """Build separate home-at-home and away-away samples from pre-kickoff rows.

    This builder never invents missing stats, never treats blank as zero, and
    never labels a daily dataset as an exact T-10 snapshot.
    """
    if minimum < 5:
        raise ValueError("contract minimum is five matches per venue")
    kickoff = _kickoff(kickoff_utc)
    home_key, away_key = _normalise_team(home_team), _normalise_team(away_team)
    if not home_key or not away_key or home_key == away_key:
        raise ValueError("distinct home and away team names are required")
    # This source publishes date-only records. A same-calendar-day row has no
    # kickoff time, so it cannot be proven to precede the fixture. Exclude the
    # entire fixture date rather than admitting a future match on that day.
    kickoff_date = kickoff.date()
    eligible = [r for r in snapshot.get("matches", [])
                if datetime.strptime(r["date"], "%Y-%m-%d").date() < kickoff_date]
    home_rows = sorted(
        [r for r in eligible if _normalise_team(r["home"]) == home_key],
        key=lambda r: (r["date"], r["_match_key"]), reverse=True
    )[:minimum]
    away_rows = sorted(
        [r for r in eligible if _normalise_team(r["away"]) == away_key],
        key=lambda r: (r["date"], r["_match_key"]), reverse=True
    )[:minimum]
    missing = []
    if len(home_rows) < minimum:
        missing.append({"team": home_team, "venue": "home", "required": minimum, "available": len(home_rows)})
    if len(away_rows) < minimum:
        missing.append({"team": away_team, "venue": "away", "required": minimum, "available": len(away_rows)})
    return {
        "status": "EXECUTED_PARTIAL_FEATURE_BUILD" if not missing else "PARTIAL_INSUFFICIENT_VENUE_SAMPLE",
        "fixture": {"home": home_team, "away": away_team, "kickoff_utc": kickoff.isoformat()},
        "run2l_samples": {
            "home_team_home": _summarise(home_rows, home_key, "home"),
            "away_team_away": _summarise(away_rows, away_key, "away"),
        },
        "sample_gate": {"required_per_team": minimum, "missing": missing,
                        "passed": not missing},
        "source": {
            "provider": snapshot.get("provider", "UNKNOWN"),
            "url": snapshot.get("source_url", "UNKNOWN"),
            "retrieved_at_utc": snapshot.get("retrieved_at_utc", "UNKNOWN"),
            "license": snapshot.get("license", LICENSE),
            "freshness": "DAILY_DATASET_NOT_T10",
            "t10_status": "NOT_VERIFIED",
        },
        "field_semantics": "NULL means UNKNOWN; per-metric observed/missing counts are retained",
        "same_day_policy": "EXCLUDED_DATE_ONLY_SOURCE_CANNOT_PROVE_PRE_KICKOFF_ORDER",
        "unsupported_from_this_source": [
            "exact T-10 snapshot", "confirmed pre-match starting lineups",
            "injury and suspension verification", "coach identity and tactical instructions",
            "player-v-player matchup effects", "live event probabilities",
        ],
        "four_engine_ready": False,
        "four_engine_blockers": [
            "daily historical CSV is not an exact T-10 evidence snapshot",
            "four-engine raw-feature binding and coefficient lineage are not yet implemented",
            "player/coach/tactical fields require independent sourced evidence",
        ],
        "fingerprint": hashlib.sha256(json.dumps({
            "fixture": [home_key, away_key, kickoff.isoformat()],
            "home": [r["_match_key"] for r in home_rows],
            "away": [r["_match_key"] for r in away_rows],
            "source": snapshot.get("source_url"),
        }, sort_keys=True).encode()).hexdigest(),
    }
