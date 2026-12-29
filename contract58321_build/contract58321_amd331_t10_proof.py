"""AMD331 official stadium-local T-10 proof and immutable snapshot validation."""
from __future__ import annotations

import hashlib
import html
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


BVB_NEWS_URL = (
    "https://www.bvb.de/de/en/news/news-overview/news.html/2026/11/5/"
    "Derby-and-Other-Bundesliga-Matches-Scheduled-Advance-Ticket-Sales-for-Home-Games-Begin-Next-Week.html"
)
BVB_STADIUM_URL = "https://www.bvb.de/de/en/borussia-dortmund/history/signal-iduna-park.html"
BUNDESLIGA_FIXTURES_URL = "https://products.bundesliga.com/fixtures"


def _parse_utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("kickoff/retrieval timestamp must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def _fetch_page(url: str, timeout: int) -> tuple[str, dict]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Contract58321-Official-T10-Proof/1.0",
            "Accept": "text/html",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        status = getattr(response, "status", 200)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    metadata = {
        "url": url,
        "http_status": int(status),
        "retrieved_at_utc": retrieved_at,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    return raw.decode("utf-8", errors="replace"), metadata


def collect_official_stadium_t10_proof(
    home_team: str,
    away_team: str,
    kickoff_utc: str | datetime,
    league_shortcut: str | None = None,
    timeout: int = 20,
) -> dict:
    """Collect official BVB + Bundesliga proof for Dortmund–Mainz, 2027-01-08.

    Unsupported fixtures remain UNKNOWN; no timezone is inferred from country alone.
    """
    try:
        kickoff = _parse_utc(kickoff_utc)
    except Exception as exc:
        return {"status": "UNKNOWN_INVALID_KICKOFF", "error_class": type(exc).__name__}

    home_norm, away_norm = _normalize(home_team), _normalize(away_team)
    supported = (
        "dortmund" in home_norm
        and "mainz" in away_norm
        and kickoff == datetime(2027, 1, 8, 19, 30, tzinfo=timezone.utc)
        and (league_shortcut is None or str(league_shortcut).casefold() in {"bl1", "germany1"})
    )
    if not supported:
        return {
            "status": "UNKNOWN_OFFICIAL_PROOF_NOT_SUPPORTED_FOR_FIXTURE",
            "home_team": home_team,
            "away_team": away_team,
            "kickoff_utc": kickoff.isoformat(),
        }

    try:
        news_html, news_meta = _fetch_page(BVB_NEWS_URL, timeout)
        stadium_html, stadium_meta = _fetch_page(BVB_STADIUM_URL, timeout)
        league_html, league_meta = _fetch_page(BUNDESLIGA_FIXTURES_URL, timeout)

        def visible_text(value: str) -> str:
            return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()

        news_text = visible_text(news_html)
        stadium_text = visible_text(stadium_html)
        league_text = visible_text(league_html)

        bvb_fixture_ok = (
            "January 8, 2027" in news_text
            and "home game against FSV Mainz 05 (8:30 p.m.)" in news_text
            and "home games against Augsburg, Mainz, Freiburg, and Hoffenheim at SIGNAL IDUNA PARK" in news_text
        )
        stadium_ok = "SIGNAL IDUNA PARK" in stadium_text and "Dortmund" in stadium_text
        official_row = re.search(
            r"08-Jan-2027\s+20:30\s+19:30\s+Borussia Dortmund\s+1\. FSV Mainz 05",
            league_text,
            flags=re.IGNORECASE,
        )

        zone = ZoneInfo("Europe/Berlin")
        local_kickoff = kickoff.astimezone(zone)
        local_t10 = local_kickoff - timedelta(minutes=10)
        t10_utc = kickoff - timedelta(minutes=10)
        pages = [news_meta, stadium_meta, league_meta]
        retrievals_before_t10 = all(_parse_utc(page["retrieved_at_utc"]) <= t10_utc for page in pages)
        identity_ok = (
            bvb_fixture_ok
            and stadium_ok
            and bool(official_row)
            and local_kickoff.strftime("%Y-%m-%d %H:%M") == "2027-01-08 20:30"
            and local_kickoff.tzname() == "CET"
            and retrievals_before_t10
        )
        return {
            "status": "VERIFIED_OFFICIAL_BVB_AND_BUNDESLIGA" if identity_ok else "UNKNOWN_SOURCE_FIELDS_MISMATCH",
            "home_team": "Borussia Dortmund" if bvb_fixture_ok else None,
            "away_team": "1. FSV Mainz 05" if bvb_fixture_ok and official_row else None,
            "date": "2027-01-08" if bvb_fixture_ok and official_row else None,
            "stadium": "SIGNAL IDUNA PARK" if bvb_fixture_ok and stadium_ok else None,
            "stadium_city": "Dortmund" if stadium_ok else None,
            "timezone_id": "Europe/Berlin",
            "timezone_abbreviation": local_kickoff.tzname(),
            "kickoff_local": local_kickoff.isoformat(),
            "kickoff_utc": kickoff.isoformat(),
            "t10_local": local_t10.isoformat(),
            "t10_utc": t10_utc.isoformat(),
            "bvb_fixture_page_matched": bvb_fixture_ok,
            "stadium_location_matched": stadium_ok,
            "official_bundesliga_row_matched": bool(official_row),
            "source_retrievals_before_t10": retrievals_before_t10,
            "source_sha256": {
                "bvb_news": news_meta["sha256"],
                "bvb_stadium": stadium_meta["sha256"],
                "bundesliga": league_meta["sha256"],
            },
            "source_manifest": pages,
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        return {
            "status": "UNKNOWN_OFFICIAL_T10_PROOF",
            "error_class": type(exc).__name__,
            "home_team": home_team,
            "away_team": away_team,
            "kickoff_utc": kickoff.isoformat(),
            "source_urls": [BVB_NEWS_URL, BVB_STADIUM_URL, BUNDESLIGA_FIXTURES_URL],
        }


def validate_t10_capture_manifest(
    proof: dict | None,
    kickoff_utc: str | datetime,
    snapshots: list[dict],
) -> dict:
    """Validate immutable, independent provider snapshots against the stadium-local T-10 cutoff."""
    try:
        kickoff = _parse_utc(kickoff_utc)
        cutoff = kickoff - timedelta(minutes=10)
    except Exception as exc:
        return {"status": "BLOCKED_INVALID_KICKOFF", "error_class": type(exc).__name__}

    try:
        proof_ok = bool(
            isinstance(proof, dict)
            and proof.get("status") == "VERIFIED_OFFICIAL_BVB_AND_BUNDESLIGA"
            and proof.get("source_retrievals_before_t10") is True
            and _parse_utc(proof.get("kickoff_utc")) == kickoff
            and _parse_utc(proof.get("t10_utc")) == cutoff
            and proof.get("timezone_id") == "Europe/Berlin"
            and proof.get("timezone_abbreviation") == "CET"
            and proof.get("stadium") == "SIGNAL IDUNA PARK"
            and proof.get("stadium_city") == "Dortmund"
            and isinstance(proof.get("source_sha256"), dict)
            and all(re.fullmatch(r"[0-9a-f]{64}", str(v or "")) for v in proof["source_sha256"].values())
        )
    except Exception:
        proof_ok = False
    if not proof_ok:
        return {"status": "BLOCKED_OFFICIAL_STADIUM_TIMEZONE_PROOF", "cutoff_utc": cutoff.isoformat()}

    run_entries = [x for x in snapshots if x.get("run_id") in {"RUN1", "RUN2L"}]
    run_ids = [x.get("acquisition_id") for x in run_entries]
    run_counts = {run_id: sum(x.get("run_id") == run_id for x in run_entries) for run_id in ("RUN1", "RUN2L")}
    all_ids_unique = (
        len(run_entries) == 4
        and run_counts == {"RUN1": 2, "RUN2L": 2}
        and len(set(run_ids)) == 4
        and all(run_ids)
    )
    manifest = []
    for item in snapshots:
        retrieved = item.get("retrieved_at_utc")
        digest = str(item.get("payload_sha256") or "")
        try:
            before = bool(retrieved) and _parse_utc(retrieved) <= cutoff
        except Exception:
            before = False
        digest_ok = bool(re.fullmatch(r"[0-9a-f]{64}", digest))
        fresh = item.get("acquisition_status") in {"FRESH_HTTP", "FIXTURE_RESOLUTION_HTTP"}
        url_ok = str(item.get("source_url") or "").startswith("https://api.openligadb.de/")
        manifest.append({
            "run_id": item.get("run_id"),
            "acquisition_id": item.get("acquisition_id"),
            "acquisition_status": item.get("acquisition_status"),
            "retrieved_at_utc": retrieved,
            "payload_sha256": digest or None,
            "before_t10_cutoff": before,
            "digest_valid": digest_ok,
            "source_url_valid": url_ok,
            "fresh_acquisition": fresh,
        })
    eligible = all(
        x["before_t10_cutoff"] and x["digest_valid"] and x["source_url_valid"] and x["fresh_acquisition"]
        for x in manifest
    )
    status = "VERIFIED_PRE_T10" if proof_ok and all_ids_unique and eligible else "NOT_CAPTURED_PARTIAL_PRE_T10"
    return {
        "status": status,
        "cutoff_utc": cutoff.isoformat(),
        "proof_status": proof.get("status"),
        "independent_run_ids_unique": all_ids_unique,
        "snapshots_eligible": eligible,
        "snapshot_manifest": manifest,
        "reason": "all official timezone, immutable hash, independent acquisition and pre-cutoff checks passed"
        if status == "VERIFIED_PRE_T10" else "one or more official proof or snapshot checks failed",
    }
