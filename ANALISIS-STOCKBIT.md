# Analisa Stockbit — Broker Activity, Stock Activity, dan 7 fitur

*10 Nov 2026. Dilihat langsung di stockbit.com (akun user, sudah login) pada halaman **Broker Analysis → Broker Activity**
(broker XL) dan **Broker Analysis → Stock Activity** (BBCA), data sesi 10 Nov 2026. Dokumen ini hanya mendeskripsikan fitur
dan membandingkannya dengan Vektor Gauss (VG); tidak ada data Stockbit yang disalin ke VG.*

**Ringkasan.** Dari 7 fitur yang diminta, VG sudah punya datanya untuk 5 (Broker Summary, Broker Daily Activity, Shareholders
Composition, Holding Composition, Stock Insider) dan sebagian besar tinggal tampilan. Dua hal Stockbit **tidak bisa ditiru dengan
jujur memakai data gratis**: (1) garis *intraday* per broker (Broker Flow 1D / Broker Activity 1D) — butuh kode broker per transaksi,
yang tidak dibuka BEI sejak 2021 dan tidak ada di feed running-trade kita; (2) **Sankey pembeli→penjual** (Broker Distribution) —
siapa menjual ke siapa tidak ada di data mana pun yang kita punya; membaginya secara proporsional berarti mengarang pasangan.
Bonus yang murah: **Number of Shareholders** (jumlah pemegang saham bulanan) — VG sudah punya angkanya dari laporan LBRE.

Satu keputusan penting soal kuota (lihat §5): riwayat **broker lengkap** (`broker_flows_full`) baru 21 hari (sejak 13 Okt). Fitur
Broker Summary / Daily Activity / Distribution butuh riwayat itu, dan kuota arjum turun ke 1k/hari ≈ 6 Des 2026.

---

## 1. Halaman Broker Activity (sudut pandang satu broker)

| Bagian Stockbit | Isi | VG sekarang | Gap / catatan |
|---|---|---|---|
| Broker Activity Chart | Garis net kumulatif broker per saham sepanjang hari (09:00–16:14), pilih beberapa saham; rentang 1D/1W/1M/3M/YTD/1Y; filter Value/Lot, All/Foreign/Domestic investor, Regular/semua papan, tanggal | `/stalker` (`web/stalker.py`): satu broker → saham yang dibeli/dijual, jendela beberapa hari, filter asing | **1D intraday: tidak mungkin gratis** (tak ada kode broker per trade). 1W–1Y: bisa dari `broker_flows_full` (harian) — tetapi baru 21 hari riwayat |
| Top Buy / Top Sell | Per saham: mini-bar 7 hari, nilai, lot, frekuensi, harga rata-rata; toggle Net; centang baris → masuk grafik | `/stalker` tabel net per saham | Tambah: harga rata-rata (= nilai ÷ volume, sudah bisa), mini-bar 7 hari. **Frekuensi per broker** hanya ada untuk 25 broker teratas per sisi (`broker_levels`), tidak di `broker_flows_full` |

## 2. Halaman Stock Activity (sudut pandang satu saham) — 7 fitur

### 2.1 Broker Flow — **parsial**
- **Stockbit:** garis net kumulatif per broker (mis. ZP, AK, XL, YU, CC) intraday, ditumpuk dengan harga; 1D…1Y; Value/Volume;
  filter investor & papan; pilih broker.
- **VG:** `/inventory` (`web/inventory.py`: running net per broker dari `broker_flows_full`), grafik net per kelompok di `/stock`
  (`stock.py` ~99, F/D/ritel dari `broker_flows` + `broker_levels`).
- **Gap:** intraday (tidak mungkin, lihat ringkasan); garis harga di atas running net; pilihan broker bebas. Riwayat > 21 hari hanya
  dari `broker_flows` (top-20 net beli → hari ketika broker jadi net penjual **hilang**, bukan nol).
- **Usulan (P1):** di `/inventory` tambahkan garis harga (sumbu kanan) + rentang 1W/1M/3M; tandai hari tanpa data sebagai celah.

### 2.2 Broker Summary — **parsial**
- **Stockbit:** tabel lengkap Buy (kode, nilai, lot, avg) | Sell (kode, nilai, lot, avg) satu hari, navigasi tanggal, toggle Net,
  plus gauge **"Broker Action" Big Dist ↔ Big Acc**.
- **VG:** `/stock` hanya top-5 beli/jual hari terakhir (`broker_levels`, `stock.py` ~114); `brokermap` (avg per broker, hari terbaru);
  `range_summary` (`stock.py` ~449) ada tapi tidak dipakai untuk rentang pilihan user.
- **Gap:** tabel semua broker + pilih tanggal / rentang (data: `broker_flows_full` → semua broker, avg = nilai÷volume).
- **Gauge "Broker Action":** skor kotak hitam — rumusnya tidak dibuka. Padanan VG yang jujur sudah ada: **BPI** (`bpi3`/`bpi5`,
  rumus tertulis, `RENCANA-FASE-1` rev 3) + `overlap3`. Tampilkan BPI di atas tabel; **jangan** meniru gauge tanpa rumus.
- **Usulan (P1):** panel Broker Summary di `/stock` dengan pemilih tanggal + rentang 5/20 hari, semua broker, warna F/D, BPI di atas.

### 2.3 Broker Distribution — **parsial (dan sebagian tidak boleh ditiru)**
- **Stockbit:** diagram Sankey pembeli → penjual dengan nilai (mis. ZP 179 B mengalir ke CC/YU/BK/YP/XL), warna Domestic/BUMN/Foreign.
- **VG:** skor konsentrasi saja (BPI, CR3, `bkr_cr3`, tag `AKUM-NETRAL-WASH`, `web/bpi_window.py`).
- **Masalah kejujuran:** data per broker (total beli & total jual) **tidak** memuat pasangan transaksi. Sankey "ZP → CC 27 B" hanya
  bisa dibuat dengan data transaksi lengkap ber-kode broker (berbayar). Membagi beli ZP ke penjual secara proporsional = angka
  karangan. **Tidak dibangun.**
- **Usulan (P2):** bar sebaran: porsi beli dan porsi jual per broker (top-10 + "lainnya"), warna D / **BUMN** / F. Kategori BUMN
  belum ada — tambahkan grup di `broker_affiliation_groups` (CC Mandiri, NI BNI, OD BRI Danareksa, dll.; daftar perlu dicek).

### 2.4 Broker Daily Activity — **ada sebagian, sudut pandang berbeda**
- **Stockbit:** untuk satu saham + broker pilihan: kalender bulanan (net nilai, lot, avg per hari, hijau/merah), tabel
  Daily/Weekly/Monthly (net nilai, net lot, avg, harga penutupan, perubahan) setahun, total bulan (net nilai, net lot, avg).
- **VG:** `/stalker` (broker → saham), `/inventory` (saham → running net broker). Belum ada kalender saham×broker dan agregasi
  mingguan/bulanan.
- **Data:** `broker_flows_full` lengkap sejak 13 Okt; sebelumnya `broker_flows` (top-20 net beli, 917 hari sejak 2023) +
  `broker_levels` (top-25 bruto per sisi) — hari net-jual broker kecil sering tidak terlihat → kalender harus menulis "tidak ada data",
  bukan 0.
- **Usulan (P1):** tab di `/inventory`: kalender + tabel harian/mingguan/bulanan untuk (saham, broker); avg = nilai÷volume.

### 2.5 Shareholders Composition — **ada**
- **Stockbit:** pilih bulan; All Scripless / Local / Foreign; total saham scripless; bar Scrip vs Scripless dan Retail vs Institution;
  kategori (Mutual Funds, Individual, Others, Pension Funds, Insurance, Institutional Banking, …) dengan % bulan lalu → bulan ini.
- **VG:** `ownership_monthly` (9 kategori lokal/asing dari KSEI), `_own_panel.html`, `/balance`.
- **Gap kecil:** ringkasan Retail vs Institution dan panah % bulan-ke-bulan per kategori (data ada).
- **Catatan data:** Stockbit menampilkan BBCA Okt 2026 **Scrip 57,45% / Scripless 42,55%** — angka yang aneh untuk BBCA dan
  tampaknya artefak KSEI yang sama dengan bug yang VG temukan (`vektor-gauss-ksei-scripless-artifact`: lompatan `scripless_pct`).
  VG v2 sudah menjaganya (`SCRIPLESS_JUMP`); grafik v1/`/balance` belum. **Usulan (P1):** tandai bulan berlompatan di grafik.
- **Usulan (P2):** baris Retail vs Institution + delta per kategori di `_own_panel.html`.

### 2.6 Holding Composition (Scripless) — **parsial**
- **Stockbit:** Local vs Foreign % sekarang + bar bertumpuk bulanan 1 tahun; tab All/Local/Foreign.
- **VG:** angka scripless/asing ada di `ownership_monthly`; ditampilkan sebagai satu kalimat (`_own_panel.html` ~25).
- **Usulan (P1, murah):** bar bertumpuk 12 bulan Local/Foreign di `/stock`, bulan berartefak scripless diberi tanda.

### 2.7 Stock Insider — **ada, dengan bug P0**
- **Stockbit:** tabel setahun: tanggal, nama + peran (Direksi/Komisaris), aksi + perkiraan nilai, perubahan (% & lembar), sebelum →
  sesudah, harga, broker, tipe, **Tujuan**, sumber; filter sumber IDX / KSEI dan jenis aksi.
- **VG:** `disclosure_filings` + `disclosure_holdings` (formulir via IDX, `is_insider`, `is_controller`, `purpose`, before/after),
  `stock.disclosure_view`, tag `INSIDER-*`/`SUBSTANTIAL-*`.
- **Gap:** peran (Direksi/Komisaris) belum diparse; perkiraan nilai (harga × perubahan lembar) belum ditampilkan; sumber KSEI
  harian (pemegang > 5%) belum dikoleksi.
- **BUG P0 (sudah tercatat di CHECKPOINT 8 Nov):** `_disclosure_direction()` memberi arah AKUM/DIST tanpa melihat **tujuan** — 6,4%
  baris adalah repo (pembiayaan), bukan beli/jual. Stockbit menampilkan kolom Tujuan sehingga pembaca bisa melihatnya; tag VG tidak.
  Perbaikan sebagai v2 (`repurchase_agreement` disimpan + saring purpose ~ repo/buyback), dibandingkan dulu (v1 beku).

### 2.8 Tambahan yang terlihat di halaman yang sama
| Bagian | VG | Usulan |
|---|---|---|
| **Number of Shareholders** (bulanan + perubahan) | **Data sudah ada**: `free_float_monthly.holders_sid` (LBRE, 1.828 baris sejak Jul 2025) | **P1, gratis**: tampilkan di `/stock`. Juga bahan uji pra-registrasi kandidat #1 (jumlah pemegang turun + harga datar) |
| Ultimate Beneficiary Owner | Tidak ada; `disclosure_holdings.is_controller` hanya sebagian | P3 — sumber resmi gratis yang terawat belum diketahui |
| Label HSC | **Sudah dibangun 10 Nov** (`5ffa1e1`): badge resmi BEI/KSEI | — |

## 3. Prioritas (usulan, menunggu pilihan user)

| # | Pekerjaan | Data | Biaya |
|---|---|---|---|
| P0 | Bug repo di tag insider → v2 + kolom Tujuan di tabel insider | ada | kecil |
| P1 | Number of Shareholders di `/stock` | ada | kecil |
| P1 | Holding Composition 12 bulan + tanda artefak scripless | ada | kecil |
| P1 | Broker Summary lengkap (pilih tanggal/rentang, avg, BPI di atas) | `broker_flows_full` (21 hari) | sedang |
| P1 | Broker Daily Activity (kalender + harian/mingguan/bulanan) | sama | sedang |
| P1 | Broker Flow: garis harga + rentang di `/inventory` | sama | kecil |
| P2 | Distribusi broker (bar, warna D/BUMN/F) + grup BUMN | ada + daftar BUMN | kecil |
| P2 | Shareholders Composition: Retail vs Institution + delta | ada | kecil |
| P2 | Insider: peran Direksi/Komisaris, perkiraan nilai, sumber KSEI 5% harian | parser + kolektor baru | sedang |
| ✗ | Intraday per broker, Sankey pembeli→penjual, gauge Broker Action | tidak tersedia gratis / kotak hitam | — |

## 4. Catatan kejujuran
- Uji pra-registrasi 10 Nov (`vg research-broker`): sinyal aliran broker **tidak punya edge setelah biaya**. Semua fitur broker di atas
  adalah **deskriptif** — membantu membaca siapa yang aktif, bukan sinyal beli/jual. Tooltip harus mengatakan itu.
- Feed broker = Tier 3 (arjum). Tampilkan sumber + tier seperti sekarang.

## 5. Keputusan kuota sebelum ≈ 6 Des 2026 (butuh user)
Fitur 2.2–2.4 butuh riwayat **broker lengkap**. Respons `all_data=true` berharga **1 panggilan**, sama dengan respons top-20 yang
dipakai backfill K7 (sisa ±86k panggilan untuk 628 hari). Opsi: jalankan sisa K7 dengan `all_data=true` dan simpan ke
`broker_flows_full` (riwayat lengkap 2023→) — top-20 net beli bisa diturunkan dari tabel lengkap untuk riset. Perlu diverifikasi
dulu pada 21 hari yang punya keduanya bahwa turunan top-20 = respons default (kalau tidak sama, `broker_flows` yang diuji forward tidak
boleh diganti). Sejak 10 Nov setiap respons diarsip mentah, jadi pilihan ini tidak membuang apa pun.
