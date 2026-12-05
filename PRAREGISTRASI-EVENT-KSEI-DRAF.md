# Pra-registrasi (DRAF): apakah HARI data kepemilikan bulanan menjadi publik (KSEI, laporan free float) adalah titik masuk yang berbeda?

Tanggal draf: 21 Nov 2026. Status: **DRAF, belum beku. Not tested.** Tidak boleh dibekukan selama mode observasi
(`OBSERVATION-CHECKLIST.md` §1): paling cepat sesudah evaluasi forward pertama (paling awal 15 Feb 2027). Tidak mengubah engine, ruleset, atau
`outcomes2.py`; kelak berjalan sebagai modul riset terpisah di atas tabel yang sudah tersimpan.

## Latar: apa bedanya dengan tag KSEI2 / FLOAT2 yang sudah ada
- `KSEI2-INST-AKUM` / `KSEI2-RITEL-EXIT` (`engine._classify`) menyala **setiap hari** selama perubahan 3 bulan melewati
  `engine.KSEI_TREND_BAND` (0,5 poin persen): satu kenaikan kepemilikan institusi menghasilkan puluhan baris berturut-turut (164.637 baris
  in-sample). Di `research_v1` (21 Nov 2026) edge-nya +0,10% sesudah kontrol, bersih -4,27% (all) / -1,13% (liquid).
- `FLOAT2-ASING-PADAT` membaca aliran broker asing 5 hari terhadap free float sungguhan; informasinya harian, bukan kedatangan laporan.
- Draf ini menanyakan hal lain: **kejadian = sesi pertama sebuah bulan baru menjadi tersedia** (satu kejadian per saham per bulan per sumber).
  Bila informasi kepemilikan berharga, reaksinya diharapkan di sekitar hari datanya publik, bukan tersebar di 60 hari tag harian.
- Tidak tumpang tindih dengan uji jumlah pemegang saham (`PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md`, beku 20 Nov 2026): `holders`,
  `holders_prev` dan `holders_basis` tidak dipakai di sini.

## Ketersediaan (aturan terpenting)
Sebuah bulan hanya boleh dipakai pada sesi t bila sudah publik sebelum 08:00 WIB sesi t+1, PERSIS dengan aturan engine (tidak ditulis ulang;
modul riset memanggil atau menyalin query dari sumbernya beserta test yang membandingkan keduanya):
- **KSEI** (`ownership_monthly`, `engine._ksei_metrics2`): `fetched_at` ≤ 08:00 WIB t+1, ATAU untuk bulan yang dimuat belakangan lewat
  backfill, `month_end + engine.KSEI_PUBLISH_LAG_DAYS` (7 hari) ≤ t. Lag 7 hari itu asumsi dari dua bulan live (5 dan 6 hari); status pagi
  memeriksanya tiap bulan (`KSEI lag`). Sensitivitas: lag 10 hari.
- **Free float** (`free_float_monthly`, `engine._free_float`): `first_announced_at` (waktu WIB pengumuman IDX) ≤ 08:00 WIB t+1, laporan
  `consistent`, umur ≤ `engine.FREE_FLOAT_MAX_AGE_DAYS`, dan tanpa aksi korporasi sesudah `month_end`.
- **Masalah data yang harus beres sebelum pembekuan** (dicek 21 Nov 2026): 53 baris `free_float_monthly` punya `month_end` SESUDAH tanggal
  pengumumannya (mis. `month_end` 2026-11-30 yang diumumkan 10-13 Nov 2026), dan satu baris KAEF ber-`month_end` 2027-08-31 (diumumkan
  5 Feb 2026). Kemungkinan parser salah membaca bulan laporan. Untuk uji ini kejadian ditanggali dengan `first_announced_at`, bukan
  `month_end`; baris yang `month_end`-nya > tanggal pengumuman + 31 hari dikeluarkan dan dihitung.

## Definisi (usulan, ditetapkan saat pembekuan)
- **Kejadian KSEI-INST** pada sesi t = sesi pertama bulan baru M tersedia, dan porsi institusi lokal naik ≥ `engine.KSEI_TREND_BAND` dari
  bulan M-1 (perubahan SATU bulan, tanpa melintasi lonjakan scripless: `engine.SCRIPLESS_JUMP`, sama dengan KSEI2).
- **Kejadian KSEI-ASING**: sama, untuk porsi asing (`foreign_total`).
- **Kejadian FLOAT-TURUN**: sesi pertama laporan free float baru tersedia, dan `free_float_pct` turun ≥ 1 poin persen dari laporan sebelumnya
  (saham berpindah dari publik ke pemegang ≥ 5% / pengendali), tanpa aksi korporasi di antaranya.
- **Pembanding**: saham pada sel ukuran x likuiditas yang sama pada hari yang sama, tanpa kejadian (leave-out, `research.py`), plus kontrol sektor
  + momentum 5 hari + kekuatan relatif 20 hari.
- **Entri dan return**: VWAP sesi t+1 (dasar `outcomes2.py`, tidak berubah); horizon 5 dan 20 sesi.

## Ukuran posisi dinamis dan biaya
- Bukan nominal tetap Rp100 juta (`research.QTY_IDR`). Ukuran order kejadian = `min(Rp250 juta, 1% x median nilai transaksi 20 sesi sebelum t)`;
  di bawah Rp10 juta kejadian dikeluarkan (tidak bisa dieksekusi dengan wajar) dan dihitung.
- Biaya = `research.round_trip_cost(harga, nilai hari itu, ATR, qty=ukuran di atas)`: komisi `research.FEE` + satu tick + dampak akar-kuadrat
  `research.KAPPA`. Karena ukuran ikut likuiditas, partisipasi kira-kira tetap (±1% nilai harian), sehingga dampak tidak lagi menghukum saham
  kecil secara tidak proporsional seperti order tetap Rp100 juta.
- Dilaporkan juga: hasil dengan Rp100 juta tetap (pembanding langsung dengan `research_v1`) dan kapasitas (total rupiah yang bisa
  ditempatkan per bulan).

## Periode dan hipotesis
- In-sample untuk pengembangan: kejadian 2019-01-01 .. 2024-12-31; validasi in-sample: 2025-01-01 .. 2026-11-06; forward: kejadian sejak
  tanggal pembekuan (tidak pernah sebelum 2026-11-09). Embargo `research.embargo_for(H)` di setiap batas.
- **H-EV(sumber, H)**, 3 sumber x 2 horizon = 6 uji, koreksi Holm pada alfa keluarga 0,05: return bersih rata-rata kejadian dikurangi
  pembanding > `research.HURDLE_NET` (0,5%), interval bootstrap blok di atas 0, ≥ 70% half-year positif.
- **Syarat jumlah**: blok efektif ≥ `research.MIN_EFF_BLOCKS` (30) per sumber, dihitung pada hari kejadian. Kejadian bulanan bergerombol di
  awal bulan (KSEI) dan tanggal 5-12 (laporan free float), jadi blok efektif jauh lebih kecil dari jumlah kejadian: laporkan keduanya; bila < 30,
  verdict "too little data", bukan dilonggarkan.

## Risiko yang diketahui
- **Asumsi lag KSEI**: bulan yang dimuat lewat backfill diberi tanggal tersedia `month_end + 7`; bila KSEI sebenarnya lebih lambat, kejadian
  in-sample terlalu awal (bias melihat masa depan). Sensitivitas lag 10 hari wajib; bila hasil berubah tanda, uji dinyatakan tidak andal.
- **Kejadian bergerombol** pada hari yang sama: pembanding sebaya ikut terkena kabar pasar hari itu; galat klaster saham x waktu wajib.
- **Uji ganda**: 6 uji primer; ambang dan sumber tidak boleh diganti sesudah melihat in-sample. Varian lain (ambang 1 poin persen, horizon 10)
  hanya eksplorasi dan diberi label begitu.
- **Data laporan free float** berasal dari PDF emiten (`freefloat.py`); laporan koreksi (`is_correction`) memakai `first_announced_at`
  laporan pertama, sehingga revisi tidak memajukan tanggal kejadian.
