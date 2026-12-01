# Analisis: apakah agregat transaksi pasar memprediksi return IHSG? (uji level indeks, 1 Des 2026)

Aturan: `PRAREGISTRASI-UJI-IHSG-DRAF.md`, beku oleh commit `3614d1b` sebelum ada hasil level indeks yang dilihat. Kode: `research/ihsg_flow/` (`lib.py`, `run.py`, `export_daily.sql`), tes `tests/test_ihsg_flow.py`. Keluaran penuh: `research/ihsg_flow/REPORT_IHSG_FLOW.txt` (dev dijalankan dulu dan disimpan, holdout dibuka satu kali sesudahnya). Data: ekspor baca-saja 1.666 hari, 2 Jan 2020 sampai 30 Nov 2026.

## Hasil (horizon utama; D = rata-rata R(sinyal) - rata-rata R(bukan sinyal), entri penutupan t+1)

| Hipotesis | Pengembangan 2020-2025 | Holdout 2026 | Putusan beku |
|---|---|---|---|
| H1 asing masuk (z 5 hari asing/nilai >= +1), h=5, arah + | D +0,48% [+0,11, +0,84], 252 hari sinyal, 50 blok, p 0,0045, **p Holm 0,0225**, plasebo 0,013 | D +0,77% [-1,12, +2,59], 31 hari sinyal (6 blok, tipis), **p 0,21** | **Tidak didukung** (syarat holdout p < 0,10 tidak terpenuhi) |
| H2 divergensi (IHSG naik >= 1% tetapi asing keluar), h=5, arah - | D -0,59%, 14 hari (2,8 blok) | D +0,53%, 9 hari | Data tipis; tidak didukung |
| H3 breadth sempit dekat puncak, h=5, arah - | D -1,09% [-2,18, +0,04], 42 hari (8,4 blok), p Holm 0,13 | 2 hari sinyal | Data tipis; tidak didukung |
| H4 kapitulasi (nilai >= 1,5x dan IHSG <= -1%), h=5, arah + | D +0,22%, 16 hari | 4 hari | Data tipis; tidak didukung |
| H5 persistensi (asing positif >= 8 dari 10 hari), h=20, arah + | D -0,23% (arah salah), 15 blok | 5 hari | Data tipis; tidak didukung |

Eksploratif H6 (ritel kontra, 2023-2025): D -0,25% [-0,70, +0,22], tidak bermakna. Hasil sekunder (h=1 dan 20) ada di berkas keluaran dan tidak dinilai.

**Tidak ada hipotesis yang didukung statistik, sehingga uji ekonomi (biaya proksi 0,30%, hurdle bersih 0,5%) tidak dinilai** sesuai aturan beku.

## Cara membaca
- **H1 adalah satu-satunya hasil pengembangan yang selamat dari koreksi uji ganda dan plasebo**, dan titik taksirannya di holdout bertanda sama dan lebih besar (+0,77%). Tetapi holdout hanya memuat 31 hari sinyal (6 blok efektif), interval selebar [-1,12, +2,59], dan p 0,21. Itu **tidak membantah dan tidak mengonfirmasi**; aturan beku tidak mengizinkan kita menyebutnya "didukung". Kriteria tidak diubah setelah hasil dilihat.
- Besarnya efek: +0,48% per 5 hari adalah selisih terhadap hari lain, sebelum biaya. Satu putaran proksi memakan sekitar 0,30%, jadi selisih bersih kecil dan kemungkinan besar di bawah hurdle ekonomi 0,5% (tidak dihitung formal karena H1 tidak didukung).
- H2-H5 tidak punya cukup hari sinyal (kurang dari 30 blok efektif, dan di holdout hanya 2-9 hari). Itu bukan bukti tidak ada pola, hanya bahwa data 2020-2026 terlalu tipis untuk menilai kondisi yang jarang terjadi. H3 di holdout tampak "lolos" hanya karena 2 hari sinyal; tidak dihitung.
- Kekuatan uji rendah (sekitar 330 blok 5 hari dalam 6 tahun, satu rezim pasar).

## Keterbatasan (selain yang tertulis di pra-registrasi)
- H1 belum diperiksa per tahun atau per rezim (tidak ada di aturan beku; memeriksanya sekarang akan menjadi pencarian bebas). Efek bisa terkonsentrasi pada rebound 2020.
- Hubungan bisa mekanis: arus asing hari t memengaruhi harga hari t; entri t+1 hanya menahan sebagian.
- Bias penyintas dan universe yang tumbuh (571 sampai 845 saham per hari).

## Tindak lanjut yang mungkin (butuh keputusan pemilik)
1. **Uji ke depan H1** dengan pra-registrasi baru (seperti `PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md`): hari sinyal sejak 2026-12-01, keputusan saat 30 blok efektif (sekitar 150 hari sinyal di tingkat kejadian saat ini, kira-kira 3 tahun). Ini jalan yang sah karena sampel holdout sudah dipakai.
2. Tidak menambah hipotesis dari data ini; hipotesis baru memerlukan pra-registrasi baru dan sampel baru.
3. Tidak ada perubahan pada halaman situs atau aturan sinyal.

Hasil ini deskripsi data, bukan saran beli atau jual.
