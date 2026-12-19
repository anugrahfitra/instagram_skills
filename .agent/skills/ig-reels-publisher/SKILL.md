---
name: ig-reels-publisher
description: >-
  Mempublikasikan Instagram Reels biasa (REGULAR) maupun Trial Reels (TRIAL dengan
  graduation_strategy MANUAL atau SS_PERFORMANCE) menggunakan Instagram Graph API v27.0.
  Mendukung pencarian lagu trending/berlisensi via endpoint /ig_audio untuk mendapatkan audio_id,
  fallback audio_name untuk audio yang sudah ter-embed, upload via video_url publik atau
  Resumable Upload (rupload.facebook.com) dari file lokal hasil gdrive-media-bridge, polling
  status container hingga FINISHED, dan pencatatan otomatis ke workspace/content_logs.json.
---

# ig-reels-publisher

Skill publikasi konten Instagram Reels menggunakan **Instagram Graph API (v27.0)**.

## Kapan Digunakan
- Saat siap mempublikasikan Reels reguler (`REGULAR`) atau eksperimen A/B test (`TRIAL`).
- Saat perlu mencari lagu trending atau berlisensi lewat endpoint `/ig_audio`.
- Setelah media siap dari `gdrive-media-bridge` (baik `local_path` untuk Resumable Upload maupun `public_url`).

> **Pengingat Alur Mandiri:** Sebelum menyusun `caption`, `hook`, `cta`, atau `cover_text` baru untuk dipublikasikan, baca terlebih dahulu `workspace/COPYWRITING_PLAYBOOK.md` sesuai aturan skill `ig-copywriting-evolver`.

## Script Utama
[publish_reels.py](./scripts/publish_reels.py)

### Fitur
1. **Mode Reels**:
   - `REGULAR`: Reels biasa yang tampil di profil & feed (opsional `--no-share-to-feed`).
   - `TRIAL`: Trial Reels dengan `trial_params={"graduation_strategy": "MANUAL" | "SS_PERFORMANCE"}`.
2. **Pemilihan Audio**:
   - `--search-audio`: Memanggil `GET /{version}/ig_audio` (parameter `search_query` opsional; jika dikosongkan mengembalikan lagu trending). Membutuhkan `LOGIN_MODE=FACEBOOK`.
   - `--audio-id`: Menyematkan lagu resmi dari hasil `/ig_audio` via parameter Graph API `v27.0` `audio_configuration` (atur level suara dengan `--audio-volume` dan `--video-volume`, default `25`/`0`).
   - `--audio-name`: Fallback untuk memberi nama original audio yang sudah ter-embed di file video.
3. **Dua Metode Upload Video**:
   - `--video-file`: *Resumable Upload* (`upload_type=resumable` -> binary POST ke `rupload.facebook.com`). Ideal untuk file hasil unduhan `gdrive-media-bridge`.
   - `--video-url`: Upload langsung dari URL publik (mis. Supabase / S3 / R2).
4. **Polling Status Container Otomatis**: Memantau `IN_PROGRESS` -> `FINISHED` sebelum memanggil `/{ig_user_id}/media_publish` (menolak error `ERROR` / `EXPIRED`).
5. **Pencatatan Log Pusat**: Setiap publikasi sukses disimpan secara atomik ke `workspace/content_logs.json` dengan status evaluasi awal `PENDING_24H` agar siap dievaluasi oleh `ig-insights-analyzer`.

## Konfigurasi Lingkungan (`.env`)
- `IG_ACCESS_TOKEN`
- `IG_USER_ID`
- `GRAPH_API_VERSION` (default: `v27.0`)
- `LOGIN_MODE` (`FACEBOOK` -> `https://graph.facebook.com`, `INSTAGRAM` -> `https://graph.instagram.com`)

## Contoh Penggunaan CLI

### 1. Cari lagu trending atau berdasarkan kata kunci via `/ig_audio`
```bash
# Trending audio
python3 .agent/skills/ig-reels-publisher/scripts/publish_reels.py \
  --search-audio \
  --audio-type music \
  --audio-limit 10

# Pencarian lagu spesifik (audio_type: music atau original_sound)
python3 .agent/skills/ig-reels-publisher/scripts/publish_reels.py \
  --search-audio \
  --search-query "upbeat lo-fi"
```

### 2. Publikasi Trial Reels via Resumable Upload (file lokal)
```bash
python3 .agent/skills/ig-reels-publisher/scripts/publish_reels.py \
  --video-file "workspace/tmp_media/reel_01.mp4" \
  --reel-type TRIAL \
  --graduation-strategy MANUAL \
  --experiment-group "hook-ab-2026-12-19" \
  --caption "3 kesalahan editing yang bikin retensi turun drastis..." \
  --hook "3 kesalahan editing yang bikin retensi turun drastis" \
  --cta "Simpan dulu biar tidak lupa saat edit!" \
  --cover-text "JANGAN EDIT BEGINI" \
  --audio-name "Original Audio - Studio Tips"
```

### 3. Publikasi Regular Reels via URL publik + lagu resmi (`/ig_audio`)
```bash
python3 .agent/skills/ig-reels-publisher/scripts/publish_reels.py \
  --video-url "https://cdn.example.com/reels/reel_02.mp4" \
  --cover-url "https://cdn.example.com/reels/cover_02.jpg" \
  --reel-type REGULAR \
  --audio-id "123456789012345" \
  --caption "Tutorial cepat automasi konten harian..."
```

### 4. Simulasi payload tanpa mengirim ke API (`--dry-run`)
```bash
python3 .agent/skills/ig-reels-publisher/scripts/publish_reels.py \
  --video-file "workspace/tmp_media/reel_01.mp4" \
  --reel-type TRIAL \
  --graduation-strategy SS_PERFORMANCE \
  --caption "Draft caption uji coba" \
  --dry-run
```

### 5. One-shot ABC Testing dari 1 Folder Google Drive (`publish_ab_folder.py`)
Membaca folder publik Google Drive (`<V>-reel.mp4`, `<V>-cover.png|jpg`, `caption.txt`), mengunggah aset ke Supabase Storage (`video_url` & `cover_url`), mempublikasikan semua varian sebagai `TRIAL` (`MANUAL`, `--audio-volume 25`), mencatat ke `workspace/content_logs.json`, dan membersihkan `workspace/tmp_media/` otomatis:
```bash
python3 .agent/skills/ig-reels-publisher/scripts/publish_ab_folder.py \
  --folder "https://drive.google.com/drive/folders/FOLDER_ID" \
  --audio-id "280004038406449" \
  --audio-volume 25 \
  --dry-run
```
*(Hapus `--dry-run` untuk benar-benar mengunggah dan mempublikasikan. Gunakan `--keep-tmp` jika ingin menyimpan salinan lokal.)*

## Skema Log `workspace/content_logs.json`
Setiap item yang tercatat memiliki struktur:
- `media_id`, `container_id`, `reel_type`, `graduation_strategy`, `experiment_group`
- `caption`, `hook`, `cta`, `cover` (`cover_url`, `cover_text`, `thumb_offset`)
- `audio_id`, `audio_name`, `upload_mode`, `source_media`
- `published_at` (ISO 8601 UTC)
- `evaluation_status` (`PENDING_24H` -> diperbarui menjadi `EVALUATED` oleh `ig-insights-analyzer`)
- `insights`, `performance_score`, `evaluated_at`, `ab_result`
