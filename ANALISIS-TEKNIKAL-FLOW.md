# Hasil uji: apakah konsentrasi pembeli (BPI) menambah informasi pada hari RSI 14 ≤ 30?

Tanggal: 13 Des 2026. Aturan: `PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md`, dibekukan di commit `9b3a9d4` sebelum ada return yang dihitung.
Kode: commit `8870c50` (`technical.py`, `ta_flow_research.py`, `vg research-ta-flow`). Run: VPS, 13 Des 2026 11:59-12:09 WIB, dari klon sekali
pakai di `8870c50`, `--reps 2000 --sensitivity --save`, snapshot `ta_flow_research_v1` (computed_at 12:08:50 WIB, 296.501 baris kandidat).
Status: **retrospektif, in-sample (jendela return selesai ≤ 2026-11-06), bukan dasar sinyal, tidak mengubah label situs** (panel
"Technical × transactions" di /stock tetap **Not tested**).

## Ringkasan
- **Hipotesis primer tidak didukung.** Pada hari RSI 14 ≤ 30, selisih D antara kejadian dengan bpi3 di tersil teratas hari itu (B+) dan
  tanpa itu adalah +0,15% di periode pengembangan, interval 95% [-0,54%, +0,85%] memuat nol (p satu sisi 0,34). Aturan beku: interval
  pengembangan memuat 0 berarti "tidak didukung".
- **Di luar sampel (2026) arahnya berlawanan:** D -1,23% [-2,17%, -0,12%]; kejadian B+ lebih buruk dari yang bukan B+. Lengan B+ di 2026
  juga hanya 25,6 blok efektif (< 30). Ini bukan bagian dari putusan; dicatat apa adanya.
- **Tidak ada kelompok yang menutup biaya.** Setelah kontrol sektor + momentum dan biaya, B+ -2,59% dan bukan B+ -2,21% per kejadian 5 sesi
  (seluruh periode). Sebelum biaya, tag RSI ≤ 30 sendirian -0,11% [-0,56%, +0,35%]: keadaan oversold sendiri tidak berbeda dari pembanding.
- Tidak ada dari lima uji sekunder yang lolos (semua q = 1,0). Satu arah berlawanan di S2 dicatat di bawah, tanpa klaim.
- "Tidak didukung" bukan "terbukti tidak ada": interval D seluruh periode masih memuat sampai sekitar +0,24%, dan +0,85% di pengembangan.
  Selisih sebesar itu pun jauh di bawah biaya per kejadian (sekitar 2,1-2,3% pada kejadian RSI ≤ 30, dibaca dari selisih angka sebelum dan
  sesudah biaya di keluaran; lebih tinggi daripada di uji SMC, penyebabnya belum dicek)).

## Hasil primer (5 sesi, selisih terhadap pembanding setelah kontrol sektor + momentum dan biaya)
| Jendela | B+ (n, blok efektif) | bukan B+ (n, blok efektif) | D = B+ - bukan B+ | p satu sisi |
|---|---|---|---|---|
| Pengembangan 2023-01..2025-12 (dikurangi embargo 10 sesi) | -2,23% [-2,93, -1,57] (1.111; 94,8) | -2,38% [-2,89, -1,90] (4.452; 132,8) | **+0,15% [-0,54, +0,85]** | 0,3353 |
| Di luar sampel 2026-01-02..2026-10-30 | -3,09% [-4,26, -1,78] (705; 25,6) | -1,86% [-3,03, -0,59] (2.116; 36,6) | -1,23% [-2,17, -0,12] | 0,9815 |
| Seluruh periode | -2,59% [-3,21, -1,97] (1.822; 121,2) | -2,21% [-2,71, -1,72] (6.591; 171,4) | -0,38% [-0,98, +0,24] | 0,8856 |

Putusan beku: BPI menambah informasi = **tidak didukung**; layak dibahas sebagai sinyal = **tidak**. Alasan yang dicetak: interval D
pengembangan memuat 0; satu lengan kurang dari 30 blok efektif (B+ di luar sampel).

## Uji sekunder (eksploratif; q BH atas lima uji; seluruh periode)
| Uji | Hasil | q |
|---|---|---|
| S1 pasangan primer, 20 sesi, D | -0,20% [-1,78, +1,44] | 1,0 |
| S2 cermin RSI ≥ 70, D' = bukan B- dikurangi B- | **-0,68% [-1,27, -0,07]** | 1,0 |
| S3 Bollinger squeeze × asing F+, D | +0,04% [-0,21, +0,30] | 1,0 |
| S4 RSI 14 ≤ 30 sendirian (setelah kontrol dan biaya) | -2,28% [-2,79, -1,79] | 1,0 |
| S5 B+ tanpa RSI ≤ 30 (setelah kontrol dan biaya) | -1,71% [-1,83, -1,60] | 1,0 |

Catatan S2: tandanya **berlawanan dengan harapan**. Hari RSI ≥ 70 dengan konsentrasi pembeli di tersil terbawah (B-, penjual lebih terpusat)
justru lebih baik: +1,50% [+0,88, +2,11] sebelum biaya terhadap pembanding, dibanding +0,75% [+0,35, +1,15] untuk yang bukan B-. Setelah
biaya keduanya tidak berbeda dari nol (+0,47% [-0,18, +1,12] dan -0,21% [-0,63, +0,21] pada kolom `net` tabel tag). Uji ini satu sisi ke
arah yang diharapkan sehingga q = 1,0; tidak ada di putusan beku. Perlakukan sebagai hipotesis baru yang **belum diuji**.

## Sensitivitas (seluruh periode; dilaporkan, tidak dipilih)
| Varian | Pasangan | D |
|---|---|---|
| RSI ≤ 25 | B+ vs bukan B+ | +0,37% [-0,65, +1,46] |
| RSI ≤ 35 | B+ vs bukan B+ | -0,40% [-0,80, +0,01] |
| B+ = kuintil teratas | B+ vs bukan B+ | -0,42% [-1,08, +0,29] |
| Squeeze rank ≤ 0,10 | F+ vs bukan F+ | +0,08% [-0,26, +0,39] |

Tidak ada varian dengan interval di atas nol. Tanda berganti antara RSI 25 dan 35, yang konsisten dengan "tidak ada selisih".

## Tag (baris research.py; `fac` = setelah kontrol sektor + momentum sebelum biaya; `net` = terhadap pembanding tanpa kontrol, dikurangi biaya)
| Tag | n | hari | fac | net | Label research.py |
|---|---|---|---|---|---|
| TA-RSI30 | 8.413 | 874 | -0,11% [-0,56, +0,35] | -2,38% [-2,88, -1,87] | No evidence of an edge |
| TA-RSI30-BP | 1.822 | 606 | -0,49% [-1,11, +0,14] | -2,62% [-3,23, -2,01] | No evidence of an edge |
| TA-RSI30-NB | 6.591 | 857 | -0,01% [-0,44, +0,44] | -2,35% [-2,85, -1,89] | No evidence of an edge |
| TA-RSI70-BM | 2.637 | 777 | +1,50% [+0,88, +2,11] | +0,47% [-0,18, +1,12] | Real but too small to pay the costs |
| TA-RSI70-NM | 8.840 | 889 | +0,75% [+0,35, +1,15] | -0,21% [-0,63, +0,21] | Real but too small to pay the costs |
| TA-SQZ-FP | 10.654 | 901 | -0,15% [-0,36, +0,06] | -1,36% [-1,58, -1,15] | No evidence of an edge |
| TA-SQZ-NF | 20.020 | 907 | -0,09% [-0,26, +0,07] | -1,53% [-1,72, -1,36] | No evidence of an edge |
| TA-BP-ONLY | 53.060 | 907 | -0,17% [-0,27, -0,06] | -1,68% [-1,79, -1,58] | No evidence of an edge |

Jumlah kejadian sedikit di bawah uji kering 13 Des (mis. TA-RSI30 8.497 → 8.413) karena baris tanpa return `r5` di `ret2_daily` tidak ikut.

## Keterbatasan
- Satu rezim pasar (2023-2026), bias penyintas, dan BPI dari tangga broker top 25 (seperti di praregistrasi).
- Lengan B+ di luar sampel hanya 25,6 blok efektif; hasil 2026 lemah ke arah mana pun.
- Baris "window" di keluaran (2020-01-02..2026-11-27) adalah kalender `ret2_daily` yang dibaca `research.load_series`, sama seperti uji SMC;
  kejadian baru ada sejak 2023-01-02 dan yang terakhir 30 Okt 2026 (h5) karena batas t + H ≤ 6 Nov.
- D memakai bootstrap blok berpasangan per hari; pengelompokan dua arah (saham × blok hari) hanya tersedia per lengan, tidak untuk D
  (sama seperti uji SMC).

## Akibat
- Panel "Technical × transactions" di /stock tetap deskriptif dan bertanda **Not tested**; tidak ada kalimat bahwa RSI rendah dengan BPI
  tinggi mendahului kenaikan.
- Tidak ada tag baru (mode observasi berlaku sampai evaluasi forward, paling awal 15 Feb 2027).
- Arah berlawanan di luar sampel dan di S2 hanya boleh diikuti dengan aturan beku baru, bukan dibaca dari tabel ini.
