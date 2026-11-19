# Kalibrasi walk-forward panel "Price zones" (19 Nov 2026)

Panel "Price zones" di `/stock/{ticker}` (commit `838b556`, dideploy 19 Nov 21:00 WIB, HEAD VPS `689dc62`) menampilkan level harga yang
"tersentuh di q% jendela 5/10 sesi terakhir milik saham itu sendiri". Catatan ini memeriksa satu hal saja: apakah q% itu benar pada
jendela yang MENGIKUTI, dengan data yang tidak pernah dilihat level tersebut. Ini bukan uji bahwa trading di zona itu menguntungkan
(uji itu terpisah dan belum dikerjakan; label panel tetap **Not tested**).

## Cara (kode: `src/vg/zones_check.py`, perintah `vg zones-check`)
- Data: bar tersimpan `price_bars` + `price_adj` (disesuaikan split/bonus), semua saham dengan riwayat cukup. Tanpa panggilan feed.
- Per saham, tiap sesi uji t pada langkah = horizon (jendela uji tidak tumpang-tindih di dalam satu saham):
  level dihitung HANYA dari jendela yang seluruh jalurnya sudah terlihat pada close t (jendela j butuh j + horizon <= t), 750 jendela
  terakhir, minimal 100 jendela. Tes `test_levels_never_read_anything_after_the_test_day` menulis ulang masa depan dan level tidak berubah.
- Hasil: low terdalam dalam H bar berikutnya <= level low (MAE), atau high tertinggi >= level high (MFE). Seri (sama persis) dihitung tersentuh.
- Penggabungan: hit dan jumlah dijumlah per hari kalender, lalu `research.interval` mengambil sampel ulang blok hari (blok = horizon, 2000 replikasi,
  seed `research.SEED`). Saham likuid = median nilai transaksi 250 sesi terakhir >= Rp5 M.

## Hasil (dijalankan 19 Nov 2026 21:01 WIB di VPS, 64 detik; keluaran asli di bawah)
```
scope   horizon  level   stated  observed  95% interval         windows   days  verdict
all       5      high      25%     26.7%  [ 25.8%,  27.7%]      226615   1549  reached MORE often than stated
all       5      high      50%     51.6%  [ 50.5%,  52.6%]      226615   1549  reached MORE often than stated
all       5      low       10%     11.8%  [ 10.8%,  12.9%]      226615   1549  reached MORE often than stated
all       5      low       20%     21.7%  [ 20.3%,  23.1%]      226615   1549  reached MORE often than stated
all      10      high      25%     26.7%  [ 25.4%,  28.1%]      112554   1539  reached MORE often than stated
all      10      high      50%     51.1%  [ 49.5%,  52.7%]      112554   1539  calibrated
all      10      low       10%     12.3%  [ 10.7%,  14.1%]      112554   1539  reached MORE often than stated
all      10      low       20%     22.1%  [ 19.9%,  24.4%]      112554   1539  calibrated
liquid    5      high      25%     26.5%  [ 25.1%,  27.7%]       45080   1545  reached MORE often than stated
liquid    5      high      50%     51.7%  [ 50.3%,  53.2%]       45080   1545  reached MORE often than stated
liquid    5      low       10%     12.1%  [ 10.7%,  13.7%]       45080   1545  reached MORE often than stated
liquid    5      low       20%     22.0%  [ 20.1%,  23.9%]       45080   1545  reached MORE often than stated
liquid   10      high      25%     26.1%  [ 24.2%,  28.0%]       22382   1482  calibrated
liquid   10      high      50%     51.0%  [ 48.8%,  53.2%]       22382   1482  calibrated
liquid   10      low       10%     12.8%  [ 10.5%,  15.3%]       22382   1482  reached MORE often than stated
liquid   10      low       20%     22.8%  [ 20.0%,  25.8%]       22382   1482  calibrated
```
Percobaan awal pada 60 saham pertama (300 replikasi) memberi pola yang sama dengan interval lebih lebar.

## Bacaan
- Level tersentuh sedikit LEBIH sering daripada yang tertulis, di semua sel, baik low maupun high; selisih terbesar sekitar 2,3 poin persen pada semua saham dan 2,8 poin pada saham likuid 10 hari (low 10% -> 12,8%, low 20% -> 22,8%; koreksi 19 Nov, angka tabel tidak berubah).
  Contoh: "low 10%" ternyata tersentuh sekitar 12% (semua saham, 5 hari: 11,8%; 10 hari: 12,3%), jadi stop di level itu kena sekitar 1,2 kali lebih sering dari 10%.
- 11 dari 16 sel ditandai "MORE often than stated" karena sampel besar (22 ribu sampai 227 ribu jendela) membuat interval sempit. Yang masuk interval ("calibrated")
  hanya 5, semuanya horizon 10 hari: semua saham 2 dari 4 (high 50%, low 20%), saham likuid 3 dari 4 (semua kecuali low 10%). Horizon 5 hari: 0 dari 8.
- Selisihnya kecil dibanding lebar level itu sendiri, tetapi arahnya konsisten, jadi angka pada panel sebaiknya dibaca "sekitar q%, cenderung sedikit lebih".

## Yang belum diverifikasi
- Penyebab arah selisih. Dugaan: harga IDX diskrit (tick), sehingga ketika harga persis di level (seri) dihitung "tersentuh", dan kuantil
  berinterpolasi di antara nilai diskrit. Belum diuji (misalnya dengan menghitung hit ketat `<` dan membandingkan).
- Pengelompokan likuid memakai median 250 sesi TERAKHIR (bukan likuiditas pada hari uji), jadi ada sedikit pandangan ke depan pada pengelompokan,
  bukan pada level.
- Interval blok hari menangani saham yang bergerak bersama di hari yang sama, tetapi tidak menangani saham yang sama muncul berulang dengan
  volatilitas yang sama (klaster per saham), jadi interval mungkin masih sedikit terlalu sempit.
- Kalibrasi tidak berarti zona itu berguna. Uji edge pra-registrasi (aturan zona vs semua saham, biaya 1,7%, bootstrap blok, q-value BH)
  belum dikerjakan; sampai itu lulus tidak ada klaim.
