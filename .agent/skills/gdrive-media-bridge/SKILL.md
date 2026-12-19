---
name: gdrive-media-bridge
description: >-
  Mengunduh file video (.mp4/.mov) dan gambar cover (.jpg/.png) dari link atau File ID
  Google Drive secara aman (termasuk menangani halaman konfirmasi virus scan untuk file besar),
  memvalidasi agar bukan halaman HTML rusak, lalu menyiapkannya untuk metode Resumable Upload
  Instagram Graph API (rupload.facebook.com) atau mengunggahnya ke public bucket (Supabase
  Storage / S3 / Cloudflare R2). Gunakan skill ini setiap kali perlu mengambil aset media dari
  Google Drive sebelum mempublikasikan Reels.
---

# gdrive-media-bridge

Skill jembatan media antara **Google Drive** dan **Instagram Graph API** (`ig-reels-publisher`).

## Kapan Digunakan
- Saat menerima link Google Drive (format `/file/d/<ID>/view`, `?id=<ID>`, `uc?export=download&id=<ID>`, atau File ID mentah) untuk video `.mp4` atau gambar cover `.jpg`/`.png`.
- Sebelum memanggil `ig-reels-publisher` baik dalam mode **Resumable Upload** (file lokal) maupun **Public URL** (bucket Supabase / S3 / Cloudflare R2).

## Script Utama
[gdrive_fetcher.py](./scripts/gdrive_fetcher.py)

### Fitur
1. **Ekstraksi File ID otomatis** dari berbagai format URL Google Drive atau input File ID langsung.
2. **Penanganan konfirmasi *virus scan* file besar**:
   - Strategi utama menggunakan `gdown` (jika terinstal).
   - Fallback otomatis menggunakan `requests.Session` yang menangani cookie `download_warning*` sekaligus form HTML konfirmasi `drive.usercontent.google.com` (`confirm`, `uuid`).
3. **Validasi integritas media**: Memeriksa *magic bytes* file (MP4/MOV `ftyp`, JPEG, PNG) dan menolak file HTML korup.
4. **Dua jalur penyiapan upload**:
   - `resumable` / `local`: Menyimpan file di `workspace/tmp_media/` dan mengembalikan JSON berisi path absolut, `file_size`, `mime_type`, dan `sha256` yang siap dipakai oleh `rupload.facebook.com`.
   - `supabase` atau `s3`: Mengunggah file sementara ke public bucket menggunakan variabel `.env` dan mengembalikan `public_url` (opsional `--cleanup` untuk menghapus file lokal setelah terunggah).

## Konfigurasi Lingkungan (`.env`)
- `MEDIA_TMP_DIR` (opsional, default: `workspace/tmp_media`)
- Untuk mode `supabase`:
  - `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_BUCKET`
- Untuk mode `s3` (AWS S3 / Cloudflare R2, membutuhkan `boto3`):
  - `S3_BUCKET`, `S3_REGION`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_PUBLIC_BASE_URL`

## Contoh Penggunaan CLI

### 1. Siapkan video untuk Resumable Upload (disarankan untuk Reels)
```bash
python3 .agent/skills/gdrive-media-bridge/scripts/gdrive_fetcher.py \
  --source "https://drive.google.com/file/d/FILE_ID/view?usp=sharing" \
  --media-kind video \
  --mode resumable
```

### 2. Unduh gambar cover & unggah ke Supabase public bucket
```bash
python3 .agent/skills/gdrive-media-bridge/scripts/gdrive_fetcher.py \
  --source "FILE_ID_COVER" \
  --media-kind image \
  --mode supabase \
  --cleanup
```

### 3. Paksa fallback `requests` tanpa `gdown` dan simpan ke S3/R2
```bash
python3 .agent/skills/gdrive-media-bridge/scripts/gdrive_fetcher.py \
  --source "https://drive.google.com/open?id=FILE_ID" \
  --engine requests \
  --mode s3 \
  --cleanup
```

## Output JSON
Script mencetak JSON terstruktur ke `stdout`:
```json
{
  "file_id": "1AbCdEf...",
  "mode": "resumable",
  "engine": "gdown",
  "media_kind": "video",
  "mime_type": "video/mp4",
  "local_path": "/abs/path/workspace/tmp_media/reel_1AbCdEf.mp4",
  "file_size": 12485760,
  "sha256": "...",
  "public_url": null
}
```

## Integrasi dengan `ig-reels-publisher`
- Jika menggunakan `mode=resumable`, teruskan `local_path` ke `--video-file` pada `publish_reels.py`.
- Jika menggunakan `mode=supabase` atau `mode=s3`, teruskan `public_url` ke `--video-url` atau `--cover-url` pada `publish_reels.py`.
- Setelah publikasi selesai, bersihkan file lokal sementara di `workspace/tmp_media/` bila tidak lagi diperlukan.

## Penanganan Error Umum
- **"File Google Drive terdeteksi sebagai halaman HTML"**: Pastikan sharing permission file diatur ke *Anyone with the link can view*, atau file tidak melebihi kuota unduhan harian Google Drive.
- **`boto3` tidak ditemukan**: Jalankan `pip install boto3` hanya jika menggunakan `--mode s3`.
