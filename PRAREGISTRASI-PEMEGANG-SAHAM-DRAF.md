# DRAF pra-registrasi: uji "jumlah pemegang saham" (18 Nov 2026)

**Status: BEKU sejak 20 Nov 2026.** Aturan bagian 1-9 plus keputusan pemilik 18 dan 20 Nov dipindahkan ke `CHECKPOINT.md` (bagian 2026-11-20) dalam
commit pembekuan (`git log -S PREREGISTRATION_FROZEN -- src/vg/holders_research.py`). Teks beku yang berlaku adalah yang di `CHECKPOINT.md`; berkas ini tinggal
sebagai riwayat draf. Tambahan 20 Nov: horizon 20 butuh >= 25 blok 20 sesi bersinyal, in-sample = hari bendera <= 2026-11-20, forward >= 2026-11-23, dan
pengukuran baru boleh jalan setelah backfill LBRE selesai dan coverage dilaporkan. Sesudah dibekukan: jangan ubah apa pun; perubahan = uji BARU.

Hipotesis yang sudah disetujui 8 Nov (CHECKPOINT.md, kandidat 1): *jumlah pemegang turun, harga datar, lalu return lebih baik dari saham
sejenis.* Jenis informasi BARU (bukan aliran broker), gratis, bulanan.

## 1. Data dan syarat masuk
- Sumber: `free_float_monthly` (`holders`, `holders_prev`, `holders_basis`), dari LBRE emiten di IDX. Sinyal memakai **perubahan dalam satu laporan**:
  `chg = holders / holders_prev - 1`. Level tidak pernah dibandingkan lintas laporan atau lintas `holders_basis` (templat berganti antara Jan dan Jun 2026).
- Rentang: laporan Agu 2023 (diumumkan Sep 2023) sampai laporan terakhir yang masih punya return 5 hari penuh. Backfill hanya MENGUMPULKAN data; tidak ada
  kueri return per sinyal dijalankan sebelum pembekuan.
- Satu baris per (saham, laporan). Versi yang dipakai = versi yang tersimpan dengan `announced_at`-nya (bukan angka koreksi sebelum dipublikasikan).
- Dibuang dari SEMUA kelompok (jumlahnya dilaporkan, bukan disembunyikan): `holders` atau `holders_prev` kosong atau 0; `|chg| >= 50%` (dugaan aksi
  korporasi, penggabungan data, atau perubahan definisi; contoh yang terlihat 18 Nov: ZATA 10.070 -> 23.304). Ambang 50% ditetapkan SEKARANG, sebelum data dibuka.
  Sensitivitas 25% dan 100% hanya diagnostik, bukan kriteria lulus.
- Cakupan utama (scope) = `liquid` (nilai transaksi >= Rp5 M/hari, sama dengan uji broker). Semua saham = diagnostik.

## 2. Waktu sinyal (tanpa melihat ke depan)
- Tanggal bendera `t` = sesi bursa pertama pada atau sesudah tanggal `announced_at`. Entry = VWAP sesi `t+1` (outcome v2, seperti semua uji lain). Informasi
  sudah publik sebelum entry.
- Satu bendera per laporan, bukan "setiap hari selama aturan berlaku" (lain dengan RF-SELL/RF-BUY): sinyalnya bulanan.

## 3. Sinyal (tanpa ambang yang di-tune; kuintil seperti uji BPI)
**Koreksi 18 Nov 2026 (sebelum pembekuan; kesalahan draf pertama):** draf pertama meranking `chg` terhadap semua laporan di bulan yang sama. Itu memakai laporan
yang BELUM terbit saat laporan awal keluar (look-ahead). Aturan yang benar: batas **persentil ke-20 dan ke-80 dari `chg`** dihitung dari laporan emiten likuid
(nilai transaksi >= Rp5 M pada hari bendera mereka) dengan `holders_basis` yang sama yang **sudah diumumkan SEBELUM hari bendera**, dalam **90 hari kalender** terakhir,
minimal **100 laporan** (kurang dari itu: tidak ada bendera hari itu, jadi bulan-bulan paling awal tanpa sinyal). `HOLD-DOWN` = `chg` <= persentil ke-20,
`HOLD-UP` = `chg` >= persentil ke-80. Batas dihitung dari saham likuid dan dipakai untuk semua saham (scope "semua saham" memakai aturan yang sama).
Perubahan harga = return 20 sesi (`price_bars_adj.close_adj`, disesuaikan split/bonus) dari penutupan sesi `t-21` ke `t-1`; "datar" = di atas persentil ke-20
dan sampai persentil ke-80 dari perubahan harga saham likuid pada hari `t` (kuintil 2-4). Diimplementasikan di `src/vg/holders_research.py` (tanpa `ntile` lintas bulan).

| Tag | Aturan | Peran |
|---|---|---|
| `HOLD-DOWN-FLAT` | `chg` kuintil TERBAWAH (pemegang turun paling banyak) DAN perubahan harga di kuintil 2-4 ("datar" = bukan ekstrem) | **hipotesis utama** |
| `HOLD-DOWN` | `chg` kuintil terbawah, harga apa pun | pembanding: apakah "datar" menambah sesuatu |
| `HOLD-UP` | `chg` kuintil TERATAS | cermin; harus lebih buruk kalau ceritanya benar |

3 tag x 2 horizon (5 dan 20 hari) = 6 pengujian. BH q dihitung per run horizon (3 tag), jadi kelulusan memakai `q_net < 0,05` (= 0,10 / 2 horizon, pembagian Bonferroni antar-horizon), bukan 0,10.

## 4. Pengukuran
`research.py` apa adanya, lewat modul baru `holders_research.py` yang bentuknya sama dengan `retail_research.py` (SQL sinyal + `SOURCE`, hanya baca tabel
tersimpan, nol panggilan feed): entry VWAP t+1, benchmark size x likuiditas (leave-out), kontrol sektor + momentum, winsorisasi, biaya K13 (Rp100 jt per order),
block bootstrap 2000x, cluster dua arah (saham x blok hari), fold setengah tahun, regime, BH q.
Dua run: `horizon=5` (blok 5 hari, embargo fold 10) dan `horizon=20` (kolom `ret2_daily.r20`, blok 20 hari, embargo fold 20; benchmark pasar = rata-rata `r20` semua saham hari itu). Entry tetap VWAP t+1, biaya satu kali round-trip untuk kedua horizon. `HURDLE_NET` 0,5% per transaksi dan ambang `MIN_N`/`MIN_DAYS` (100 sinyal, 150 hari bersinyal) tidak diubah untuk horizon 20.

## 5. Kriteria lulus (sama dengan uji broker)
Pada scope `liquid`, tag lulus bila `research.strength()` melaporkannya: interval bawah edge neto biaya > 0 DAN q_net < 0,05 (dua horizon) DAN >= 70% fold
setengah tahun positif, `n >= 100` dan >= 150 hari bersinyal (`MIN_DAYS`), serta bertahan di kontrol sektor + momentum dan cluster dua arah.
Dua kalimat vonis tetap dipisah: **ada sinyal sebelum biaya?** dan **membayar setelah biaya?** (`research.layers`).

## 6. Keputusan sesudah hasil (ditetapkan sekarang)
- Lulus penuh -> kandidat; bekukan, mulai forward-test (bagian 7), halaman saham boleh menyebut "diuji" dengan angkanya.
- Ada sinyal sebelum biaya tapi tidak membayar -> tampil sebagai data deskriptif dengan label hasil uji; tidak ada klaim.
- Selain itu -> jumlah pemegang tetap deskriptif, label "diuji, tidak ada bukti". Tidak ada saran beli/jual/hindari di kasus mana pun (`narrative.FORBIDDEN`).
- Sampai ada hasil, label di web tetap **Not tested**.

## 7. Forward-test
`FORWARD_SINCE` = bulan pertama setelah commit pembekuan (laporan yang diumumkan sesudahnya). Bukan `VG_FORWARD_SINCE` (4 Sep): aturan ini ditulis dengan data
2023-2026 di depan mata, jadi periode itu in-sample. Ringkasan mingguan seperti `research-retail` hanya bila lulus.

## 8. Diagnostik (BUKAN kriteria lulus; dilaporkan apa adanya)
- Komposisi kuintil terbawah: apakah memilih saham kecil, sepi, atau sektor tertentu.
- Sebaran `chg` per `holders_basis` dan per bulan; berapa saham yang dibuang filter 50%.
- Hanya data sebelum pergantian templat; hanya `jumlah_pemegang_saham`; hanya `pemilik_sid` (kekuatan hasil tidak boleh bergantung pada satu basis).
- Korelasi peringkat bulanan `chg` terhadap return maju (versi kontinu), dengan bootstrap per bulan.
- Konsistensi data: `holders` laporan bulan M vs `holders_prev` laporan M+1 (selisih = data diperbarui/koreksi).
- Daya uji: dengan hanya ~37 potongan lintas-saham bulanan, efek kecil bisa tidak terdeteksi. "Tidak terbukti" BUKAN "terbukti tidak ada".

## 9. Aturan proses
- Tidak ada kueri return per kelompok sinyal sebelum commit pembekuan. Menjalankan `holders_research.py` sebelum itu dihitung sebagai membuka data.
- Perbaikan bug parser sebelum pembekuan boleh, dicatat di sini dengan tanggal; sesudahnya tidak.
- Jumlah saham, laporan, dan baris dibuang dilaporkan sebelum return dibuka (cek cakupan, bukan hasil).

## Keputusan pemilik (18 Nov 2026)
- **D1 = (b):** horizon 5 dan 20 hari, 6 pengujian bersama. Pekerjaan teknisnya SELESAI sebelum pembekuan (belum di-commit saat draf ini ditulis): `research.py`
  (`HORIZONS`, `_for_horizon`, `block_for`, `embargo_for`, `run(horizon=)`), `ret2_daily.r20` di `outcomes2.py` dan skema. Query horizon 5 identik karakter demi
  karakter dengan sebelumnya (dicek terhadap salinan SQL sebelum perubahan dan ada tesnya); jalur non-5-hari diuji asap read-only di Postgres VPS dengan sinyal
  sintetis tanpa hipotesis (horizon 10 lewat `r10`). Sudah di-deploy dan `vg backfill-outcomes2` dijalankan 18 Nov: `r20` terisi untuk 1.195.763 dari 1.204.090 baris ber-`r5` (sisanya 20 sesi terakhir dan saham yang berhenti diperdagangkan dalam 20 sesi; catatan survivorship untuk bagian 8).
- **D2:** "datar" = kuintil 2-4 dari return 20 sesi (sesuai usulan).
- **D3:** buang `|chg| >= 50%` dari semua kelompok, jumlahnya dilaporkan (sesuai usulan).
- Catatan penerapan D1 yang perlu persetujuan eksplisit: karena BH q dihitung per run, "6 pengujian bersama" saya terapkan sebagai ambang `q_net < 0,05` per run.

## Catatan perbaikan parser sebelum pembekuan (aturan bagian 9: dicatat dengan tanggal)
- **18 Nov 2026 (belum ada return yang dibuka):** laporan BALI untuk Feb 2026 mengisi sel "Pemilik SID" dengan jumlah SAHAM (3.492.522.500), bukan jumlah pemegang. Angka itu
  melampaui kolom INT dan menghentikan satu chunk backfill. Perbaikan: batas kewajaran `MAX_HOLDERS = 50.000.000` di `freefloat.parse_lbre` (angka lebih besar membuat seluruh blok pemegang
  `None`, bagian free float tetap), dan setiap pengumuman disimpan dalam savepoint sehingga satu baris yang ditolak database dihitung sebagai galat tanpa menghentikan hari itu.
  Dampak pada uji: laporan seperti itu keluar dari semua kelompok (jumlahnya sudah dilaporkan lewat filter `holders > 0` dan `coverage`); tidak ada ambang sinyal yang berubah.
