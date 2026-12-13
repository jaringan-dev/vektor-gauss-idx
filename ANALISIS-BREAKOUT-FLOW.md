# Hasil uji: apakah konsentrasi pembeli (BPI) membedakan breakout bervolume yang berlanjut dari yang gagal?

Tanggal: 13 Des 2026. Aturan: `PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md`, dibekukan di commit `4291406` sebelum ada return yang dihitung.
Kode: commit `407e609` (`breakout_flow_research.py`, `vg research-breakout-flow`). Run: VPS, 13 Des 2026 22:12-22:16 WIB, dari klon sekali
pakai di `407e609`, `--reps 2000 --sensitivity --save`, snapshot `breakout_flow_research_v1` (computed_at 22:16:14 WIB). Tanpa panggilan
feed, tanpa mengubah folder app.
Status: **retrospektif, in-sample (jendela return selesai ≤ 2026-11-06), bukan dasar sinyal, tidak mengubah label situs** (panel
"Technical × transactions" di /stock tetap **Not tested**).

## Ringkasan
- **Hipotesis primer tidak didukung.** Pada breakout bervolume pertama, selisih D antara kejadian dengan bpi3 di tersil teratas hari itu (B+)
  dan tanpa itu adalah **-0,37%** di periode pengembangan, interval 95% [-1,27%, +0,50%] memuat nol (p satu sisi 0,80). Aturan beku: interval
  pengembangan memuat 0 berarti "tidak didukung". Di luar sampel D -0,80% [-2,76%, +1,12%].
- **Arahnya negatif, bukan sekadar nol:** di seluruh periode D -0,46% [-1,26%, +0,35%], dan tanda D negatif di keempat varian sensitivitas.
  Breakout yang disertai konsentrasi pembeli tidak lebih baik daripada breakout lain; kalau ada bedanya, lebih buruk.
- **Batas data sudah diumumkan sebelum pembekuan dan terjadi persis:** kedua lengan di luar sampel hanya 20,8 blok efektif (< 30), sehingga
  putusan "didukung" memang tidak mungkin dengan data sampai 6 Nov 2026. Putusan "tidak didukung" ditentukan oleh interval pengembangan, bukan
  oleh batas ini.
- **Breakout bervolume sendiri tidak menutup biaya.** Setelah kontrol sektor + momentum dan biaya: -1,25% [-1,68%, -0,81%] per kejadian 5 sesi
  (S4). Sebelum biaya -0,14% [-0,57%, +0,30%] (tag BRK): masuk di VWAP sesi sesudah breakout tidak berbeda dari pembanding.
- Tidak ada dari lima uji sekunder yang lolos (q terendah 0,165). Satu arah berlawanan di S2 dicatat di bawah, tanpa klaim.

## Hasil primer (5 sesi, selisih terhadap pembanding setelah kontrol sektor + momentum dan biaya)
| Jendela | B+ (n, blok efektif) | bukan B+ (n, blok efektif) | D = B+ - bukan B+ | p satu sisi |
|---|---|---|---|---|
| Pengembangan 2023-01..2025-12 (dikurangi embargo) | -1,64% [-2,17, -1,10] (800; 86,6) | -1,27% [-1,98, -0,53] (890; 92,8) | **-0,37% [-1,27, +0,50]** | 0,8021 |
| Di luar sampel 2026-01-02.. (t+5 ≤ 2026-11-06) | -1,09% [-2,06, -0,10] (234; 20,8) | -0,30% [-1,90, +1,36] (265; 20,8) | -0,80% [-2,76, +1,12] | 0,7846 |
| Seluruh periode | -1,49% [-1,97, -1,04] (1.046; 108,4) | -1,03% [-1,69, -0,35] (1.177; 115,0) | -0,46% [-1,26, +0,35] | 0,8751 |

Putusan beku: BPI membedakan breakout = **tidak didukung**; layak dibahas sebagai sinyal = **tidak**. Alasan yang dicetak: satu lengan kurang
dari 30 blok efektif; interval D pengembangan memuat 0.

Jumlah kejadian cocok dengan audit frekuensi sebelum pembekuan (pengembangan 1.747 kejadian, 819 B+; di sini 1.690 dan 800 setelah embargo dan
syarat return tersedia).

## Uji sekunder (eksploratif; q BH atas lima uji; seluruh periode)
| Uji | Hasil | q |
|---|---|---|
| S1 pasangan primer, 20 sesi | -0,08% [-1,56%, +1,32%] | 1,0 |
| S2 "markup untuk distribusi": D' = edge(bukan B-) - edge(B-) | -1,23% [-2,42%, -0,18%] | 1,0 |
| S3 aliran asing F+ pada BRK | +0,77% [-0,04%, +1,53%] | 0,165 |
| S4 BRK saja (tanpa syarat flow) | -1,25% [-1,68%, -0,81%] | 1,0 |
| S5 breakout pertama tanpa syarat volume, B+ vs bukan | -0,24% [-0,93%, +0,44%] | 1,0 |

Catatan S2: tandanya **berlawanan dengan klaim** "breakout dengan penjualan terkonsentrasi lebih buruk". Breakout dengan B- (tersil BPI
terbawah) justru lebih baik: tag BRK-BM +0,92% [-0,09%, +2,08%] sebelum biaya, n 336 di 243 hari. Uji ini satu sisi (q 1,0 karena arahnya
berlawanan), lengan B- kecil, dan tidak ada di putusan beku. Perlakukan sebagai hipotesis baru yang **belum diuji**.

Catatan S3: aliran asing F+ pada breakout bervolume +0,77%, interval hampir tidak memuat nol, q 0,165 (tidak lolos). Di uji SMC, BOS × F+
(breakout yang sama tanpa syarat volume dan "pertama") -0,24%. Dua uji, dua definisi, tidak satu pun lolos; tidak ada klaim.

## Sensitivitas (pasangan primer, seluruh periode; dilaporkan, tidak dipilih)
| Varian | D |
|---|---|
| volume ≥ 1,2× | -0,36% [-1,09%, +0,35%] |
| volume ≥ 2,0× | -0,67% [-1,60%, +0,24%] |
| tanpa syarat breakout pertama | -1,14% [-1,83%, -0,51%] |
| B+ = kuintil teratas | -0,58% [-1,36%, +0,16%] |

Semua varian bertanda negatif. Tanpa syarat "breakout pertama" (hari-hari lanjutan breakout ikut dihitung), B+ bahkan lebih buruk dengan
interval di bawah nol. Ini tidak mengubah putusan, yang hanya berlaku untuk definisi beku.

## Tag (baris research.py; `fac` = setelah kontrol sektor + momentum sebelum biaya; `net` = terhadap pembanding tanpa kontrol, dikurangi biaya)
| Tag | n | hari | fac | net |
|---|---|---|---|---|
| BRK | 2.223 | 717 | -0,14% [-0,57, +0,30] | -0,95% [-1,38, -0,49] |
| BRK-BP | 1.046 | 542 | -0,44% [-0,93, +0,01] | -1,21% [-1,65, -0,77] |
| BRK-NB | 1.177 | 575 | +0,14% [-0,53, +0,81] | -0,72% [-1,42, +0,00] |
| BRK-NM | 1.887 | 690 | -0,32% [-0,76, +0,12] | -1,13% [-1,58, -0,64] |
| BRK-BM | 336 | 243 | +0,92% [-0,09, +2,08] | +0,04% [-0,99, +1,20] |
| BRK-FP | 1.266 | 588 | +0,13% [-0,41, +0,72] | -0,55% [-1,08, +0,03] |
| BRK-NF | 957 | 520 | -0,48% [-1,10, +0,17] | -1,49% [-2,14, -0,80] |
| BRK0-BP | 1.576 | 662 | -0,08% [-0,50, +0,36] | -0,90% [-1,30, -0,48] |
| BRK0-NB | 1.653 | 673 | +0,29% [-0,26, +0,86] | -0,65% [-1,23, -0,02] |

Semua tag "No evidence of an edge" kecuali BRK-BM "Weak: may be luck among many patterns".

## Keterbatasan
Seperti di praregistrasi: bias penyintas; rights issue dikeluarkan; beta tidak dikontrol; satu rezim pasar utama (2023-2026); BPI dari top-25
tangga broker; entri VWAP t+1 sesudah lonjakan. Rentang "window 2020-01-02..2026-11-27" di keluaran adalah kalender data yang dimuat untuk
pembanding, bukan rentang kejadian (kejadian mulai 2023-01-02 dan jendela return berakhir ≤ 2026-11-06). Periode di luar sampel pendek.

## Akibat
- Klaim "aliran transaksi membedakan breakout asli dari fakeout" **tidak didukung** pada definisi ini (BPI, 5 dan 20 sesi). Tidak ada dasar
  menampilkan "breakout terkonfirmasi bandar" di web atau Telegram.
- Ini uji gabungan pola harga × aliran transaksi ketiga dengan putusan tidak didukung (SMC × asing, RSI × BPI, breakout × BPI); lihat
  `RINGKASAN-PENGUJIAN.md`.
- Langkah 2 rencana (praregistrasi aturan keluar atas kejadian yang sama) **tidak dijalankan**: syaratnya D pengembangan > 0, dan aturan keluar
  tidak bisa memberi selisih pada entri yang tidak punya selisih.
- Jalur lanjutan (butuh keputusan pemilik dan aturan beku baru): arah S2 (breakout dengan penjualan terkonsentrasi) dan S3 (asing) sebagai
  hipotesis terpisah, idealnya sebagai uji ke depan sesudah evaluasi Februari 2027.
