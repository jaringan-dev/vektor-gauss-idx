# Pra-registrasi (DRAF): di antara saham yang sedang uptrend, apakah yang menunjukkan tanda akumulasi memberi return lebih baik daripada yang tidak?

Tanggal draf: 20 Nov 2026. Status: **BEKU oleh commit yang memuat versi ini** (izin pemilik 20 Nov 2026: "commit, tulis kode dan test"). Return fitur di bawah baru
dihitung sesudahnya, dan hash commit pembeku dicatat di hasil (`ANALISIS-AKUMULASI-UPTREND.md`). Uji ini retrospektif: bukan dasar sinyal.
Istilah di situs (selaras `AGENTS.md` bagian 5): "Uptrend with accumulation signs", deskriptif, berlabel **Not tested** sampai ada hasil; tanpa kata saran.

## Latar dan batas pertanyaan
- Versi paling sederhana sudah ada dan sudah diuji: tag `MARKUP` (harga 5 hari naik dan asing net beli seminggu, `engine._classify`). Di `research_v1` keunggulannya
  +0,24% sebelum kontrol menjadi -0,18% sesudah kontrol sektor dan momentum: tag itu hanya menangkap momentum.
- Karena itu uji ini **tidak** bertanya "apakah saham naik yang diakumulasi akan naik lagi" (itu menguji momentum). Pertanyaannya: **di antara saham yang sama-sama
  uptrend pada hari yang sama, apakah yang punya tanda akumulasi lebih baik daripada yang tidak punya?** Momentum ada di kedua lengan, sehingga selisihnya adalah
  sumbangan tanda akumulasi.
- Tanda akumulasi yang dipakai adalah tanda yang **sudah tampil** di screener (`src/vg/web/evidence.py`: kotak "Accumulation signs agree"), dihitung ulang untuk
  sejarah. Dengan begitu hasil uji langsung berlaku untuk apa yang dilihat pengguna, dan filter deskriptif baru di screener memakai definisi beku yang sama.

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Hasil yang berkaitan: `MARKUP` (di atas); uji BPI 8 Nov (kuintil atas BPI 5 sesi tidak lebih baik dari kuintil bawah); uji zona (`ANALISIS-ZONA-EDGE.md`, tidak
  didukung); uji kelompok broker (`ANALISIS-KELOMPOK-BROKER.md`: tidak ada yang lolos; untuk asing, harga di ATAS biaya beli asing lebih buruk daripada di bawahnya
  pada pengembangan, tanda hilang di 2026; retail dan lokal tidak didukung); SMC x aliran asing dan retail flow (tidak didukung). Arah hasil-hasil itu membuat hasil
  negatif di sini cukup mungkin; ini dicatat sekarang dan tidak mengubah definisi.
- **Hitungan jumlah saja** (SELECT di VPS, 20 Nov 2026, tanpa return): hari-saham likuid (rata-rata nilai 20 sesi sebelumnya >= Rp5 M) per tahun dan yang punya
  tangga pembeli (`broker_levels` sisi B) / aliran broker (`broker_flows`): 2023 42.710 / 42.423 / 42.423; 2024 39.917 / 39.427 / 39.427; 2025 47.226 / 46.505 /
  46.505; 2026 (sampai 19 Nov) 49.857 / 45.052 / 46.387. `price_bars_adj` tersedia sejak 2020-01-02 (cukup untuk MA50 sejak 2023). **Belum ada return dari tag
  di bawah yang dihitung**, dan jumlah hari-saham per lengan juga belum dihitung.

## Definisi (beku setelah commit pembeku)
Semua dari tabel tersimpan (`price_bars`, `price_bars_adj`, `price_adj`, `broker_levels`, `broker_flows`, `tickers`, `corp_actions`, `index_bars`,
`market_breadth2`, `ret2_daily`); tanpa panggilan feed. Konstanta dipakai dari sumbernya, tidak ditulis ulang.
- **Harga, populasi, return, kontrol, periode, statistik**: sama dengan uji kelompok broker (`PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md`, beku `8139ff3`, kode
  `group_research.py`): populasi harian = rata-rata nilai transaksi 20 sesi sebelumnya >= `research.LIQUID_VALUE_IDR`; kejadian yang jendelanya `[t-20, t+H]` memuat
  ex_date `rights` atau `share_count_change` dikeluarkan; return dan pembanding mengikuti `research.load_series` (entri VWAP sesi t+1, selisih terhadap sel ukuran x
  likuiditas pada hari yang sama, leave-out, winsorisasi, kontrol sektor + perubahan harga 5 hari + kekuatan relatif 20 hari, biaya per sinyal model `research.py`);
  pengembangan 2023-01-02..2025-12-31, di luar sampel 2026-01-02..tanggal pembekuan; embargo `research.embargo_for(H)`.
- **Uptrend pada hari t** (harga disesuaikan, `price_bars_adj.close_adj`, hanya data sampai close t), ketiganya:
  1. `close_t > MA50_t` (rata-rata 50 close terakhir termasuk t);
  2. `MA20_t > MA50_t`;
  3. return 20 sesi `close_t / close_{t-20} - 1` di atas median populasi likuid pada hari t.
  (Angka 20/50 adalah konvensi umum, ditetapkan sekarang dan tidak disetel.)
- **Tanda akumulasi pada hari t**, jendela 5 sesi berakhir di t, persis seperti `evidence.read` (tanpa HAKA dan retail-divergence, yang tidak punya sejarah 2023):
  - **A-BPI**: BPI dari tangga yang dijumlahkan per broker selama jendela (`bpi_window`, rumus `engine.scoring.bandar_power`) >= `evidence.BPI_PTS` (0,10), dengan
    >= `bpi_window.MIN_DAYS` (4) sesi bertangga;
  - **A-BUYER**: pembeli teratas jendela termasuk 3 pembeli teratas harian pada >= `evidence.BUYER_DAYS` (3) sesi (syarat cakupan sama dengan A-BPI);
  - **A-NET**: ada broker yang net beli (`broker_flows`) sesuai `patterns.is_persistent` (>= `patterns.NET_MIN_DAYS` sesi net beli, >= `patterns.MIN_DAYS` sesi
    berdata, net positif, porsi >= `patterns.NET_MIN_SHARE` dari nilai transaksi jendela).
- **Peringatan pada hari t** (salah satu cukup), seperti `evidence.read`: wash (`engine.is_wash` pada hari t, tag `AKUM-NETRAL-WASH`); hari crossing (porsi nilai
  pasar nego hari t >= `patterns.CROSSING_SHARE`); jual terkonsentrasi (BPI 5 sesi <= -`evidence.BPI_PTS`).
- **Lengan** (hanya hari-saham uptrend, tanpa peringatan, dengan cakupan data tanda lengkap):
  - `UP-ACC` = >= 2 dari 3 tanda akumulasi;
  - `UP-NONE` = 0 dari 3 tanda;
  - hari dengan tepat 1 tanda tidak masuk uji primer (dipakai di S1).
  Satu hari-saham = satu kejadian (tag harian, seperti uji sebelumnya); tumpang-tindih jendela ditangani blok bootstrap.

## Hipotesis primer (dua, satu per horizon, koreksi Holm pada alfa keluarga 0,05)
**H-UA(H), H = 5 dan 20 sesi**: **D_H = (selisih return bersih rata-rata `UP-ACC`) - (selisih return bersih rata-rata `UP-NONE`) > 0**, sesudah kontrol dan biaya.
- Interval 95% D_H lewat bootstrap blok berpasangan per hari (`smc_research.paired_diff` / `diff_report`, blok = `research.block_for(H)`), galat terklaster saham x
  waktu (`research.two_way`) dilaporkan per lengan.
- **Tanda akumulasi menambah di atas uptrend (retrospektif)** bila: batas bawah interval D_H pada pengembangan > 0, **dan** D_H di luar sampel > 0 dengan p satu sisi
  di bawah ambang Holm (urutkan kedua p; 0,05/2 lalu 0,05), **dan** blok efektif tiap lengan >= `research.MIN_EFF_BLOCKS` di kedua periode. **Tidak didukung** bila
  interval pengembangan memuat 0 atau di bawah 0. Selain itu: **sebagian**.
- **Batas yang diketahui untuk H = 20:** 2026 hanya sekitar 215 sesi, jadi di luar sampel paling banyak sekitar 10 blok 20 sesi (< 30). H = 20 karena itu paling
  tinggi **sebagian** secara retrospektif; bila pengembangan dan tanda di luar sampel mendukung, langkah berikutnya adalah uji ke depan terpisah (seperti
  `PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md`), bukan klaim.
- **Layak disebut di situs sebagai hasil uji** (tooltip kotak screener boleh menyebut angka) hanya bila didukung **dan** batas bawah interval selisih bersih lengan
  `UP-ACC` terhadap pembanding > `research.HURDLE_NET` (0,5%) pada pengembangan **dan** titik estimasinya > 0 di luar sampel. Selain itu kotak tetap deskriptif dan
  tooltip menyebut "diuji, tidak ada bukti" atau "sebagian" dengan tanggal uji.

## Uji sekunder (eksploratif, tanpa lulus/gagal; q-value BH, ambang `research.Q_MAX`)
- S1 dosis: tepat 1 tanda vs `UP-NONE`, dan 3 tanda vs `UP-NONE`.
- S2 tiap tanda sendiri (A-BPI, A-BUYER, A-NET) vs `UP-NONE`.
- S3 `UP-ACC` terhadap pembanding saja (tanpa lengan `UP-NONE`): apakah lengan itu sendiri menutup biaya.
- S4 tanpa syarat uptrend: >= 2 tanda vs 0 tanda pada semua hari-saham likuid (apakah tanda akumulasi berarti di luar uptrend).
- S5 akumulasi menurut kelompok: "pembeli utama" asing atau lokal (`group_research`, tersil teratas `share_G`) sebagai ganti tiga tanda.
- S6 replikasi 2026 saja dengan `broker_flows_full` untuk saham yang tersedia (kemungkinan "too little data").
- Sensitivitas (dilaporkan, bukan dipilih): ambang BPI 0,05 dan 0,15; uptrend tanpa syarat 3; MA 10/30; jendela tanda 10 sesi. Tidak ada varian yang menggantikan
  definisi beku.

## Keterbatasan (dinyatakan sebelum hasil)
Tangga hanya top 25 per sisi (BPI dan pembeli teratas adalah batas bawah); pengelompokan menurut rumah broker, bukan nasabah; dua tanda (A-BPI, A-BUYER) dibaca dari
tangga yang sama sehingga tidak independen; HAKA dan retail-divergence dari kotak screener tidak ikut (tidak ada sejarah), jadi kotak di situs memakai 5 tanda
sedangkan uji memakai 3; bias penyintas; rights dikeluarkan bukan disesuaikan; sektor = klasifikasi sekarang; riwayat broker hanya sejak 2023 (satu rezim utama);
kontrol momentum `research.py` (perubahan 5 hari dan kekuatan 20 hari, tersil) tidak sama persis dengan definisi uptrend, sehingga sisa momentum di dalam lengan
mungkin ada (keduanya uptrend, jadi efeknya pada D kecil); dua hipotesis dan sekitar sepuluh sekunder: Holm dan BH mengurangi tetapi tidak menghapus risiko temuan
palsu; hasil retrospektif dan bukan saran. Hasil negatif hanya berarti formula beku ini tidak lolos.

## Keputusan pemilik (20 Nov 2026)
Pemilik menerima usulan draf: **K1** uptrend = tiga syarat (close > MA50, MA20 > MA50, return 20 sesi di atas median); **K2** `UP-NONE` = 0 tanda;
**K3** horizon 5 dan 20 sama-sama primer dengan Holm.

## Proses
1. K1-K3 dijawab (di atas). 2. Commit berkas final (dengan izin pemilik) = pembekuan; catat hash. 3. Kode `uptrend_research.py` + `vg
research-uptrend` + test (data sintetis, tanpa look-ahead, hand-checkable), mengikuti pola `group_research.py` (tag lewat SQL, `smc_research.diff_report`); fungsi
tanda dibagi dengan screener sehingga filter dan uji memakai definisi yang sama. Sebelum run hanya boleh dilihat jumlah baris per lengan. 4. Satu run penuh
`--reps 2000 --sensitivity --save` (snapshot `uptrend_edge_research_v1`), tanpa feed, di luar jendela EOD. 5. Hasil apa adanya (termasuk negatif) di
`ANALISIS-AKUMULASI-UPTREND.md` dan satu baris di `RINGKASAN-PENGUJIAN.md`. 6. **Filter deskriptif di screener** ("Uptrend with accumulation signs": uptrend + >= 2
tanda + tanpa peringatan, label Not tested) boleh dikerjakan sejak pembekuan, terpisah dari hasil; tooltip-nya diperbarui setelah hasil keluar sesuai aturan
"layak disebut" di atas.
