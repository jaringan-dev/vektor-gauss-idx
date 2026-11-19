# Hasil uji: apakah aliran asing menambah informasi di atas pola harga gaya SMC (FVG, liquidity sweep, BOS)?

Tanggal: 19 Nov 2026. Aturan: `PRAREGISTRASI-UJI-SMC-DRAF.md`, dibekukan di commit `4ee08ba` sebelum ada return yang dihitung. Kode: commit `44f4313` (`smc_features.py`, `smc_research.py`, `vg research-smc`). Status: **retrospektif, bukan dasar sinyal, tidak mengubah label situs** (tetap **Not tested** / **Not supported**).

## Ringkasan
- **Hipotesis primer tidak didukung.** Pada kejadian bullish gabungan (P1 FVG, P2 sweep, P3 BOS), selisih D antara kejadian dengan aliran asing 5 hari di tersil teratas (F+) dan tanpa itu hanya +0,17% di periode pengembangan, dengan interval 95% [-0,23%, +0,62%] yang memuat nol (p satu sisi 0,21). Aturan putusan beku: interval pengembangan memuat 0 berarti "tidak didukung".
- **Tidak ada kelompok yang menutup biaya.** Setelah kontrol sektor + momentum dan dikurangi biaya, kejadian F+ rata-rata -1,31% dan bukan-F+ -1,54% (seluruh periode). Sebelum biaya, selisih terhadap pembanding hanya +0,06% (F+) dan +0,16% (bukan-F+), keduanya tidak berbeda dari nol.
- **Pola sendirian tidak punya selisih berarti** (S6: gabungan P1-P3 +0,14% [-0,09%, +0,37%] sebelum biaya) dan **aliran asing sendirian juga tidak** (S7: +0,00% [-0,15%, +0,15%]).
- Tidak ada dari tujuh uji sekunder yang lolos (q terkecil 0,28). Satu temuan eksploratif ke arah berlawanan dicatat di bawah, tanpa klaim.
- "Tidak terbukti" bukan "terbukti tidak ada": interval D seluruh periode masih memuat selisih sampai sekitar +0,6%. Tetapi selisih sebesar itu pun jauh di bawah biaya (sekitar 1,4-1,7% per kejadian, dihitung dari selisih angka sebelum dan sesudah biaya di keluaran), jadi tidak ada dasar menjadikannya sinyal.

## Hasil primer (5 sesi, selisih terhadap pembanding setelah kontrol dan biaya)
| Jendela | F+ (n) | bukan F+ (n) | D = F+ - bukan F+ | p satu sisi |
|---|---|---|---|---|
| Pengembangan 2023-01..2025-12 (dikurangi 10 sesi embargo) | -1,43% [-1,78, -1,06] (5.111) | -1,60% [-1,89, -1,32] (6.853) | **+0,17% [-0,23, +0,62]** | 0,2114 |
| Di luar sampel 2026-01-02..2026-11-04 | -1,01% [-1,80, -0,25] (1.973) | -1,52% [-2,01, -1,00] (2.767) | +0,52% [-0,28, +1,26] | 0,0995 |
| Seluruh periode | -1,31% [-1,64, -0,96] (7.169) | -1,54% [-1,79, -1,29] (9.750) | +0,23% [-0,12, +0,63] | 0,1174 |

Putusan beku: aliran menambah informasi = **tidak didukung**; layak dibahas sebagai sinyal = **tidak**. Di luar sampel D positif (+0,52%) tetapi p 0,0995 > 0,05 dan intervalnya memuat nol; aturan beku tidak mengizinkan membaca ini sebagai dukungan.

## Uji sekunder (eksploratif; q BH atas tujuh uji; seluruh periode)
| Uji | Hasil | q |
|---|---|---|
| S1 P1 FVG, D | +0,51% [-0,08, +1,17] | 0,282 |
| S2 P2 sweep, D | -0,52% [-1,08, +0,06] | 1,0 |
| S3 P3 BOS, D | -0,24% [-0,84, +0,40] | 1,0 |
| S4 pasangan primer, 20 sesi, D | +0,78% [-0,28, +1,82] | 0,282 |
| S5 cermin bearish, D' = (tanpa jual asing) - (dengan jual asing) | **-1,03% [-1,48, -0,59]** | 1,0 |
| S6 pola sendirian (selisih setelah biaya) | -1,42% [-1,66, -1,18] | 1,0 |
| S7 aliran sendirian | -1,65% [-1,81, -1,49] | 1,0 |

Catatan S5: tandanya **berlawanan dengan harapan**. Kejadian bearish yang disertai aliran jual asing (tersil terbawah) tidak lebih buruk dari pembanding (+0,09% sebelum biaya), sedangkan yang tanpa aliran jual asing -0,43% [-0,73, -0,13]. Ini hanya dua dari 13 baris tag, tidak dikoreksi untuk uji dua sisi, dan tidak ada di putusan beku. Perlakukan sebagai hipotesis baru yang **belum diuji**; mengikutinya butuh aturan beku baru. Begitu pula tag P3 tanpa aliran asing (+0,73% [+0,16, +1,33] sebelum biaya; -0,18% pada kolom `net` tabel tag, yaitu selisih terhadap pembanding tanpa kontrol sektor + momentum dikurangi biaya): satu dari 13 tag, pasangannya yang disertai aliran asing hanya +0,15%, sehingga ini bukan dukungan bagi hipotesis aliran.

## Sensitivitas (pasangan primer, seluruh periode; dilaporkan, tidak dipilih)
| Varian | D |
|---|---|
| Jendela 10 | +0,28% [-0,01, +0,60] |
| Jendela 40 | +0,30% [-0,11, +0,75] |
| Celah 0,25 ATR | +0,31% [-0,02, +0,68] |
| Celah 1,0 ATR | +0,16% [-0,23, +0,61] |
| F+ = kuintil teratas | +0,36% [-0,07, +0,82] |

Tanda D konsisten positif dan kecil (+0,16% sampai +0,36%) di semua varian, dan semua interval memuat nol atau nyaris. Konsistensi tanda ini tidak mengubah putusan: besarnya jauh di bawah biaya, dan putusan hanya berlaku untuk definisi beku.

## Penyimpangan dan keterbatasan yang harus diungkap
1. **Konvensi return.** Dokumen beku menduga entri di penutupan sesi berikutnya. Yang dipakai `research.py` (klausa utama dokumen) adalah VWAP sesi t+1 dengan total return (outcome v2). Dugaan dalam kurung itu keliru; dokumen tidak diubah setelah pembekuan.
2. **Klaster dua arah.** Interval D memakai bootstrap blok berpasangan per hari. Klaster saham x blok hari hanya tersedia per arm (`tags[...]["cl"]` dalam snapshot jika disimpan), tidak untuk selisih. Interval D bisa sedikit terlalu sempit karena kejadian saham yang sama berurutan.
3. **Arti "bersih".** Diterapkan sebagai `fac - cost`: edge setelah kontrol sektor + momentum dikurangi biaya per sinyal. Biaya adalah asumsi proyek (komisi/pajak 0,4%, tick, dampak pasar), bukan eksekusi nyata.
4. **Akhir data return.** Di VPS `ret2_daily.r5` berhenti di 2026-11-04 (r20 di 2026-10-21), padahal harga sampai 2026-11-18. Di luar sampel efektif 2 Jan sampai 4 Nov 2026 (lebih pendek untuk S4); kejadian setelah 4 Nov belum bisa diukur.
5. **Paritas dan frekuensi.** Sebelum run, yang dilihat dari data hanya frekuensi kejadian dan paritas SQL vs spesifikasi Python (8 saham, 0 selisih). Tidak ada return yang dilihat sebelum pembekuan.
6. **Bias dan batas lain** (dinyatakan di dokumen beku): bias penyintas, rights issue dikeluarkan bukan disesuaikan, beta tidak dikontrol, riwayat flow hanya sejak 2023, aliran asing adalah proksi (bukan "smart money"), definisi SMC adalah terjemahan kami; hasil negatif tidak membantah praktik SMC diskresioner.
7. Hasil tidak disimpan ke `analysis_snapshot` (run tanpa `--save`); angka di bawah adalah keluaran teks aslinya.

## Arti untuk Vektor Gauss
- Tidak ada dasar menampilkan "sinyal SMC" atau "akumulasi institusi" di web atau Telegram. Bila konsep ini muncul, hanya sebagai deskripsi netral berlabel **Not tested**/**Not supported**.
- Menambah pola harga ke aliran asing tidak menambah informasi yang bisa diukur pada definisi ini. Vektor tetap layak dipakai sebagai alat **deskriptif** atas arus transaksi; klaim prediksi hanya yang lolos kerangka uji.
- Jalur lanjutan (butuh keputusan pemilik dan aturan beku baru): arah S5 dan definisi flow lain (broker besar) sebagai hipotesis terpisah.

## Reproduksi
`vg research-smc --reps 2000 --sensitivity` dari salinan commit `44f4313`, seed `research.SEED` (20261103), pada tabel tersimpan di VPS 19 Nov 2026 (selesai dalam kurang dari 20 menit, tanpa panggilan feed, tanpa mengubah folder app). Keluaran teks asli:

```
SMC patterns x foreign flow (rules PRAREGISTRASI-UJI-SMC-DRAF.md @ 4ee08ba; window 2020-01-02..2026-11-04; out of sample from 2026-01-02)

PRIMARY: pooled bullish events, 5 sessions, D = edge(F+) - edge(not F+), after sector + momentum controls and costs
  dev  F+ n=  5111 -1.43% [-1.78%, -1.06%] | not F+ n=  6853 -1.60% [-1.89%, -1.32%] | D +0.17% [-0.23%, +0.62%]  p=0.2114
  oos  F+ n=  1973 -1.01% [-1.80%, -0.25%] | not F+ n=  2767 -1.52% [-2.01%, -1.00%] | D +0.52% [-0.28%, +1.26%]  p=0.0995
  full F+ n=  7169 -1.31% [-1.64%, -0.96%] | not F+ n=  9750 -1.54% [-1.79%, -1.29%] | D +0.23% [-0.12%, +0.63%]  p=0.1174
  flow adds information: not supported; worth discussing as a signal: False (development interval of D contains 0)

SECONDARY (exploratory; BH q over these seven):
  S1 P1 FVG                                        +0.51% [-0.08%, +1.17%]  q=0.282
  S2 P2 sweep                                      -0.52% [-1.08%, +0.06%]  q=1.0
  S3 P3 BOS                                        -0.24% [-0.84%, +0.40%]  q=1.0
  S5 bearish mirror (D' = no-selling - selling)    -1.03% [-1.48%, -0.59%]  q=1.0
  S4 primary pair, 20 sessions                     +0.78% [-0.28%, +1.82%]  q=0.282
  S6 pattern alone (SMC-BULL)                      -1.42% [-1.66%, -1.18%]  q=1.0
  S7 flow alone (SMC-FP-ONLY)                      -1.65% [-1.81%, -1.49%]  q=1.0

SENSITIVITY (primary pair, full window; reported, never chosen from):
  window 10            D +0.28% [-0.01%, +0.60%]
  window 40            D +0.30% [-0.11%, +0.75%]
  gap 0.25 ATR         D +0.31% [-0.02%, +0.68%]
  gap 1.0 ATR          D +0.16% [-0.23%, +0.61%]
  flow: top quintile   D +0.36% [-0.07%, +0.82%]

TAGS (research.py rows, adjusted for sector + momentum, before cost / after cost):
  SMC-BULL-FP    n=  7169 days= 905 fac +0.06% [-0.26%, +0.40%]  net -0.93% [-1.25%, -0.59%]  Fades after sector and momentum controls
  SMC-BULL-NF    n=  9750 days= 909 fac +0.16% [-0.08%, +0.40%]  net -1.43% [-1.71%, -1.16%]  No evidence of an edge
  SMC-BEAR       n= 18751 days= 909 fac -0.22% [-0.45%, -0.01%]  net -2.11% [-2.38%, -1.86%]  No evidence of an edge
  SMC-FP-ONLY    n= 49474 days= 910 fac +0.00% [-0.15%, +0.15%]  net -1.56% [-1.71%, -1.41%]  No evidence of an edge
  SMC-P1-FP      n=  2664 days= 762 fac +0.29% [-0.16%, +0.76%]  net -0.50% [-0.95%, -0.03%]  Fades after sector and momentum controls
  SMC-BEAR-FM    n=  7032 days= 884 fac +0.09% [-0.21%, +0.37%]  net -1.78% [-2.10%, -1.49%]  No evidence of an edge
  SMC-P3-NF      n=  3102 days= 786 fac +0.73% [+0.16%, +1.33%]  net -0.18% [-0.78%, +0.45%]  Real but too small to pay the costs
  SMC-BEAR-NF    n= 11721 days= 909 fac -0.43% [-0.73%, -0.13%]  net -2.37% [-2.70%, -2.06%]  No evidence of an edge
  SMC-BULL       n= 16919 days= 910 fac +0.14% [-0.09%, +0.37%]  net -1.20% [-1.45%, -0.93%]  Fades after sector and momentum controls
  SMC-P1-NF      n=  3565 days= 820 fac +0.32% [-0.18%, +0.78%]  net -1.16% [-1.73%, -0.64%]  Fades after sector and momentum controls
  SMC-P3-FP      n=  3963 days= 831 fac +0.15% [-0.31%, +0.63%]  net -0.42% [-0.86%, +0.03%]  Fades after sector and momentum controls
  SMC-P2-FP      n=  1560 days= 519 fac -0.40% [-0.88%, +0.09%]  net -2.54% [-3.09%, -1.98%]  No evidence of an edge
  SMC-P2-NF      n=  4078 days= 804 fac -0.02% [-0.33%, +0.25%]  net -2.17% [-2.49%, -1.88%]  No evidence of an edge
```
