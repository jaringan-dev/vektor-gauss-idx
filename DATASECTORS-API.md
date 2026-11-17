# Analisa DataSectors API (datasectors.com)

Diperiksa 17 Nov 2026: spesifikasi OpenAPI (`https://api.datasectors.com/openapi.json`, 105 endpoint), dua panduan
`/api/docs/*`, dan ±21 panggilan contoh memakai key pemilik. Dashboard (`datasectors.com/dashboard`) belum dibuka karena perlu login.
Pendamping [SECTORS-API.md](SECTORS-API.md) (vendor lain: sectors.app) dan [INVENTARIS-SUMBER-DATA.md](INVENTARIS-SUMBER-DATA.md).

Status: **catatan riset**. Belum ada kode, kolektor, atau tabel. API key tidak disimpan di repo.

---

## Ringkasan

- Ini API data umum (saham AS, kripto, forex, kalender ekonomi, indikator teknikal). Yang khusus Indonesia hanya
  **harga IDX** (`/api/chart-saham`), **fundamental emiten** (`/api/stocks/v2/*`, label BETA) dan **kalender ekonomi `countryCode=ID`**.
- **Kuota nyata di paket pemilik: 20 panggilan/hari**, reset 00:00 UTC (07:00 WIB). Angka ini dari body respons 429:
  `{"error":"Daily quota exceeded","quota":{"used":20,"limit":20,...}}`. Header `ratelimit-policy: 100;w=60` dan tabel di docs
  (Free 100/hari) sama-sama tidak sesuai.
- Sumber datanya kemungkinan dijual ulang. Format fundamental (`secId`, `_t: "KeyRatios"`) sama dengan MSN Money, dan format harga
  (`chartbit`, `soxclose`, `freq_analyzer`) mirip Stockbit. Syarat lisensi perlu dicek sebelum ada yang tampil di web.
- **Smart money di DataSectors = portofolio 13F investor AS** ("guru": Buffett, Dalio, Burry, dll.), tanpa data IDX. Lihat §3.

## 1. Endpoint yang relevan untuk Vektor Gauss

| Endpoint | Isi (dicek) | Nilai untuk VG |
|---|---|---|
| `GET /api/chart-saham/{symbol}/daily?from&to&limit=0` | OHLCV harian, `foreignbuy`/`foreignsell` (Rupiah), frekuensi, `shareoutstanding`. Riwayat ada sejak minimal 2019; 2015 kosong. Harga **disesuaikan untuk split dan rights**. `foreignflow` kumulatif, bukan harian. | Pembanding / cadangan `price_bars` (§2) |
| `GET /api/chart-saham/{symbol}/1m` (juga 5m…4h) | Bar per menit, ada sejak minimal 2023. `foreign_buy`/`foreign_sell` **selalu 0** di sampel. | Kecil: VG sudah punya `trade_flow_1m` dari tape |
| `GET /api/stocks/v2/key-ratios?symbol&market=id-id` | BBCA: 45 periode tahunan + kuartalan (EPS, BVPS, ROE, margin, DER, payout, PER, PBV, PSR, P/CF), rata-rata industri 16 periode, rata-rata 3/5 tahun. | Fundamental belum ada di VG |
| `GET /api/stocks/v2/equities` | Laporan tahunan sejak 1997, beta, ringkasan kepemilikan, estimasi analis. | Sama |
| `GET /api/stocks/v2/insights` | Perbandingan dengan peer/industri (valuasi, earnings, growth, health); kalimat dalam bahasa Indonesia. Ada "Analyst rating" Buy/Hold/Sell: **tidak boleh tampil** (AGENTS.md §5). | Sama |
| `GET /api/calendar?countryCode=ID` | Contoh: BI Rate 18 Nov 2026, konsensus 5,75%, previous, volatility. `timezone=Asia/Jakarta` ditolak, pakai UTC. | Konteks makro di `/calendar` |

Tidak relevan: `/api/news/*` (cari "BBCA" = 0 hasil), dividen/split/IPO events (100 event Nov 2026, tidak ada emiten ID), kripto,
forex, 79 endpoint indikator teknikal (VG menghitung sendiri dari data tersimpan), dan `smartmoney`/`investors` (§3).

Catatan fundamental: data **bukan point-in-time** (angka bisa direvisi, tanggal terbit tidak selalu ada), jadi tidak bisa langsung
dipakai di backtest tanpa menanggung bias lookahead.

## 2. Perbandingan `chart-saham` daily dengan `price_bars` (17 Nov 2026)

Sampel: BBCA, BBRI, BMRI, TLKM, BUMI, GOTO, 2 Jan 2020 sampai 17 Nov 2026, dibandingkan dengan `price_bars` + `price_adj` di VPS
(hanya baca). Sembilan saham lain (ADRO, BMHS, SDRA, LMPI, DSSA, RAJA, MLPT, ENRG, VKTR) kena 429 karena kuota habis.

| Aspek | Temuan |
|---|---|
| Hari bursa | Identik (1.657 hari; GOTO 1.101 sejak IPO). Tidak ada hari yang hanya ada di satu sumber. |
| 2023 sampai sekarang | 5.532 saham-hari: close, high, low, volume, nilai, frekuensi **identik** (di luar pembulatan float32). Satu selisih open (BBCA 16 Okt 2026: DS 5825 = high, IDX 5175 = harga pre-opening). |
| Penyesuaian | Harga DS = harga IDX × `split_factor` (BBCA split 2021, BMRI). BBRI sebelum ex-date rights Sep 2021: DS ≈ ×0,9755; `adj_factor` VG tidak punya jenis rights. Hasil penyesuaian DS dibulatkan ke rupiah utuh. Dividen tidak disesuaikan. |
| 2020–2022 | Nilai beda di 571 saham-hari, median 0,0006%, 90% < 0,02%. Tidak ada beda nilai sejak 2023. |
| Kesalahan DS | Frekuensi 21 Sep 2022 ±30% lebih rendah di keenam saham. Volume BBCA 4 Jan 2021 = 353 jt (nilai ÷ harga ≈ 48 jt). BUMI 20 Mar 2020 volume dan nilai −23%. |
| Open | `price_bars.open` = 0 di hari tanpa pre-opening (BUMI 1.197 hari, Maret 2020). DS selalu mengisi open, sering = `prev`. |
| Presisi | Volume dan nilai di DS float32 (±7 digit), mis. 584.259.776 vs 584.259.800. |

Kesimpulan sementara: layak sebagai **pembanding** harga harian saham likuid. Tidak bisa menggantikan IDX sebagai sumber utama
(harga sudah disesuaikan, float32, tanpa nonreg/bid-offer/listed shares/remarks), dan kuota 20/hari tidak cukup untuk ~900 saham.

Belum diverifikasi: saham tidak likuid dan saham dengan split/rights 2025–2026; apakah penyesuaian rights berdampak pada VG
(return v2 memakai `prev` IDX, seharusnya sudah mencakup, belum dibuktikan).

## 3. Cara DataSectors membaca "smart money"

Sumber: `GET /api/docs/smartmoney` dan `GET /api/docs/investor-activity` (keduanya bisa dibuka tanpa key), plus deskripsi di OpenAPI.
Belum ada panggilan langsung ke endpoint smartmoney karena kuota hari ini habis.

### Data dasar
- Universe = **"guru" investor AS** yang melapor 13F ke SEC. Contoh slug: `warren-buffett`, `bill-ackman`, `ray-dalio`,
  `michael-burry`, `george-soros`, `ken-griffin` (15 contoh; daftar lengkap dari `/api/stocks/investors/list`).
- Semua ticker contoh berakhiran `.US`. **Tidak ada indikasi data IDX.** Belum dicek apakah daftar investor memuat nama Indonesia (1 panggilan).
- Granularitas **kuartalan**: `report_date` harus akhir kuartal (03-31, 06-30, 09-30, 12-31). Di contoh, `trade_date` "transaksi" juga
  akhir kuartal, jadi "trade" = selisih kepemilikan antar dua laporan 13F, bukan transaksi nyata. Laporan 13F terbit sampai
  45 hari setelah kuartal berakhir; docs tidak menyebut jeda ini.

### Tiga metode

1. **`guru-consensus`** (konsensus): untuk daftar guru yang dipilih pengguna, cari saham yang dipegang **2+ guru** di satu
   `report_date`. Output `guru_count`, `total_value`, `avg_portfolio_ratio` (rata-rata bobot saham itu di portofolio tiap guru).
   Docs menyebutnya "strong signal of quality and potential"; tidak ada uji yang dirujuk.
2. **`guru-performance`** (kinerja): untuk top-N holding satu guru, hitung `unrealized_pnl = (current_price − avg_buy_price) × shares`,
   `win_rate` (holding untung / total), `weighted_avg_return`, best/worst performer. 13F tidak melaporkan harga beli, jadi
   `avg_buy_price` adalah estimasi; caranya tidak dijelaskan. Contoh di docs tidak konsisten: AAPL `current_price` 278,84 dengan
   `last_price_update` 2024-06-30.
3. **`institutional-flow`** (fase akumulasi/distribusi): dalam rentang tanggal, jumlahkan nilai beli dan jual satu guru,
   `buy_ratio = buy_value / (buy_value + sell_value)`, lalu beri label dengan ambang tetap:

   | Fase | Aturan di docs |
   |---|---|
   | ACCUMULATION | buy ratio > 60% |
   | MILD_ACCUMULATION | 50–60% |
   | NEUTRAL | 45–55% |
   | MILD_DISTRIBUTION | sell ratio 50–60% |
   | DISTRIBUTION | sell ratio > 60% |

   Tambahan `conviction_level` (HIGH, …) dan `market_sentiment` (BULLISH/BEARISH) dari fase yang sama.

### Catatan kritis
- Ambang tumpang tindih: 50–55% masuk NEUTRAL sekaligus MILD_ACCUMULATION / MILD_DISTRIBUTION.
- Contoh respons: 35 beli vs 65 jual dihitung per **jumlah** trade, tapi rasio 13/87 per **nilai**. Fase memakai nilai, sehingga
  satu penjualan besar menentukan label.
- `market_sentiment` menyimpulkan arah **pasar** dari penjualan satu orang; tidak ada dasar yang ditunjukkan.
- Tidak ada pengukuran apakah fase atau konsensus mendahului return; semuanya ambang tetap. Menurut AGENTS.md §5, versi VG
  dari ide ini harus berlabel **Not tested** sampai diuji lewat `research.py`, dan kata "bullish/strong signal" tidak boleh dipakai.

### Padanan di Vektor Gauss (ide, **Not tested**)
VG sudah punya data kepemilikan dan aliran yang lebih rapat daripada 13F kuartalan:

| Konsep DataSectors | Padanan data VG | Status |
|---|---|---|
| Portofolio guru (13F kuartalan) | `ownership_monthly` (KSEI, bulanan, per kategori investor lokal/asing); `disclosure_holdings` (pemegang ≥5% dan direksi/komisaris, per nama, dengan tanggal transaksi dan harga) | Data ada; tag `KSEI2-*`, `INSIDER2-*`, `SUBSTANTIAL2-*` sudah ada |
| `guru-consensus` | Banyak pelapor berbeda di `disclosure_holdings` yang menambah posisi di saham yang sama dalam satu jendela | Belum ada; ide |
| `institutional-flow` buy ratio | Rasio nilai beli broker asing/institusi terhadap total di `broker_flows_full` per jendela 5/20 sesi | Mirip komponen yang ada; ambang 60% versi DS tidak dipakai tanpa uji |
| `guru-performance` (harga beli vs harga kini) | Harga rata-rata beli broker dari `broker_inventory.buy_avg` / `broker_levels.avg_price` dikumulatifkan → posisi untung/rugi per broker | Belum ada; perlu cek kelengkapan `broker_inventory` dulu |

Pengujian apa pun memakai data yang sudah tersimpan (tanpa kuota feed) dan kerangka `research.py` / `edge_inference.py`
(selisih terhadap pasar, biaya, koreksi uji ganda, kontrol sektor + momentum).

## 4. Langkah berikutnya (belum dikerjakan)

- [ ] Setelah 07:00 WIB: 9 saham sisa perbandingan §2 (9 panggilan).
- [ ] 1 panggilan `/api/stocks/investors/list`: pastikan tidak ada investor Indonesia sebelum smart money DataSectors dicoret.
- [ ] Putuskan apakah fundamental layak jadi kolektor kuartalan (~900 panggilan per kuartal = 45 hari dengan kuota 20/hari; perlu paket lain).
- [ ] Cek syarat penggunaan/lisensi DataSectors sebelum ada data yang tampil di web.
- [ ] Rotasi API key (key sempat ditempel di chat 17 Nov).
