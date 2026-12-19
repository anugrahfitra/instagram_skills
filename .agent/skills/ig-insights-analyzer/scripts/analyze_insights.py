#!/usr/bin/env python3
"""Instagram Insights Analyzer & A/B Test Evaluator (Graph API v27.0).

Reads workspace/content_logs.json for Reels aged >= 24 hours, fetches
`plays,reach,likes,comments,shares,saved` via GET /{media-id}/insights,
computes the weighted score:
    (shares * 3) + (saved * 2) + (comments * 1.5) + (plays * 0.05)
ranks posts, declares A/B test winners (including Trial Reels), and updates
content_logs.json atomically.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

DEFAULT_LOG_PATH = Path("workspace/content_logs.json")
PRIMARY_METRICS = ("views", "reach", "likes", "comments", "shares", "saved")
FALLBACK_METRICS = ("plays", "reach", "likes", "comments", "shares", "saved")


class InsightsError(RuntimeError):
    """Raised when fetching or analyzing Instagram Insights fails."""


def get_api_config(
    *,
    access_token: str | None = None,
    api_version: str | None = None,
    login_mode: str | None = None,
) -> dict[str, str]:
    token = (access_token or os.getenv("IG_ACCESS_TOKEN", "")).strip()
    version = (api_version or os.getenv("GRAPH_API_VERSION", "v27.0")).strip()
    mode = (login_mode or os.getenv("LOGIN_MODE", "FACEBOOK")).strip().upper()

    if not token:
        raise InsightsError("Variabel environment IG_ACCESS_TOKEN belum diisi.")

    if mode == "INSTAGRAM":
        base_host = "https://graph.instagram.com"
    elif mode == "FACEBOOK":
        base_host = "https://graph.facebook.com"
    else:
        raise InsightsError(
            f"LOGIN_MODE tidak valid: {mode!r}. Gunakan 'FACEBOOK' atau 'INSTAGRAM'."
        )

    return {
        "access_token": token,
        "api_version": version,
        "login_mode": mode,
        "base_url": f"{base_host}/{version}",
    }


def compute_performance_score(metrics: dict[str, int | float]) -> float:
    """Compute weighted Reels performance score."""
    shares = float(metrics.get("shares", 0) or 0)
    saved = float(metrics.get("saved", 0) or 0)
    comments = float(metrics.get("comments", 0) or 0)
    plays = float(metrics.get("plays", 0) or 0)
    score = (shares * 3.0) + (saved * 2.0) + (comments * 1.5) + (plays * 0.05)
    return round(score, 2)


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_metric_values(payload: dict[str, Any]) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in payload.get("data", []):
        name = item.get("name")
        values = item.get("values") or []
        val = 0
        if values and isinstance(values[0], dict):
            raw = values[0].get("value", 0)
            if isinstance(raw, (int, float)):
                val = int(raw)
        if name:
            result[str(name)] = val
    return result


def fetch_media_insights(
    config: dict[str, str], media_id: str, *, timeout: int = 30
) -> dict[str, Any]:
    """Fetch insights metrics for a media object.

    Graph API v27.0 replaced `plays` with `views` on Reels insights, so we query
    `views` first (saving an error round-trip) and fall back to `plays` for older
    API versions if Meta rejects `metric[0]`/`views`.
    """
    url = f"{config['base_url']}/{media_id}/insights"
    headers = {"Authorization": f"Bearer {config['access_token']}"}
    last_error = ""

    for metric_set in (PRIMARY_METRICS, FALLBACK_METRICS):
        params = {"metric": ",".join(metric_set)}
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        try:
            payload = resp.json()
        except ValueError:
            payload = {"raw_text": resp.text[:400]}

        if resp.status_code < 400 and "error" not in payload:
            raw_metrics = _extract_metric_values(payload)
            plays_val = raw_metrics.get("plays")
            views_val = raw_metrics.get("views")
            used_views_mapping = plays_val is None and views_val is not None
            normalized_plays = int(plays_val if plays_val is not None else (views_val or 0))
            metrics: dict[str, Any] = {
                "plays": normalized_plays,
                "reach": int(raw_metrics.get("reach", 0)),
                "likes": int(raw_metrics.get("likes", 0)),
                "comments": int(raw_metrics.get("comments", 0)),
                "shares": int(raw_metrics.get("shares", 0)),
                "saved": int(raw_metrics.get("saved", 0)),
            }
            if views_val is not None:
                metrics["views"] = int(views_val)
            if used_views_mapping:
                metrics["metric_note"] = "plays dipetakan dari views (standar v27.0)"
            return metrics

        err = payload.get("error", {}) if isinstance(payload, dict) else {}
        msg = err.get("message", str(payload)) if isinstance(err, dict) else str(payload)
        last_error = f"HTTP {resp.status_code}: {msg}"

        msg_lower = msg.lower()
        if metric_set is PRIMARY_METRICS and (
            "views" in msg_lower or "plays" in msg_lower or "metric[0]" in msg_lower
        ):
            continue
        break

    raise InsightsError(f"Gagal mengambil insights media_id={media_id}: {last_error}")


def load_content_logs(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        raise InsightsError(f"File log tidak ditemukan: {log_path}")
    raw = log_path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    data = json.loads(raw)
    if not isinstance(data, list):
        raise InsightsError(f"Format {log_path} harus berupa JSON array ([]).")
    return data


def save_content_logs(log_path: Path, entries: list[dict[str, Any]]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(log_path.parent), prefix=".content_logs_", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, log_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _build_ab_comparisons(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group evaluated entries by experiment_group and declare winners."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        group = entry.get("experiment_group")
        if group and entry.get("performance_score") is not None:
            groups[str(group)].append(entry)

    summaries: list[dict[str, Any]] = []
    for group_name, items in sorted(groups.items()):
        if len(items) < 2:
            item = items[0]
            item["ab_result"] = "SINGLE_VARIANT"
            summaries.append(
                {
                    "experiment_group": group_name,
                    "status": "WAITING_PAIR",
                    "variant_count": 1,
                    "winner_media_id": None,
                    "variants": [
                        {
                            "media_id": item.get("media_id"),
                            "reel_type": item.get("reel_type"),
                            "hook": item.get("hook"),
                            "performance_score": item.get("performance_score"),
                        }
                    ],
                }
            )
            continue

        ranked = sorted(
            items, key=lambda e: float(e.get("performance_score", 0.0)), reverse=True
        )
        top_score = float(ranked[0]["performance_score"])
        second_score = float(ranked[1]["performance_score"])
        is_tie = abs(top_score - second_score) < 1e-6

        if is_tie:
            for item in ranked:
                item["ab_result"] = (
                    "TIE" if abs(float(item["performance_score"]) - top_score) < 1e-6 else "LOSER"
                )
            winner_id = None
            status = "TIE"
        else:
            for idx, item in enumerate(ranked):
                item["ab_result"] = "WINNER" if idx == 0 else "LOSER"
            winner_id = ranked[0].get("media_id")
            status = "DECIDED"

        score_diff = round(top_score - second_score, 2)
        score_ratio = (
            round(top_score / second_score, 2) if second_score > 0 else None
        )
        summaries.append(
            {
                "experiment_group": group_name,
                "status": status,
                "variant_count": len(ranked),
                "winner_media_id": winner_id,
                "winner_reel_type": ranked[0].get("reel_type") if winner_id else None,
                "winner_hook": ranked[0].get("hook") if winner_id else None,
                "score_diff": score_diff,
                "score_ratio": score_ratio,
                "variants": [
                    {
                        "media_id": v.get("media_id"),
                        "reel_type": v.get("reel_type"),
                        "graduation_strategy": v.get("graduation_strategy"),
                        "hook": v.get("hook"),
                        "performance_score": v.get("performance_score"),
                        "ab_result": v.get("ab_result"),
                    }
                    for v in ranked
                ],
            }
        )

    return summaries


def _build_type_comparison(entries: list[dict[str, Any]]) -> dict[str, Any]:
    buckets: dict[str, list[float]] = defaultdict(list)
    for entry in entries:
        score = entry.get("performance_score")
        reel_type = entry.get("reel_type") or "UNKNOWN"
        if score is not None:
            buckets[str(reel_type)].append(float(score))

    summary: dict[str, Any] = {}
    for rtype, scores in sorted(buckets.items()):
        summary[rtype] = {
            "count": len(scores),
            "avg_score": round(sum(scores) / len(scores), 2),
            "max_score": round(max(scores), 2),
            "min_score": round(min(scores), 2),
        }
    return summary


def analyze_logs(
    *,
    log_path: Path = DEFAULT_LOG_PATH,
    min_age_hours: float = 24.0,
    force_refresh: bool = False,
    dry_run: bool = False,
    timeout: int = 30,
) -> dict[str, Any]:
    """Evaluate eligible content entries and produce a structured comparison report."""
    entries = load_content_logs(log_path)
    now_utc = datetime.now(timezone.utc)

    eligible: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for entry in entries:
        media_id = entry.get("media_id")
        if not media_id:
            skipped.append({"media_id": None, "reason": "media_id kosong"})
            continue

        published_at = _parse_iso_datetime(entry.get("published_at"))
        if published_at is None:
            skipped.append({"media_id": media_id, "reason": "published_at tidak valid"})
            continue

        age_hours = (now_utc - published_at).total_seconds() / 3600.0
        if age_hours < min_age_hours:
            skipped.append(
                {
                    "media_id": media_id,
                    "reason": f"umur konten {age_hours:.1f} jam (< {min_age_hours:.1f} jam)",
                }
            )
            continue

        if not force_refresh and entry.get("evaluation_status") == "EVALUATED":
            skipped.append({"media_id": media_id, "reason": "sudah dievaluasi"})
            continue

        eligible.append(entry)

    failures: list[dict[str, Any]] = []
    newly_evaluated: list[dict[str, Any]] = []

    if eligible:
        config = get_api_config()
        for entry in eligible:
            media_id = str(entry["media_id"])
            try:
                metrics = fetch_media_insights(config, media_id, timeout=timeout)
                score = compute_performance_score(metrics)
                entry["insights"] = metrics
                entry["performance_score"] = score
                entry["evaluated_at"] = now_utc.isoformat()
                entry["evaluation_status"] = "EVALUATED"
                newly_evaluated.append(entry)
            except InsightsError as exc:
                failures.append({"media_id": media_id, "error": str(exc)})

    all_evaluated = [
        e for e in entries if e.get("evaluation_status") == "EVALUATED" and e.get("performance_score") is not None
    ]
    ab_tests = _build_ab_comparisons(all_evaluated)
    type_comparison = _build_type_comparison(all_evaluated)

    ranked = sorted(
        all_evaluated, key=lambda e: float(e.get("performance_score", 0.0)), reverse=True
    )
    ranking_output = [
        {
            "rank": idx + 1,
            "media_id": e.get("media_id"),
            "reel_type": e.get("reel_type"),
            "experiment_group": e.get("experiment_group"),
            "ab_result": e.get("ab_result"),
            "hook": e.get("hook"),
            "performance_score": e.get("performance_score"),
            "insights": e.get("insights"),
            "published_at": e.get("published_at"),
            "evaluated_at": e.get("evaluated_at"),
        }
        for idx, e in enumerate(ranked)
    ]

    if not dry_run and (newly_evaluated or ab_tests):
        save_content_logs(log_path, entries)

    return {
        "analyzed_at": now_utc.isoformat(),
        "log_path": str(log_path),
        "min_age_hours": min_age_hours,
        "formula": "(shares * 3) + (saved * 2) + (comments * 1.5) + (plays * 0.05)",
        "total_entries": len(entries),
        "eligible_count": len(eligible),
        "evaluated_count": len(newly_evaluated),
        "total_evaluated_history": len(all_evaluated),
        "skipped_count": len(skipped),
        "failed_count": len(failures),
        "dry_run": dry_run,
        "top_performer": ranking_output[0] if ranking_output else None,
        "lowest_performer": ranking_output[-1] if len(ranking_output) >= 2 else None,
        "ranking": ranking_output,
        "ab_tests": ab_tests,
        "type_comparison": type_comparison,
        "skipped": skipped,
        "failures": failures,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analisis performa Instagram Reels & pemenang A/B test dari content_logs.json."
    )
    parser.add_argument(
        "--log-path",
        default=str(DEFAULT_LOG_PATH),
        help="Path file log pusat (default: workspace/content_logs.json).",
    )
    parser.add_argument(
        "--min-age-hours",
        type=float,
        default=24.0,
        help="Umur minimal konten sebelum dievaluasi dalam jam (default: 24).",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Tarik ulang insights untuk seluruh konten yang sudah berumur >= min-age-hours.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Path opsional untuk menyimpan ringkasan laporan JSON.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Hitung laporan tanpa menulis perubahan ke content_logs.json.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Timeout request HTTP dalam detik (default: 30).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        report = analyze_logs(
            log_path=Path(args.log_path),
            min_age_hours=args.min_age_hours,
            force_refresh=args.force_refresh,
            dry_run=args.dry_run,
            timeout=args.timeout,
        )
    except InsightsError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    output_json = json.dumps({"ok": True, **report}, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_json + "\n", encoding="utf-8")

    print(output_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
