# COPYWRITING PLAYBOOK

> Dokumen memori aktif untuk gaya bahasa, *hook*, *caption*, CTA, dan teks *cover* konten Instagram `@bekalbesok.id`.
> **WAJIB dibaca** sebelum menyusun draf konten baru dan diperbarui oleh skill `ig-copywriting-evolver` setiap kali `ig-insights-analyzer` selesai dijalankan.

---

## 1. Prinsip Dasar & Brand Voice
- **Nada Bicara:** Jelas, realistis, empatik, tanpa menggurui dan tanpa basa-basi panjang.
- **Keterbacaan:** Gunakan paragraf pendek (1–2 kalimat per blok) agar nyaman dipindai di layar mobile.
- **Kejujuran & Relevansi:** Hindari *clickbait* kosong; isi video dan caption harus selalu memenuhi janji dari *hook* dan teks *cover*.

## 2. Winning Patterns (Terbukti Efektif)
_Basis data awal: 21 konten historis (`2026-12-01` s.d. `2026-12-16`), rata-rata skor `120.51`._

- `[Tervalidasi]` **Hook listicle bernomor + rasa sakit spesifik + horizon jangka menengah** — Pola "lima aturan / lima pegangan / tiga pengeluaran" yang dikaitkan ke masalah nyata (emosi kantor, checkout diskon, gaji mepet, ekonomi 2026–2030) mendominasi Top 4 (`17947360173099262` skor `317.35`, `18105656333553824` skor `188.75`, `18615847588065964` skor `180.75`, `17940000186407667` skor `162.95`).
- `[Tervalidasi]` **Sudut pandang kombinatif "karier/ego + uang"** — Konten yang menyatukan disiplin emosi di kantor dengan pengelolaan arus kas meraih *shares* & *saved* tertinggi (`17947360173099262`: 7 shares, 28 saved; `18105656333553824`: 6 shares, 16 saved).
- `[Tervalidasi]` **Panjang caption ringkas–menengah (74–120 kata, 4–5 blok)** — 4 dari 5 konten teratas berada di rentang ini (rata-rata Top 5: `124` kata vs Bottom 5: `158.6` kata).
- `[Hipotesis]` **CTA pilihan bernomor untuk memicu interaksi** — "Nomor berapa yang paling sering bikin orang kecolongan?" / "Langkah mana yang paling sulit?" muncul di `#01` (`317.35`), `#02` (`188.75`), dan satu-satunya konten berkomentar (`18058261805597062`, 2 comments).

## 3. Anti-Patterns (Berkinerja Buruk — Hindari)
- `[Tervalidasi]` **Caption terlalu panjang (225–302 kata)** — Berulang kali turun ke kuartil bawah (`18168220465497432` skor `74.20`, `18136317973749386` skor `73.30`, `18026943440942009` skor `68.50`, `18236322322330433` skor `43.80`).
- `[Hipotesis]` **Saran klasik yang terlalu umum tanpa angka/kontras baru** — Pembukaan normatif seperti *"nabungnya nunggu sisa gaji"* tanpa daftar poin terstruktur berada di urutan bawah (`17998227141113446`, skor `46.90`).
- `[Hipotesis]` **CTA pasif tunggal ("Simpan buat...") tanpa pancingan komentar** — Dari 21 konten, seluruh konten tanpa pertanyaan spesifik mencatat `0` komentar. Padukan *simpan* dengan 1 pertanyaan pilihan singkat.
- `[Catatan]` **Hindari menguji 3 caption identik tanpa mencatat `cover_text`** — Trio duplikat menghasilkan skor `123.75` vs `74.80` vs `40.20` (`18134066162308882`, `18107713925390139`, `18118477601156668`), menandakan faktor visual/cover sangat menentukan.

## 4. Panduan Struktur per Elemen
- **Hook (Kalimat Pertama):** Pancing dengan masalah spesifik di kantor/gaji + sebutkan jumlah poin konkret (3 atau 5) bila formatnya listicle.
- **Body Caption:** Jaga total caption di **75–125 kata** (4–5 blok pendek yang mudah dipindai).
- **CTA (Call to Action):** Gunakan kombinasi **1 pertanyaan spesifik bernomor/pilihan** (untuk komentar) + **ajakan simpan/follow** yang relevan dengan momen (mis. saat gajian / evaluasi).
- **Teks Cover:** Maksimal 5–8 kata kontras tinggi. Wajib dicatat di `content_logs.json` agar evaluasi A/B/C berikutnya akurat.

## 5. Riwayat Evaluasi
| Tanggal (UTC) | Sampel (Media ID) | Perubahan Utama | Ringkasan Dampak |
|---|---|---|---|
| — | — | Inisialisasi playbook awal | Baseline sebelum evaluasi pertama |
| 2026-12-19 | 21 konten historis (`baseline-import`) | Tambah Winning Patterns (listicle bernomor, karier+uang, 74–120 kata, CTA pertanyaan) & Anti-Patterns (caption ≥225 kata, hook normatif, CTA pasif) | Baseline v1 siap; skor Top 5 rata-rata `198.68` vs Bottom 5 `53.80` |
