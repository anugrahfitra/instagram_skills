#!/usr/bin/env python3
"""Instagram Reels Publisher (Regular & Trial Reels) for Graph API v27.0.

Supports:
  - REGULAR Reels and TRIAL Reels (graduation_strategy: MANUAL | SS_PERFORMANCE)
  - Audio discovery via GET /ig_audio (trending or search_query) and audio_name fallback
  - Public URL upload (video_url) or Resumable Upload (upload_type=resumable -> rupload.facebook.com)
  - Container status polling (IN_PROGRESS -> FINISHED) before /media_publish
  - Atomic logging of every published Reel into workspace/content_logs.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

DEFAULT_LOG_PATH = Path("workspace/content_logs.json")
SUPPORTED_GRADUATION_STRATEGIES = ("MANUAL", "SS_PERFORMANCE")


class PublishError(RuntimeError):
    """Raised when Instagram Graph API publishing or audio lookup fails."""


def get_api_config(
    *,
    access_token: str | None = None,
    ig_user_id: str | None = None,
    api_version: str | None = None,
    login_mode: str | None = None,
    require_credentials: bool = True,
) -> dict[str, str]:
    """Load Instagram Graph API settings from environment or explicit overrides."""
    token = (access_token or os.getenv("IG_ACCESS_TOKEN", "")).strip()
    user_id = (ig_user_id or os.getenv("IG_USER_ID", "")).strip()
    version = (api_version or os.getenv("GRAPH_API_VERSION", "v27.0")).strip()
    mode = (login_mode or os.getenv("LOGIN_MODE", "FACEBOOK")).strip().upper()

    if require_credentials:
        missing = [
            name
            for name, value in (("IG_ACCESS_TOKEN", token), ("IG_USER_ID", user_id))
            if not value
        ]
        if missing:
            raise PublishError(
                "Variabel environment wajib belum diisi: " + ", ".join(missing)
            )

    if mode == "INSTAGRAM":
        base_host = "https://graph.instagram.com"
    elif mode == "FACEBOOK":
        base_host = "https://graph.facebook.com"
    else:
        raise PublishError(
            f"LOGIN_MODE tidak valid: {mode!r}. Gunakan 'FACEBOOK' atau 'INSTAGRAM'."
        )

    return {
        "access_token": token,
        "ig_user_id": user_id,
        "api_version": version,
        "login_mode": mode,
        "base_url": f"{base_host}/{version}",
    }


def _raise_for_graph_error(response: requests.Response, context: str) -> dict[str, Any]:
    """Parse JSON response and raise a descriptive error if Graph API returned failure."""
    try:
        payload = response.json()
    except ValueError:
        payload = {"raw_text": response.text[:500]}

    if response.status_code >= 400 or "error" in payload:
        err = payload.get("error", {}) if isinstance(payload, dict) else {}
        if isinstance(err, dict):
            msg = err.get("message") or str(payload)
            code = err.get("code")
            subcode = err.get("error_subcode")
            detail = f"{msg} (code={code}, subcode={subcode})"
        else:
            detail = str(payload)
        raise PublishError(f"{context} gagal (HTTP {response.status_code}): {detail}")

    return payload


def search_audio(
    config: dict[str, str],
    *,
    search_query: str | None = None,
    audio_type: str = "music",
    limit: int = 10,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """Search trending or keyword-matched audio tracks via GET /ig_audio."""
    if config["login_mode"] != "FACEBOOK":
        print(
            "Peringatan: Endpoint /ig_audio memerlukan LOGIN_MODE=FACEBOOK "
            "(Instagram API with Facebook/Unified Login).",
            file=sys.stderr,
        )

    normalized_audio_type = audio_type.strip().lower()
    if normalized_audio_type not in {"music", "original_sound"}:
        raise PublishError(
            f"audio_type tidak valid: {audio_type!r}. Gunakan 'music' atau 'original_sound'."
        )

    params: dict[str, Any] = {
        "user_id": config["ig_user_id"],
        "audio_type": normalized_audio_type,
        "limit": limit,
    }
    if search_query:
        params["search_query"] = search_query

    url = f"{config['base_url']}/ig_audio"
    headers = {"Authorization": f"Bearer {config['access_token']}"}
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    payload = _raise_for_graph_error(resp, "Pencarian /ig_audio")
    items = payload.get("audio")
    if not isinstance(items, list):
        items = payload.get("data", [])
    return items if isinstance(items, list) else []


def _build_container_payload(
    *,
    caption: str,
    reel_type: str,
    graduation_strategy: str,
    upload_mode: str,
    video_url: str | None,
    cover_url: str | None,
    thumb_offset: int | None,
    audio_id: str | None,
    audio_name: str | None,
    audio_volume: int = 25,
    video_volume: int = 0,
    share_to_feed: bool,
    access_token: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "media_type": "REELS",
        "caption": caption,
    }
    if access_token:
        payload["access_token"] = access_token

    if upload_mode == "resumable":
        payload["upload_type"] = "resumable"
    else:
        payload["video_url"] = video_url

    if reel_type == "TRIAL":
        if graduation_strategy not in SUPPORTED_GRADUATION_STRATEGIES:
            raise PublishError(
                f"graduation_strategy tidak valid: {graduation_strategy!r}. "
                f"Gunakan salah satu dari {SUPPORTED_GRADUATION_STRATEGIES}."
            )
        payload["trial_params"] = json.dumps(
            {"graduation_strategy": graduation_strategy}
        )
    elif reel_type == "REGULAR":
        payload["share_to_feed"] = "true" if share_to_feed else "false"
    else:
        raise PublishError(f"reel_type tidak valid: {reel_type!r}. Gunakan 'REGULAR' atau 'TRIAL'.")

    if cover_url:
        payload["cover_url"] = cover_url
    elif thumb_offset is not None:
        payload["thumb_offset"] = str(thumb_offset)

    # Graph API v27.0 uses `audio_configuration` JSON for /ig_audio tracks.
    if audio_id:
        payload["audio_configuration"] = json.dumps(
            {
                "audio_id": str(audio_id),
                "audio_volume": int(audio_volume),
                "video_volume": int(video_volume),
            }
        )
    elif audio_name:
        payload["audio_name"] = audio_name

    return payload


def create_reel_container(
    config: dict[str, str], payload: dict[str, Any], *, timeout: int = 60
) -> dict[str, Any]:
    """Create an Instagram Reels media container via POST /{ig_user_id}/media."""
    url = f"{config['base_url']}/{config['ig_user_id']}/media"
    headers = {"Authorization": f"Bearer {config['access_token']}"}
    clean_payload = {k: v for k, v in payload.items() if k != "access_token"}
    resp = requests.post(url, data=clean_payload, headers=headers, timeout=timeout)
    data = _raise_for_graph_error(resp, "Pembuatan media container")
    if "id" not in data:
        raise PublishError(f"Respons container tidak mengandung 'id': {data}")
    return data


def upload_resumable_binary(
    upload_uri: str,
    video_path: Path,
    access_token: str,
    *,
    offset: int = 0,
    timeout: int = 300,
) -> dict[str, Any]:
    """Upload local video binary to Meta's rupload.facebook.com endpoint."""
    if not video_path.exists() or not video_path.is_file():
        raise PublishError(f"File video lokal tidak ditemukan: {video_path}")

    file_size = video_path.stat().st_size
    if file_size <= 0:
        raise PublishError(f"File video lokal kosong: {video_path}")

    headers = {
        "Authorization": f"OAuth {access_token}",
        "offset": str(offset),
        "file_size": str(file_size),
        "Content-Type": "video/mp4",
    }

    with video_path.open("rb") as fh:
        if offset > 0:
            fh.seek(offset)
        resp = requests.post(upload_uri, headers=headers, data=fh, timeout=timeout)

    return _raise_for_graph_error(resp, "Resumable upload ke rupload.facebook.com")


def wait_for_container(
    config: dict[str, str],
    container_id: str,
    *,
    poll_interval: int = 10,
    max_wait_seconds: int = 300,
    timeout: int = 30,
) -> dict[str, Any]:
    """Poll container processing status until FINISHED (or raise on ERROR/timeout)."""
    url = f"{config['base_url']}/{container_id}"
    headers = {"Authorization": f"Bearer {config['access_token']}"}
    params = {"fields": "status_code,status"}
    deadline = time.monotonic() + max_wait_seconds

    while True:
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        status_data = _raise_for_graph_error(resp, f"Polling status container {container_id}")
        status_code = str(status_data.get("status_code", "")).upper()

        if status_code == "FINISHED":
            return status_data
        if status_code in {"ERROR", "EXPIRED"}:
            detail = status_data.get("status") or status_data
            raise PublishError(
                f"Pemrosesan container {container_id} gagal ({status_code}): {detail}"
            )
        if status_code not in {"IN_PROGRESS", "PUBLISHED", ""}:
            raise PublishError(
                f"Status container tidak dikenal ({status_code}): {status_data}"
            )
        if status_code == "PUBLISHED":
            return status_data

        if time.monotonic() >= deadline:
            raise PublishError(
                f"Timeout menunggu container {container_id} selesai diproses "
                f"(status terakhir: {status_code or 'UNKNOWN'})."
            )
        time.sleep(poll_interval)


def publish_container(
    config: dict[str, str], container_id: str, *, timeout: int = 60
) -> str:
    """Publish a FINISHED container via POST /{ig_user_id}/media_publish."""
    url = f"{config['base_url']}/{config['ig_user_id']}/media_publish"
    headers = {"Authorization": f"Bearer {config['access_token']}"}
    data = {"creation_id": container_id}
    resp = requests.post(url, data=data, headers=headers, timeout=timeout)
    payload = _raise_for_graph_error(resp, f"Publikasi container {container_id}")
    media_id = payload.get("id")
    if not media_id:
        raise PublishError(f"Respons /media_publish tidak mengandung 'id': {payload}")
    return str(media_id)


def load_content_logs(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    raw = log_path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    data = json.loads(raw)
    if not isinstance(data, list):
        raise PublishError(f"Format {log_path} harus berupa JSON array ([]).")
    return data


def save_content_logs(log_path: Path, entries: list[dict[str, Any]]) -> None:
    """Write JSON log file atomically to prevent corruption."""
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


def append_publish_log(log_path: Path, record: dict[str, Any]) -> None:
    entries = load_content_logs(log_path)
    entries.append(record)
    save_content_logs(log_path, entries)


def _derive_hook(caption: str, explicit_hook: str | None) -> str:
    if explicit_hook and explicit_hook.strip():
        return explicit_hook.strip()
    for line in caption.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned
    return ""


def publish_reel(
    *,
    video_url: str | None = None,
    video_file: str | Path | None = None,
    caption: str = "",
    reel_type: str = "REGULAR",
    graduation_strategy: str = "MANUAL",
    cover_url: str | None = None,
    cover_text: str | None = None,
    thumb_offset: int | None = None,
    audio_id: str | None = None,
    audio_name: str | None = None,
    audio_volume: int = 25,
    video_volume: int = 0,
    share_to_feed: bool = True,
    hook: str | None = None,
    cta: str | None = None,
    experiment_group: str | None = None,
    log_path: Path = DEFAULT_LOG_PATH,
    poll_interval: int = 10,
    max_wait_seconds: int = 300,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute the full Reels publishing flow and log metadata."""
    if bool(video_url) == bool(video_file):
        raise PublishError("Berikan tepat salah satu: --video-url ATAU --video-file.")

    upload_mode = "resumable" if video_file else "url"
    video_path = Path(video_file).resolve() if video_file else None
    if video_path is not None and not dry_run and not video_path.exists():
        raise PublishError(f"File video lokal tidak ditemukan: {video_path}")

    config = get_api_config(require_credentials=not dry_run)
    normalized_type = reel_type.upper()
    normalized_strategy = graduation_strategy.upper()

    container_payload = _build_container_payload(
        caption=caption,
        reel_type=normalized_type,
        graduation_strategy=normalized_strategy,
        upload_mode=upload_mode,
        video_url=video_url,
        cover_url=cover_url,
        thumb_offset=thumb_offset,
        audio_id=audio_id,
        audio_name=audio_name,
        audio_volume=audio_volume,
        video_volume=video_volume,
        share_to_feed=share_to_feed,
        access_token="<REDACTED>" if dry_run else None,
    )

    if dry_run:
        return {
            "dry_run": True,
            "endpoint": f"{config['base_url']}/{config['ig_user_id'] or '<IG_USER_ID>'}/media",
            "upload_mode": upload_mode,
            "video_file": str(video_path) if video_path else None,
            "container_payload": container_payload,
        }

    container_data = create_reel_container(config, container_payload)
    container_id = str(container_data["id"])

    upload_response: dict[str, Any] | None = None
    if upload_mode == "resumable":
        upload_uri = container_data.get("uri")
        if not upload_uri:
            upload_uri = (
                f"https://rupload.facebook.com/ig-api-upload/"
                f"{config['api_version']}/{container_id}"
            )
        assert video_path is not None
        upload_response = upload_resumable_binary(
            upload_uri, video_path, config["access_token"]
        )

    final_status = wait_for_container(
        config,
        container_id,
        poll_interval=poll_interval,
        max_wait_seconds=max_wait_seconds,
    )
    media_id = publish_container(config, container_id)

    record: dict[str, Any] = {
        "media_id": media_id,
        "container_id": container_id,
        "reel_type": normalized_type,
        "graduation_strategy": normalized_strategy if normalized_type == "TRIAL" else None,
        "experiment_group": experiment_group,
        "caption": caption,
        "hook": _derive_hook(caption, hook),
        "cta": cta,
        "cover": {
            "cover_url": cover_url,
            "cover_text": cover_text,
            "thumb_offset": thumb_offset,
        },
        "audio_id": audio_id,
        "audio_name": audio_name if not audio_id else None,
        "upload_mode": upload_mode,
        "source_media": str(video_path) if video_path else video_url,
        "published_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_status": "PENDING_24H",
        "insights": None,
        "performance_score": None,
        "evaluated_at": None,
        "ab_result": None,
    }
    append_publish_log(log_path, record)

    return {
        "dry_run": False,
        "media_id": media_id,
        "container_id": container_id,
        "status": final_status,
        "upload_response": upload_response,
        "log_path": str(log_path),
        "record": record,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publikasikan Instagram Reels (REGULAR / TRIAL) via Graph API v27.0."
    )
    parser.add_argument(
        "--search-audio",
        action="store_true",
        help="Mode pencarian audio via GET /ig_audio tanpa mempublikasikan video.",
    )
    parser.add_argument(
        "--search-query",
        default=None,
        help="Kata kunci opsional untuk /ig_audio (kosong = trending audio).",
    )
    parser.add_argument(
        "--audio-type",
        default="music",
        choices=("music", "original_sound"),
        help="Tipe audio untuk /ig_audio (default: music).",
    )
    parser.add_argument(
        "--audio-limit",
        type=int,
        default=10,
        help="Jumlah hasil maksimal pencarian audio (default: 10).",
    )

    media_group = parser.add_mutually_exclusive_group()
    media_group.add_argument("--video-url", help="URL publik file video .mp4/.mov.")
    media_group.add_argument(
        "--video-file",
        help="Path lokal file video untuk Resumable Upload (rupload.facebook.com).",
    )

    parser.add_argument("--caption", default="", help="Caption lengkap Reels.")
    parser.add_argument(
        "--reel-type",
        choices=("REGULAR", "TRIAL"),
        default="REGULAR",
        help="Jenis publikasi Reels (default: REGULAR).",
    )
    parser.add_argument(
        "--graduation-strategy",
        choices=SUPPORTED_GRADUATION_STRATEGIES,
        default="MANUAL",
        help="Strategi kelulusan khusus mode TRIAL (default: MANUAL).",
    )
    parser.add_argument("--cover-url", default=None, help="URL publik gambar cover.")
    parser.add_argument("--cover-text", default=None, help="Teks yang tampil pada cover (untuk evaluasi copywriting).")
    parser.add_argument("--thumb-offset", type=int, default=None, help="Offset thumbnail dalam milidetik.")
    parser.add_argument("--audio-id", default=None, help="ID audio resmi dari endpoint /ig_audio (dikirim via audio_configuration).")
    parser.add_argument("--audio-volume", type=int, default=25, help="Volume musik /ig_audio (1-100, default: 25).")
    parser.add_argument("--video-volume", type=int, default=0, help="Volume audio asli video (0-100, default: 0).")
    parser.add_argument("--audio-name", default=None, help="Nama original audio jika sudah ter-embed di video.")
    parser.add_argument(
        "--no-share-to-feed",
        action="store_true",
        help="Jangan tampilkan Regular Reels di feed utama (hanya tab Reels).",
    )
    parser.add_argument("--hook", default=None, help="Teks hook eksplisit untuk metadata evaluasi.")
    parser.add_argument("--cta", default=None, help="Teks CTA eksplisit untuk metadata evaluasi.")
    parser.add_argument(
        "--experiment-group",
        default=None,
        help="ID grup A/B test (mis. 'hook-ab-2026-12-19') untuk perbandingan di ig-insights-analyzer.",
    )
    parser.add_argument(
        "--log-path",
        default=str(DEFAULT_LOG_PATH),
        help="Path file log pusat (default: workspace/content_logs.json).",
    )
    parser.add_argument("--poll-interval", type=int, default=10, help="Interval polling status (detik).")
    parser.add_argument("--max-wait", type=int, default=300, help="Batas tunggu polling status (detik).")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Cetak payload tanpa mengirim request ke Instagram Graph API.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.search_audio:
            config = get_api_config(require_credentials=True)
            tracks = search_audio(
                config,
                search_query=args.search_query,
                audio_type=args.audio_type,
                limit=args.audio_limit,
            )
            print(
                json.dumps(
                    {
                        "ok": True,
                        "action": "search_audio",
                        "query": args.search_query,
                        "count": len(tracks),
                        "data": tracks,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if not args.video_url and not args.video_file:
            parser.error("Diperlukan --video-url atau --video-file (kecuali menggunakan --search-audio).")

        result = publish_reel(
            video_url=args.video_url,
            video_file=args.video_file,
            caption=args.caption,
            reel_type=args.reel_type,
            graduation_strategy=args.graduation_strategy,
            cover_url=args.cover_url,
            cover_text=args.cover_text,
            thumb_offset=args.thumb_offset,
            audio_id=args.audio_id,
            audio_name=args.audio_name,
            audio_volume=args.audio_volume,
            video_volume=args.video_volume,
            share_to_feed=not args.no_share_to_feed,
            hook=args.hook,
            cta=args.cta,
            experiment_group=args.experiment_group,
            log_path=Path(args.log_path),
            poll_interval=args.poll_interval,
            max_wait_seconds=args.max_wait,
            dry_run=args.dry_run,
        )
    except PublishError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
