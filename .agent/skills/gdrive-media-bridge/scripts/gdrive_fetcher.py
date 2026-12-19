#!/usr/bin/env python3
"""Google Drive Media Bridge for Instagram Reels Automation.

Downloads video (.mp4/.mov) and cover image (.jpg/.png) assets safely from
Google Drive (handling large-file virus scan confirmation pages), verifies
that downloaded files are real media rather than HTML error pages, and either:
  - prepares them locally for Instagram Resumable Upload (rupload.facebook.com), or
  - uploads them to a public bucket (Supabase Storage or AWS S3 / Cloudflare R2).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import mimetypes
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import requests
from dotenv import load_dotenv

try:
    import gdown  # type: ignore
except ImportError:  # pragma: no cover - optional fallback handled cleanly
    gdown = None


GDRIVE_ID_PATTERNS = (
    re.compile(r"/file/d/([a-zA-Z0-9_-]{10,})"),
    re.compile(r"/d/([a-zA-Z0-9_-]{10,})"),
    re.compile(r"[?&]id=([a-zA-Z0-9_-]{10,})"),
    re.compile(r"^[a-zA-Z0-9_-]{15,}$"),
)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}

VALID_VIDEO_EXTS = {".mp4", ".mov", ".m4v"}
VALID_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
CHUNK_SIZE = 1024 * 1024  # 1 MiB


class MediaBridgeError(RuntimeError):
    """Raised when downloading, validating, or uploading media fails."""


def extract_file_id(source: str) -> str:
    """Extract a Google Drive file ID from a URL or validate a raw file ID."""
    candidate = source.strip()
    if not candidate:
        raise MediaBridgeError("URL atau File ID Google Drive tidak boleh kosong.")

    for pattern in GDRIVE_ID_PATTERNS:
        match = pattern.search(candidate)
        if match:
            return match.group(1) if match.groups() else match.group(0)

    parsed = urlparse(candidate)
    qs = parse_qs(parsed.query)
    if "id" in qs and qs["id"]:
        return qs["id"][0]

    raise MediaBridgeError(
        f"Tidak dapat mengekstrak Google Drive File ID dari input: {source!r}"
    )


def _sniff_media_signature(path: Path) -> tuple[str | None, str | None, str | None]:
    """Inspect file magic bytes. Returns (media_kind, mime_type, canonical_ext)."""
    with path.open("rb") as fh:
        header = fh.read(512)

    if not header:
        raise MediaBridgeError(f"File hasil unduhan kosong: {path}")

    # Reject HTML confirmation or error pages masquerading as media.
    head_text = header.lstrip().lower()
    if (
        head_text.startswith(b"<!doctype html")
        or head_text.startswith(b"<html")
        or b"<title>google drive" in head_text
        or b"virus scan warning" in head_text
    ):
        return ("html", "text/html", ".html")

    # JPEG: FF D8 FF
    if header.startswith(b"\xff\xd8\xff"):
        return ("image", "image/jpeg", ".jpg")

    # PNG: 89 50 4E 47 0D 0A 1A 0A
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image", "image/png", ".png")

    # ISO Base Media File Format (MP4/MOV/M4V): 'ftyp' at bytes 4..8
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand == b"qt  ":
            return ("video", "video/quicktime", ".mov")
        return ("video", "video/mp4", ".mp4")

    return (None, None, None)


def _validate_media_file(path: Path, expected_kind: str = "auto") -> tuple[str, str, Path]:
    """Verify downloaded media file integrity and ensure appropriate extension."""
    if not path.exists() or path.stat().st_size == 0:
        raise MediaBridgeError(f"File media tidak ditemukan atau kosong: {path}")

    media_kind, mime_type, canonical_ext = _sniff_media_signature(path)
    if media_kind == "html":
        raise MediaBridgeError(
            "File Google Drive terdeteksi sebagai halaman HTML (bukan video/gambar). "
            "Pastikan izin berbagi diatur ke 'Anyone with the link can view' dan kuota "
            "unduhan file tidak sedang dibatasi."
        )

    if media_kind is None or mime_type is None or canonical_ext is None:
        guessed_mime, _ = mimetypes.guess_type(str(path))
        ext = path.suffix.lower()
        if ext in VALID_VIDEO_EXTS:
            media_kind, mime_type, canonical_ext = "video", guessed_mime or "video/mp4", ext
        elif ext in VALID_IMAGE_EXTS:
            media_kind, mime_type, canonical_ext = "image", guessed_mime or "image/jpeg", ext
        else:
            raise MediaBridgeError(
                f"Format file tidak dikenali atau korup: {path.name} "
                f"(size={path.stat().st_size} bytes)."
            )

    if expected_kind != "auto" and media_kind != expected_kind:
        raise MediaBridgeError(
            f"Jenis media tidak sesuai: diharapkan '{expected_kind}', "
            f"tetapi terdeteksi '{media_kind}' ({mime_type})."
        )

    # Rename file if extension does not match detected media signature.
    if path.suffix.lower() not in (VALID_VIDEO_EXTS | VALID_IMAGE_EXTS):
        target = path.with_suffix(canonical_ext)
        path.rename(target)
        path = target

    return media_kind, mime_type, path


def _parse_content_disposition_filename(header_value: str | None) -> str | None:
    if not header_value:
        return None
    utf8_match = re.search(r"filename\*=UTF-8''([^;]+)", header_value, re.IGNORECASE)
    if utf8_match:
        return Path(unquote(utf8_match.group(1).strip('"'))).name
    std_match = re.search(r'filename="?([^";]+)"?', header_value, re.IGNORECASE)
    if std_match:
        return Path(std_match.group(1)).name
    return None


def _extract_confirm_params(html_body: str) -> dict[str, str]:
    """Parse modern Google Drive virus-scan confirmation form fields."""
    params: dict[str, str] = {}
    form_match = re.search(
        r'<form[^>]+id=["\']download-form["\'][^>]*>(.*?)</form>',
        html_body,
        re.IGNORECASE | re.DOTALL,
    )
    scope = form_match.group(1) if form_match else html_body

    for inp in re.finditer(r"<input[^>]+>", scope, re.IGNORECASE):
        tag = inp.group(0)
        name_m = re.search(r'name=["\']([^"\']+)["\']', tag, re.IGNORECASE)
        val_m = re.search(r'value=["\']([^"\']*)["\']', tag, re.IGNORECASE)
        if name_m and val_m:
            params[name_m.group(1)] = html.unescape(val_m.group(1))

    if "confirm" not in params:
        confirm_m = re.search(r"confirm=([0-9A-Za-z_-]+)", html_body)
        if confirm_m:
            params["confirm"] = confirm_m.group(1)

    return params


def _extract_form_action(html_body: str) -> str | None:
    match = re.search(
        r'<form[^>]+id=["\']download-form["\'][^>]+action=["\']([^"\']+)["\']',
        html_body,
        re.IGNORECASE,
    )
    return html.unescape(match.group(1)) if match else None


def _download_with_requests(
    file_id: str, output_dir: Path, filename: str | None = None, timeout: int = 120
) -> Path:
    """Download a file from Google Drive using requests with confirmation handling."""
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)

    base_url = "https://drive.google.com/uc"
    params: dict[str, str] = {"export": "download", "id": file_id}

    response = session.get(base_url, params=params, stream=True, timeout=timeout)
    response.raise_for_status()

    # Check legacy cookie token (`download_warning*`).
    cookie_token = None
    for key, value in response.cookies.items():
        if key.startswith("download_warning"):
            cookie_token = value
            break

    content_type = (response.headers.get("Content-Type") or "").lower()
    if "text/html" in content_type or cookie_token:
        if cookie_token:
            response.close()
            params["confirm"] = cookie_token
            response = session.get(base_url, params=params, stream=True, timeout=timeout)
            response.raise_for_status()
        else:
            body_text = response.text
            response.close()
            action_url = _extract_form_action(body_text) or "https://drive.usercontent.google.com/download"
            form_params = _extract_confirm_params(body_text)
            form_params.setdefault("id", file_id)
            form_params.setdefault("export", "download")
            form_params.setdefault("confirm", "t")
            response = session.get(
                action_url, params=form_params, stream=True, timeout=timeout
            )
            response.raise_for_status()

    final_ct = (response.headers.get("Content-Type") or "").lower()
    if "text/html" in final_ct:
        snippet = response.text[:300].replace("\n", " ")
        response.close()
        raise MediaBridgeError(
            "Google Drive masih mengembalikan halaman HTML setelah konfirmasi "
            f"virus scan. Cuplikan respons: {snippet}"
        )

    remote_name = _parse_content_disposition_filename(
        response.headers.get("Content-Disposition")
    )
    resolved_name = filename or remote_name or f"gdrive_{file_id}"
    target_path = output_dir / resolved_name

    temp_path = target_path.with_suffix(target_path.suffix + f".{uuid.uuid4().hex[:8]}.part")
    try:
        with temp_path.open("wb") as fh:
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                if chunk:
                    fh.write(chunk)
        temp_path.replace(target_path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise
    finally:
        response.close()

    return target_path


def _download_with_gdown(file_id: str, output_dir: Path, filename: str | None = None) -> Path:
    """Download a file from Google Drive using gdown."""
    if gdown is None:
        raise MediaBridgeError("Library 'gdown' belum terinstal.")

    url = f"https://drive.google.com/uc?id={file_id}"
    output_arg = str(output_dir / filename) if filename else str(output_dir) + os.sep
    downloaded = gdown.download(url=url, output=output_arg, quiet=True, fuzzy=True)
    if not downloaded:
        raise MediaBridgeError("gdown gagal mengunduh file (hasil kosong).")

    path = Path(downloaded)
    if not path.exists():
        raise MediaBridgeError(f"Path hasil unduhan gdown tidak ditemukan: {path}")
    return path


def download_from_gdrive(
    source: str,
    output_dir: str | Path,
    *,
    filename: str | None = None,
    media_kind: str = "auto",
    engine: str = "auto",
    timeout: int = 120,
) -> tuple[str, Path, str, str, str]:
    """Download and validate a media file from Google Drive.

    Returns (file_id, local_path, media_kind, mime_type, engine_used).
    """
    file_id = extract_file_id(source)
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    engines_to_try: list[str]
    if engine == "auto":
        engines_to_try = ["gdown", "requests"] if gdown is not None else ["requests"]
    else:
        engines_to_try = [engine]

    for eng in engines_to_try:
        raw_path: Path | None = None
        try:
            if eng == "gdown":
                raw_path = _download_with_gdown(file_id, out_dir, filename=filename)
            elif eng == "requests":
                raw_path = _download_with_requests(
                    file_id, out_dir, filename=filename, timeout=timeout
                )
            else:
                raise MediaBridgeError(f"Engine tidak didukung: {eng}")

            detected_kind, mime_type, validated_path = _validate_media_file(
                raw_path, expected_kind=media_kind
            )
            return file_id, validated_path, detected_kind, mime_type, eng
        except Exception as exc:
            errors.append(f"[{eng}] {exc}")
            # Remove corrupted/invalid HTML files left behind by a failed attempt.
            if raw_path and raw_path.exists():
                try:
                    raw_path.unlink()
                except OSError:
                    pass

    raise MediaBridgeError(
        "Gagal mengunduh file dari Google Drive. Detail: " + " | ".join(errors)
    )


def _compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def upload_to_supabase(path: Path, mime_type: str, object_prefix: str = "reels") -> str:
    """Upload a local media file to Supabase Storage and return its public URL."""
    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_KEY", "")
    bucket = os.getenv("SUPABASE_BUCKET", "")

    missing = [
        name
        for name, val in (
            ("SUPABASE_URL", supabase_url),
            ("SUPABASE_SERVICE_KEY", service_key),
            ("SUPABASE_BUCKET", bucket),
        )
        if not val
    ]
    if missing:
        raise MediaBridgeError(
            "Variabel environment Supabase belum lengkap: " + ", ".join(missing)
        )

    object_key = f"{object_prefix.strip('/')}/{uuid.uuid4().hex}_{path.name}"
    upload_url = f"{supabase_url}/storage/v1/object/{bucket}/{object_key}"
    headers = {
        "Authorization": f"Bearer {service_key}",
        "apikey": service_key,
        "Content-Type": mime_type,
        "x-upsert": "true",
    }

    with path.open("rb") as fh:
        resp = requests.post(upload_url, headers=headers, data=fh, timeout=300)
    if resp.status_code >= 300:
        raise MediaBridgeError(
            f"Upload Supabase gagal ({resp.status_code}): {resp.text[:300]}"
        )

    return f"{supabase_url}/storage/v1/object/public/{bucket}/{object_key}"


def upload_to_s3(path: Path, mime_type: str, object_prefix: str = "reels") -> str:
    """Upload a local media file to AWS S3 or Cloudflare R2 and return its public URL."""
    try:
        import boto3  # type: ignore
    except ImportError as exc:
        raise MediaBridgeError(
            "Mode 's3' membutuhkan library 'boto3'. Instal dengan: pip install boto3"
        ) from exc

    bucket = os.getenv("S3_BUCKET", "")
    region = os.getenv("S3_REGION", "auto")
    endpoint_url = os.getenv("S3_ENDPOINT_URL") or None
    access_key = os.getenv("S3_ACCESS_KEY_ID", "")
    secret_key = os.getenv("S3_SECRET_ACCESS_KEY", "")
    public_base = os.getenv("S3_PUBLIC_BASE_URL", "").rstrip("/")

    missing = [
        name
        for name, val in (
            ("S3_BUCKET", bucket),
            ("S3_ACCESS_KEY_ID", access_key),
            ("S3_SECRET_ACCESS_KEY", secret_key),
        )
        if not val
    ]
    if missing:
        raise MediaBridgeError(
            "Variabel environment S3/R2 belum lengkap: " + ", ".join(missing)
        )

    client = boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )
    object_key = f"{object_prefix.strip('/')}/{uuid.uuid4().hex}_{path.name}"
    client.upload_file(
        str(path),
        bucket,
        object_key,
        ExtraArgs={"ContentType": mime_type},
    )

    if public_base:
        return f"{public_base}/{object_key}"
    if endpoint_url:
        return f"{endpoint_url.rstrip('/')}/{bucket}/{object_key}"
    return f"https://{bucket}.s3.{region}.amazonaws.com/{object_key}"


def prepare_media(
    source: str,
    *,
    mode: str = "resumable",
    media_kind: str = "auto",
    output_dir: str | Path | None = None,
    filename: str | None = None,
    engine: str = "auto",
    object_prefix: str = "reels",
    cleanup: bool = False,
    timeout: int = 120,
) -> dict[str, Any]:
    """End-to-end helper: fetch from Google Drive, validate, and optionally upload."""
    tmp_dir = Path(output_dir or os.getenv("MEDIA_TMP_DIR", "workspace/tmp_media"))
    file_id, local_path, detected_kind, mime_type, engine_used = download_from_gdrive(
        source,
        tmp_dir,
        filename=filename,
        media_kind=media_kind,
        engine=engine,
        timeout=timeout,
    )

    file_size = local_path.stat().st_size
    sha256 = _compute_sha256(local_path)
    public_url: str | None = None

    if mode == "supabase":
        public_url = upload_to_supabase(local_path, mime_type, object_prefix=object_prefix)
    elif mode == "s3":
        public_url = upload_to_s3(local_path, mime_type, object_prefix=object_prefix)
    elif mode in {"resumable", "local"}:
        public_url = None
    else:
        raise MediaBridgeError(f"Mode tidak dikenal: {mode}")

    cleaned_up = False
    if cleanup and public_url is not None and local_path.exists():
        local_path.unlink()
        cleaned_up = True

    return {
        "file_id": file_id,
        "mode": mode,
        "engine": engine_used,
        "media_kind": detected_kind,
        "mime_type": mime_type,
        "local_path": None if cleaned_up else str(local_path.resolve()),
        "file_size": file_size,
        "sha256": sha256,
        "public_url": public_url,
        "cleaned_up": cleaned_up,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Unduh dan siapkan media dari Google Drive untuk Instagram Graph API."
    )
    parser.add_argument(
        "--source",
        required=True,
        help="URL Google Drive atau File ID mentah.",
    )
    parser.add_argument(
        "--mode",
        choices=("resumable", "local", "supabase", "s3"),
        default="resumable",
        help="Tujuan penyiapan media (default: resumable).",
    )
    parser.add_argument(
        "--media-kind",
        choices=("auto", "video", "image"),
        default="auto",
        help="Validasi tipe media yang diharapkan (default: auto).",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Direktori penyimpanan sementara lokal (default: MEDIA_TMP_DIR atau workspace/tmp_media).",
    )
    parser.add_argument(
        "--filename",
        default=None,
        help="Nama file output opsional.",
    )
    parser.add_argument(
        "--engine",
        choices=("auto", "gdown", "requests"),
        default="auto",
        help="Engine unduhan Google Drive (default: auto -> gdown lalu fallback requests).",
    )
    parser.add_argument(
        "--object-prefix",
        default="reels",
        help="Prefix path pada bucket saat mode supabase/s3 (default: reels).",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Hapus file lokal sementara setelah berhasil diunggah ke public bucket.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="Timeout request HTTP dalam detik (default: 120).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        result = prepare_media(
            args.source,
            mode=args.mode,
            media_kind=args.media_kind,
            output_dir=args.output_dir,
            filename=args.filename,
            engine=args.engine,
            object_prefix=args.object_prefix,
            cleanup=args.cleanup,
            timeout=args.timeout,
        )
    except MediaBridgeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
