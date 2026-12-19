#!/usr/bin/env python3
"""One-shot Google Drive Folder Runner for Instagram Reels A/B/C Testing.

Reads a public Google Drive folder (via embeddedfolderview), matches variant
assets (`<V>-reel.mp4`, `<V>-cover.png|jpg`, optional `<V>-caption.txt` or
shared `caption.txt`), downloads & uploads media to Supabase Storage, publishes
each variant via `ig-reels-publisher` (default: TRIAL / MANUAL / audio_volume=25),
and cleans up local temporary files unless `--keep-tmp` is passed.
"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

SKILLS_ROOT = Path(__file__).resolve().parents[2]
GDRIVE_SCRIPT = SKILLS_ROOT / "gdrive-media-bridge" / "scripts" / "gdrive_fetcher.py"
PUBLISH_SCRIPT = Path(__file__).resolve().parent / "publish_reels.py"

FOLDER_ID_PATTERNS = (
    re.compile(r"/folders/([a-zA-Z0-9_-]{10,})"),
    re.compile(r"[?&]id=([a-zA-Z0-9_-]{10,})"),
    re.compile(r"^[a-zA-Z0-9_-]{15,}$"),
)

VARIANT_VIDEO_RE = re.compile(r"^([A-Za-z0-9]+)-reel\.(mp4|mov)$", re.IGNORECASE)
VARIANT_COVER_RE = re.compile(r"^([A-Za-z0-9]+)-cover\.(png|jpg|jpeg)$", re.IGNORECASE)
VARIANT_CAPTION_RE = re.compile(r"^([A-Za-z0-9]+)-caption\.txt$", re.IGNORECASE)


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Tidak dapat memuat modul: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def extract_folder_id(source: str) -> str:
    candidate = source.strip()
    for pattern in FOLDER_ID_PATTERNS:
        match = pattern.search(candidate)
        if match:
            return match.group(1) if match.groups() else match.group(0)
    raise RuntimeError(f"Tidak dapat mengekstrak Google Drive Folder ID dari: {source!r}")


def list_drive_folder(folder_id: str, timeout: int = 20) -> tuple[str, list[dict[str, str]]]:
    """Return (folder_title, [{id, name}, ...]) from a public Drive folder."""
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    resp.raise_for_status()
    text = resp.text

    title_match = re.search(r"<title>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    folder_title = html.unescape(title_match.group(1)).strip() if title_match else folder_id

    if "sign-in" in folder_title.lower() or "accounts.google.com" in resp.url:
        raise RuntimeError(
            "Folder Google Drive masih privat. Ubah akses ke 'Anyone with the link (Viewer)'."
        )

    entries = re.findall(
        r'id="entry-([^"]+)".*?<div class="flip-entry-title">([^<]+)</div>',
        text,
        re.DOTALL,
    )
    items = [{"id": fid, "name": html.unescape(name).strip()} for fid, name in entries]
    return folder_title, items


def download_text_file(file_id: str, timeout: int = 20) -> str:
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.text.strip()


def group_variant_assets(items: list[dict[str, str]]) -> tuple[dict[str, dict[str, Any]], dict[str, str] | None]:
    variants: dict[str, dict[str, Any]] = {}
    shared_caption: dict[str, str] | None = None

    for item in items:
        name = item["name"]
        lower = name.lower()
        if lower == "caption.txt":
            shared_caption = item
            continue

        vm = VARIANT_VIDEO_RE.match(name)
        if vm:
            key = vm.group(1).upper()
            variants.setdefault(key, {})["video"] = item
            continue

        cm = VARIANT_COVER_RE.match(name)
        if cm:
            key = cm.group(1).upper()
            variants.setdefault(key, {})["cover"] = item
            continue

        tm = VARIANT_CAPTION_RE.match(name)
        if tm:
            key = tm.group(1).upper()
            variants.setdefault(key, {})["caption_file"] = item

    return dict(sorted(variants.items())), shared_caption


def _derive_hook_and_cta(caption: str) -> tuple[str, str | None]:
    lines = [ln.strip() for ln in caption.splitlines() if ln.strip()]
    hook = lines[0] if lines else ""
    cta = None
    for ln in reversed(lines):
        if not ln.startswith("#") and any(
            k in ln.lower() for k in ("simpan", "follow", "bagikan", "komen", "cek")
        ):
            cta = ln
            break
    return hook, cta


def run_ab_folder(
    *,
    folder: str,
    experiment_group: str | None = None,
    reel_type: str = "TRIAL",
    graduation_strategy: str = "MANUAL",
    audio_id: str | None = None,
    audio_name: str | None = None,
    audio_volume: int = 25,
    video_volume: int = 0,
    cover_texts: dict[str, str] | None = None,
    tmp_dir: Path = Path("workspace/tmp_media"),
    log_path: Path = Path("workspace/content_logs.json"),
    keep_tmp: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    gd = _load_module("gdrive_fetcher", GDRIVE_SCRIPT)
    pub = _load_module("publish_reels", PUBLISH_SCRIPT)

    folder_id = extract_folder_id(folder)
    folder_title, items = list_drive_folder(folder_id)
    group_name = experiment_group or folder_title

    variants, shared_caption_item = group_variant_assets(items)
    if not variants:
        raise RuntimeError(
            "Tidak ditemukan file varian (<V>-reel.mp4) di dalam folder Google Drive."
        )

    shared_caption_text = (
        download_text_file(shared_caption_item["id"]) if shared_caption_item else ""
    )

    cover_texts_norm = {k.upper(): v for k, v in (cover_texts or {}).items()}
    results: list[dict[str, Any]] = []
    downloaded_paths: list[Path] = []

    for var_key, assets in variants.items():
        video_item = assets.get("video")
        if not video_item:
            results.append({"variant": var_key, "skipped": True, "reason": "video tidak ditemukan"})
            continue

        cover_item = assets.get("cover")
        cap_item = assets.get("caption_file")
        caption = download_text_file(cap_item["id"]) if cap_item else shared_caption_text
        hook, cta = _derive_hook_and_cta(caption)
        cover_text = cover_texts_norm.get(var_key)

        if dry_run:
            results.append(
                {
                    "variant": var_key,
                    "dry_run": True,
                    "experiment_group": group_name,
                    "video_file": video_item,
                    "cover_file": cover_item,
                    "cover_text": cover_text,
                    "reel_type": reel_type,
                    "graduation_strategy": graduation_strategy if reel_type == "TRIAL" else None,
                    "audio_id": audio_id,
                    "audio_name": audio_name if not audio_id else None,
                    "audio_volume": audio_volume,
                    "video_volume": video_volume,
                    "hook": hook,
                    "cta": cta,
                    "caption_preview": caption[:120],
                }
            )
            continue

        # Download & upload video to Supabase Storage for reliable video_url ingestion.
        _, v_local, _, v_mime, _ = gd.download_from_gdrive(
            video_item["id"],
            tmp_dir,
            filename=video_item["name"],
            media_kind="video",
        )
        downloaded_paths.append(v_local)
        video_url = gd.upload_to_supabase(v_local, v_mime, object_prefix=group_name)

        cover_url = None
        if cover_item:
            _, c_local, _, c_mime, _ = gd.download_from_gdrive(
                cover_item["id"],
                tmp_dir,
                filename=cover_item["name"],
                media_kind="image",
            )
            downloaded_paths.append(c_local)
            cover_url = gd.upload_to_supabase(c_local, c_mime, object_prefix=group_name)

        pub_res = pub.publish_reel(
            video_url=video_url,
            cover_url=cover_url,
            cover_text=cover_text,
            caption=caption,
            hook=hook,
            cta=cta,
            reel_type=reel_type,
            graduation_strategy=graduation_strategy,
            audio_id=audio_id,
            audio_name=audio_name,
            audio_volume=audio_volume,
            video_volume=video_volume,
            experiment_group=group_name,
            log_path=log_path,
            dry_run=False,
        )
        results.append(
            {
                "variant": var_key,
                "media_id": pub_res["media_id"],
                "container_id": pub_res["container_id"],
                "video_url": video_url,
                "cover_url": cover_url,
            }
        )

    cleaned = 0
    if not dry_run and not keep_tmp:
        for p in downloaded_paths:
            if p.exists():
                p.unlink()
                cleaned += 1

    return {
        "ok": True,
        "folder_id": folder_id,
        "folder_title": folder_title,
        "experiment_group": group_name,
        "variant_count": len(variants),
        "cleaned_local_files": cleaned,
        "results": results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publikasikan batch A/B/C Trial Reels dari 1 folder Google Drive."
    )
    parser.add_argument("--folder", required=True, help="URL atau ID folder Google Drive.")
    parser.add_argument("--experiment-group", default=None, help="Nama grup eksperimen (default: nama folder Drive).")
    parser.add_argument("--reel-type", choices=("TRIAL", "REGULAR"), default="TRIAL")
    parser.add_argument("--graduation-strategy", choices=("MANUAL", "SS_PERFORMANCE"), default="MANUAL")
    parser.add_argument("--audio-id", default=None, help="ID audio dari /ig_audio (dikirim via audio_configuration).")
    parser.add_argument("--audio-name", default=None, help="Nama original audio jika sudah ter-embed di video.")
    parser.add_argument("--audio-volume", type=int, default=25, help="Volume musik /ig_audio (1-100, default: 25).")
    parser.add_argument("--video-volume", type=int, default=0, help="Volume audio asli video (0-100, default: 0).")
    parser.add_argument(
        "--cover-texts",
        default=None,
        help="JSON opsional berisi mapping teks cover, mis. '{\"A\":\"...\",\"B\":\"...\"}'.",
    )
    parser.add_argument("--tmp-dir", default="workspace/tmp_media")
    parser.add_argument("--log-path", default="workspace/content_logs.json")
    parser.add_argument("--keep-tmp", action="store_true", help="Jangan hapus file unduhan lokal setelah publish.")
    parser.add_argument("--dry-run", action="store_true", help="Preview varian & payload tanpa upload/publish.")
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    cover_texts = json.loads(args.cover_texts) if args.cover_texts else None
    try:
        output = run_ab_folder(
            folder=args.folder,
            experiment_group=args.experiment_group,
            reel_type=args.reel_type,
            graduation_strategy=args.graduation_strategy,
            audio_id=args.audio_id,
            audio_name=args.audio_name,
            audio_volume=args.audio_volume,
            video_volume=args.video_volume,
            cover_texts=cover_texts,
            tmp_dir=Path(args.tmp_dir),
            log_path=Path(args.log_path),
            keep_tmp=args.keep_tmp,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
