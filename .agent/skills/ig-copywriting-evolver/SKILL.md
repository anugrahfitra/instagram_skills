---
name: ig-copywriting-evolver
description: >-
  Pembelajaran mandiri (self-improving loop) untuk meningkatkan kualitas hook, caption, CTA,
  dan teks cover Instagram setiap hari berdasarkan hasil ig-insights-analyzer. Mewajibkan agen
  membaca workspace/COPYWRITING_PLAYBOOK.md sebelum membuat draf konten baru, lalu menganalisis
  pola pemenang vs konten terlemah dan memperbarui Winning Patterns serta Anti-Patterns secara
  ringkas dan terstruktur.
---

# ig-copywriting-evolver

Skill evolusi gaya bahasa mandiri (*self-improving copywriting loop*) yang menghubungkan data performa (`ig-insights-analyzer`) dengan pembuatan draf konten berikutnya (`ig-reels-publisher`).

## Aturan Wajib (Mandatory Rules)

1. **Sebelum Membuat Draf Konten Baru (Pre-Draft Gate)**
   - **WAJIB** membaca `workspace/COPYWRITING_PLAYBOOK.md` terlebih dahulu (langsung atau melalui `playbook_helper.py show-playbook`).
   - Terapkan seluruh aturan di bagian **Winning Patterns** dan **Panduan Struktur per Elemen**.
   - Hindari seluruh pola yang tercantum di bagian **Anti-Patterns**.
   - Saat memanggil `ig-reels-publisher`, pastikan metadata `--hook`, `--cta`, dan `--cover-text` ikut dicatat agar siklus evaluasi berikutnya akurat.

2. **Setelah `ig-insights-analyzer` Selesai Berjalan (Post-Analysis Evolution Gate)**
   - Setiap kali `ig-insights-analyzer` selesai mengevaluasi konten baru, jalankan siklus pembaruan playbook berikut tanpa menunggu diminta ulang.

## Alur Kerja Pembaruan Playbook

### Langkah 1: Ekstrak perbandingan data teks skor tertinggi vs terendah
Jalankan helper Python untuk mengambil fitur kuantitatif dari `workspace/content_logs.json`:
```bash
python3 .agent/skills/ig-copywriting-evolver/scripts/playbook_helper.py \
  extract-comparison \
  --top-k 3 \
  --bottom-k 3
```
Jika tersedia grup A/B test (`ab_tests`), prioritaskan membandingkan pasangan `WINNER` vs `LOSER` dalam `experiment_group` yang sama karena faktor eksternal (waktu/format) lebih terkontrol.

### Langkah 2: Analisis pola kualitatif
Bandingkan konten skor **tertinggi** vs **terendah** pada 5 dimensi berikut:
1. **Struktur kalimat pertama (*Hook*)**: panjang kata, penggunaan angka, pertanyaan, kontras, *open loop*, atau pernyataan berani (*bold claim*).
2. **Panjang & ritme *Caption***: jumlah kata/karakter, kepadatan baris/paragraf, serta jumlah hashtag.
3. **Jenis CTA**: ajakan *save*, *share*, komentar spesifik, atau pertanyaan terbuka (cocokkan dengan metrik `shares`, `saved`, dan `comments`!).
4. **Sudut pandang emosional**: rasa ingin tahu (*curiosity*), urgensi/FOMO, empati/*relatability*, otoritas/edukasi, atau penghindaran kerugian (*loss aversion*).
5. **Teks *Cover***: keringkasan kata dan kesesuaian dengan janji *hook*.

### Langkah 3: Perbarui `workspace/COPYWRITING_PLAYBOOK.md`
Terapkan pembaruan secara disiplin dan terukur:
- **Tambahkan ke `Winning Patterns`**: Hanya aturan yang didukung bukti nyata dari konten berkinerja tinggi (sertakan referensi `media_id` dan skor, mis. `media_id=180... skor=42.5`).
- **Tambahkan/pindahkan ke `Anti-Patterns`**: Pola yang terbukti muncul pada konten berkinerja rendah atau kalah dalam A/B test Trial Reels.
- **Rapikan & pangkas (*Pruning*)**:
  - Hapus aturan duplikat atau yang sudah terbantahkan oleh data baru yang lebih kuat.
  - Jaga ukuran dokumen tetap ringkas (target maksimal **~120 baris** dan **≤ 8 butir** per bagian Winning/Anti-Patterns).
  - Jangan menghapus bagian **Prinsip Dasar & Brand Voice** kecuali ada keputusan eksplisit dari pengguna.
- **Cegah overfitting**: Jangan menulis kesimpulan absolut dari selisih skor kecil (< 10%) atau sampel tunggal tanpa konteks; beri label `[Hipotesis]` untuk temuan awal dari 1 sampel dan `[Tervalidasi]` jika terulang pada ≥ 2 konten.

### Langkah 4: Catat riwayat evolusi
Gunakan helper berikut untuk menambahkan baris audit ke tabel `Riwayat Evaluasi`:
```bash
python3 .agent/skills/ig-copywriting-evolver/scripts/playbook_helper.py \
  append-log \
  --media-ids "180111,180222" \
  --change "Tambah winning pattern hook angka <= 10 kata; tandai pembukaan pertanyaan umum sebagai anti-pattern" \
  --impact "Skor rata-rata varian pemenang +38% (saves & shares naik)"
```

### Langkah 5: Verifikasi kerapian playbook
```bash
python3 .agent/skills/ig-copywriting-evolver/scripts/playbook_helper.py show-playbook
```
Pastikan status `is_concise: true` (tidak melebihi batas baris) sebelum mengakhiri siklus.

## Script Bantu
[playbook_helper.py](./scripts/playbook_helper.py) menyediakan 3 subcommand:
- `show-playbook`: Menampilkan isi playbook saat ini beserta audit jumlah baris.
- `extract-comparison`: Mengekstrak fitur teks & perbandingan top-K vs bottom-K (serta pasangan A/B test) dari `workspace/content_logs.json`.
- `append-log`: Menambahkan catatan bertanggal ke tabel `## 5. Riwayat Evaluasi` secara aman.
