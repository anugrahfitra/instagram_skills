#!/usr/bin/env python3
"""Helper utilities for the ig-copywriting-evolver self-improving loop.

Subcommands:
  - show-playbook:      Display COPYWRITING_PLAYBOOK.md with conciseness metrics.
  - extract-comparison: Extract quantitative text features from top vs bottom
                        evaluated Reels in workspace/content_logs.json.
  - append-log:         Append a dated evaluation row to the playbook changelog table.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_LOG_PATH = Path("workspace/content_logs.json")
DEFAULT_PLAYBOOK_PATH = Path("workspace/COPYWRITING_PLAYBOOK.md")
MAX_RECOMMENDED_LINES = 120

HASHTAG_RE = re.compile(r"#\w+")
NUMBER_RE = re.compile(r"\b\d+\b")


class PlaybookError(RuntimeError):
    """Raised when reading, analyzing, or updating playbook data fails."""


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".playbook_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _extract_text_features(entry: dict[str, Any]) -> dict[str, Any]:
    caption = str(entry.get("caption") or "")
    lines = [ln.strip() for ln in caption.splitlines() if ln.strip()]
    hook = str(entry.get("hook") or (lines[0] if lines else "")).strip()
    cta = str(entry.get("cta") or "").strip()
    cover = entry.get("cover") if isinstance(entry.get("cover"), dict) else {}
    cover_text = str(cover.get("cover_text") or "").strip()
    hashtags = HASHTAG_RE.findall(caption)
    insights = entry.get("insights") if isinstance(entry.get("insights"), dict) else {}

    return {
        "media_id": entry.get("media_id"),
        "reel_type": entry.get("reel_type"),
        "experiment_group": entry.get("experiment_group"),
        "ab_result": entry.get("ab_result"),
        "performance_score": entry.get("performance_score"),
        "insights": {
            "plays": insights.get("plays", 0),
            "reach": insights.get("reach", 0),
            "likes": insights.get("likes", 0),
            "comments": insights.get("comments", 0),
            "shares": insights.get("shares", 0),
            "saved": insights.get("saved", 0),
        },
        "hook": {
            "text": hook,
            "word_count": len(hook.split()),
            "char_count": len(hook),
            "has_number": bool(NUMBER_RE.search(hook)),
            "has_question": "?" in hook,
        },
        "caption": {
            "text": caption,
            "word_count": len(caption.split()),
            "char_count": len(caption),
            "line_count": len(lines),
            "hashtag_count": len(hashtags),
        },
        "cta": {
            "text": cta,
            "present": bool(cta),
        },
        "cover_text": {
            "text": cover_text,
            "word_count": len(cover_text.split()) if cover_text else 0,
        },
    }


def _avg(values: list[int | float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _summarize_group(items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {}
    return {
        "count": len(items),
        "avg_score": _avg([float(i["performance_score"]) for i in items]),
        "avg_hook_words": _avg([i["hook"]["word_count"] for i in items]),
        "avg_caption_words": _avg([i["caption"]["word_count"] for i in items]),
        "avg_hashtag_count": _avg([i["caption"]["hashtag_count"] for i in items]),
        "avg_cover_words": _avg([i["cover_text"]["word_count"] for i in items]),
        "hook_with_number_pct": round(
            100.0 * sum(1 for i in items if i["hook"]["has_number"]) / len(items), 1
        ),
        "hook_with_question_pct": round(
            100.0 * sum(1 for i in items if i["hook"]["has_question"]) / len(items), 1
        ),
    }


def show_playbook(playbook_path: Path) -> dict[str, Any]:
    if not playbook_path.exists():
        raise PlaybookError(f"File playbook tidak ditemukan: {playbook_path}")
    content = playbook_path.read_text(encoding="utf-8")
    lines = content.splitlines()
    return {
        "ok": True,
        "playbook_path": str(playbook_path),
        "line_count": len(lines),
        "max_recommended_lines": MAX_RECOMMENDED_LINES,
        "is_concise": len(lines) <= MAX_RECOMMENDED_LINES,
        "content": content,
    }


def extract_comparison(
    log_path: Path, *, top_k: int = 3, bottom_k: int = 3
) -> dict[str, Any]:
    if not log_path.exists():
        raise PlaybookError(f"File log tidak ditemukan: {log_path}")
    raw = log_path.read_text(encoding="utf-8").strip()
    entries = json.loads(raw) if raw else []
    if not isinstance(entries, list):
        raise PlaybookError(f"Format {log_path} harus berupa JSON array ([]).")

    evaluated = [
        e
        for e in entries
        if e.get("evaluation_status") == "EVALUATED" and e.get("performance_score") is not None
    ]
    ranked = sorted(
        evaluated, key=lambda e: float(e.get("performance_score", 0.0)), reverse=True
    )

    if len(ranked) < 2:
        return {
            "ok": True,
            "evaluated_count": len(ranked),
            "ready_for_evolution": False,
            "message": (
                "Minimal diperlukan 2 konten berstatus EVALUATED untuk membandingkan "
                "pola skor tertinggi vs terendah."
            ),
            "items": [_extract_text_features(e) for e in ranked],
        }

    top_slice = [_extract_text_features(e) for e in ranked[:top_k]]
    bottom_slice = [_extract_text_features(e) for e in ranked[-bottom_k:]][::-1]

    # Build paired A/B test feature comparisons when available.
    ab_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in ranked:
        group = entry.get("experiment_group")
        if group:
            ab_groups[str(group)].append(_extract_text_features(entry))

    ab_pairs: list[dict[str, Any]] = []
    for group_name, variants in sorted(ab_groups.items()):
        if len(variants) >= 2:
            ab_pairs.append(
                {
                    "experiment_group": group_name,
                    "winner": variants[0],
                    "losers": variants[1:],
                }
            )

    return {
        "ok": True,
        "evaluated_count": len(ranked),
        "ready_for_evolution": True,
        "top_k": top_k,
        "bottom_k": bottom_k,
        "top_summary": _summarize_group(top_slice),
        "bottom_summary": _summarize_group(bottom_slice),
        "top_performers": top_slice,
        "lowest_performers": bottom_slice,
        "ab_pairs": ab_pairs,
    }


def append_evolution_log(
    playbook_path: Path, *, media_ids: str, change: str, impact: str
) -> dict[str, Any]:
    if not playbook_path.exists():
        raise PlaybookError(f"File playbook tidak ditemukan: {playbook_path}")

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    clean_media = media_ids.replace("|", "/").strip() or "—"
    clean_change = change.replace("|", "/").strip()
    clean_impact = impact.replace("|", "/").strip()
    new_row = f"| {date_str} | {clean_media} | {clean_change} | {clean_impact} |"

    content = playbook_path.read_text(encoding="utf-8")
    updated = content.rstrip() + "\n" + new_row + "\n"
    _atomic_write_text(playbook_path, updated)

    line_count = len(updated.splitlines())
    return {
        "ok": True,
        "playbook_path": str(playbook_path),
        "appended_row": new_row,
        "line_count": line_count,
        "is_concise": line_count <= MAX_RECOMMENDED_LINES,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Utilitas pendukung siklus self-improving COPYWRITING_PLAYBOOK.md."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_show = sub.add_parser("show-playbook", help="Tampilkan isi COPYWRITING_PLAYBOOK.md.")
    p_show.add_argument("--playbook-path", default=str(DEFAULT_PLAYBOOK_PATH))

    p_extract = sub.add_parser(
        "extract-comparison",
        help="Ekstrak perbandingan fitur teks top-K vs bottom-K dari content_logs.json.",
    )
    p_extract.add_argument("--log-path", default=str(DEFAULT_LOG_PATH))
    p_extract.add_argument("--top-k", type=int, default=3)
    p_extract.add_argument("--bottom-k", type=int, default=3)

    p_log = sub.add_parser(
        "append-log", help="Tambahkan baris audit ke tabel Riwayat Evaluasi."
    )
    p_log.add_argument("--playbook-path", default=str(DEFAULT_PLAYBOOK_PATH))
    p_log.add_argument("--media-ids", required=True)
    p_log.add_argument("--change", required=True)
    p_log.add_argument("--impact", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "show-playbook":
            result = show_playbook(Path(args.playbook_path))
        elif args.command == "extract-comparison":
            result = extract_comparison(
                Path(args.log_path), top_k=args.top_k, bottom_k=args.bottom_k
            )
        elif args.command == "append-log":
            result = append_evolution_log(
                Path(args.playbook_path),
                media_ids=args.media_ids,
                change=args.change,
                impact=args.impact,
            )
        else:
            raise PlaybookError(f"Subcommand tidak dikenal: {args.command}")
    except (PlaybookError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
