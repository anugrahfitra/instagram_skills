---
name: ig-insights-analyzer
description: >-
  Menarik metrik performa Instagram Reels (plays, reach, likes, comments, shares, saved)
  dari endpoint /{media-id}/insights Instagram Graph API v27.0 untuk konten di
  workspace/content_logs.json yang berumur minimal 24 jam, menghitung skor performa berbobot
  (shares*3 + saved*2 + comments*1.5 + plays*0.05), menentukan pemenang A/B test Trial Reels
  dan konten harian, lalu memperbarui statusnya di content_logs.json.
---

# ig-insights-analyzer

Skill evaluasi performa harian dan A/B testing untuk konten Instagram Reels.

## Kapan Digunakan
- Saat melakukan evaluasi rutin harian terhadap konten yang sudah berumur minimal **24 jam**.
- Saat membandingkan varian A/B test **Trial Reels** yang memiliki `experiment_group` sama.
- **Tindak Lanjut Wajib:** Setiap kali skill ini selesai berjalan dengan hasil evaluasi baru, segera jalankan alur **self-improving loop** pada skill `ig-copywriting-evolver` untuk memperbarui `workspace/COPYWRITING_PLAYBOOK.md`.

## Script Utama
[analyze_insights.py](./scripts/analyze_insights.py)

### Fitur
1. **Seleksi Konten Eligible**: Membaca `workspace/content_logs.json` dan menyaring konten dengan umur >= 24 jam (dapat diubah via `--min-age-hours`) yang berstatus belum dievaluasi (atau seluruh konten jika `--force-refresh`).
2. **Pengambilan Metrik API**: Memanggil `GET /{media-id}/insights?metric=views,reach,likes,comments,shares,saved` (standar Graph API `v27.0` yang menggantikan `plays` dengan `views`), lalu memetakan `views` ke field `plays` agar rumus skor tetap konsisten. Jika dijalankan pada versi Graph API lama yang menolak `views`, script otomatis melakukan fallback ke `plays`.
3. **Skor Performa Berbobot**:
   ```text
   performance_score = (shares * 3) + (saved * 2) + (comments * 1.5) + (plays * 0.05)
   ```
4. **Perbandingan A/B Test & Peringkat**:
   - Menyusun peringkat seluruh konten yang dievaluasi dari skor tertinggi ke terendah.
   - Mengelompokkan eksperimen berdasarkan `experiment_group` (khususnya perbandingan antar varian **Trial Reels**) dan menentukan `WINNER`, `LOSER`, atau `TIE` beserta selisih skor (`score_diff`) dan rasio (`score_ratio`).
   - Membandingkan rata-rata skor antara `TRIAL` dan `REGULAR` bila keduanya tersedia.
5. **Pembaruan Log Atomik**: Menyimpan `insights`, `performance_score`, `evaluated_at`, `evaluation_status` (`EVALUATED`), dan `ab_result` kembali ke `workspace/content_logs.json`.

## Contoh Penggunaan CLI

### 1. Evaluasi standar (umur >= 24 jam)
```bash
python3 .agent/skills/ig-insights-analyzer/scripts/analyze_insights.py
```

### 2. Evaluasi ulang semua konten & simpan laporan JSON
```bash
python3 .agent/skills/ig-insights-analyzer/scripts/analyze_insights.py \
  --force-refresh \
  --output workspace/latest_insights_report.json
```

### 3. Simulasi tanpa memodifikasi `workspace/content_logs.json`
```bash
python3 .agent/skills/ig-insights-analyzer/scripts/analyze_insights.py --dry-run
```

## Format Output JSON
Menghasilkan ringkasan terstruktur berisi:
- `evaluated_count`, `skipped_count`, `failed_count`
- `ranking`: daftar konten terurut berdasarkan `performance_score` (desc)
- `top_performer` & `lowest_performer`
- `ab_tests`: pemenang dan selisih skor per `experiment_group`
- `type_comparison`: rata-rata skor `TRIAL` vs `REGULAR`
- `failures`: daftar `media_id` yang gagal ditarik (bila ada)
