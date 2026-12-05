# Rencana halaman `/insider`: transaksi insider dan pemegang 5%+ di seluruh pasar

*5 Des 2026. **Status: tahap 1 dikerjakan 5 Des 2026** (pemilik: "jalankan rekomendasimu"): `src/vg/web/insider.py`,
`templates/insider.html`, `static/css/insider.css`, route `/insider`, test `tests/test_web_insider.py`. Belum di-deploy. Disusun setelah pemilik bertanya apakah VG punya fitur seperti stockbit.com/insider, dan
setelah halaman itu dilihat di Chrome (akun pemilik, hanya membaca). Tidak ada data Stockbit yang disalin ke VG.*

## 1. Apa yang dilihat di Stockbit (5 Des 2026)

- Satu tabel untuk semua saham, default 30 hari terakhir. Filter: rentang tanggal, saham, jenis aksi, dan sumber **ALL / IDX / KSEI**.
- **Tab IDX**: Date, Code, Name, Action, Est. Value, Changes (% dan lembar), Previous, Current, Price, Broker, Type (D/F), **Tujuan**,
  Source. Baris bernilai terbesar pada 3-4 Des adalah repo (PENEMPATAN REPO / PENCAIRAN REPO, ratusan miliar rupiah per baris), bukan
  beli/jual di pasar.
- **Tab KSEI**: kolom tanggalnya "Rec Date"; ada aksi TRANSFER; harga bertanda `*` (tampaknya perkiraan); kode broker dan D/F.
  Halaman memanggil API internal Stockbit (`exodus.api.stockbit.com/insider/company/majorholder`, `source_type=SOURCE_TYPE_KSEI`) di
  balik login. **Itu bukan sumber yang boleh dipakai VG.**

## 2. Yang sudah dimiliki VG

| Data | Tabel | Sumber | Status |
|---|---|---|---|
| Laporan kepemilikan pemegang 5%+ dan direksi/komisaris (POJK 4/2024) | `disclosure_filings` | IDX GetAnnouncement, Tier 0 | dikoleksi tiap malam (`scripts/eod.sh`: `vg collect-disclosure`) |
| Isi formulir per transaksi: nama, `is_insider`, `position`, `is_controller`, sebelum/sesudah (lembar dan hak suara), jenis, arah, jumlah, harga, tanggal transaksi, **tujuan** | `disclosure_holdings` | PDF formulir KSEI dari pengumuman IDX | diparse tiap malam (`vg parse-disclosure`); data sejak Sep 2023 |
| Transaksi direksi/komisaris dari feed arjum | `insider_trades` | arjum `/api/insiders`, Tier 3 | backfill per saham (`insider_fetch_state`), memakai kuota feed; cakupan belum tentu lengkap |
| Aturan "bukan transaksi pasar" (repo, gadai, hibah, grup, opsi) | `vg/disclosure_rules.non_market_reason` | kode | sudah dipakai halaman saham dan tag v2 |
| Tampilan per saham | `web/stock.disclosure_view`, `_role` | kode | `/stock/<KODE>` → "Ownership filings" |

Padanan tab **IDX** sudah ada lengkap. Yang belum ada: **halaman seluruh pasar** dan **tab KSEI**.

## 3. Tahap 1: `/insider` dari data IDX yang sudah tersimpan

Tidak memanggil feed. Tidak mengubah tag, `ruleset.py`, atau `outcomes2.py` (mode observasi sampai 15 Feb 2027). Hanya tampilan.

### 3.1 Isi halaman
1. **Kalimat jawaban di atas**: "Ownership changes reported to the exchange from <tanggal> to <tanggal>: N transactions in M stocks;
   K of them are not market trades (repo, pledge, gift, group transfer, options)." Ditambah label sumber dan tanggal data.
2. **Filter (GET, sisi server, pola `web/listing.py`)**:
   - rentang tanggal (default 30 hari, menurut `filed_date`; pilihan menurut tanggal transaksi);
   - saham;
   - aksi (buy / sell / other);
   - pelapor (direksi/komisaris, pemegang 5%+, pengendali);
   - **"Market trades only" aktif secara default**, dengan jumlah baris yang disembunyikan dan tautan untuk menampilkannya;
   - cari nama;
   - urutan (tanggal / perkiraan nilai / perubahan %);
   - halaman.
3. **Tabel**: Filed, Transaction date, Stock (macro `ticker`, badge HSC), Name, Role (`_role`), Action, Shares, Price, **Est. value**,
   Holding before → after (%), Purpose (+ badge "not a market trade: <alasan>"), tautan PDF formulir.
4. **Per nama** (`/insider?name=...`): semua saham dan transaksi satu pelapor. Pencocokan nama exact setelah trim + upper. Nama yang
   ditulis berbeda di formulir lain tidak digabung, dan halaman menyebutkan hal itu.
5. **Ringkasan per saham dalam rentang tanggal** (deskriptif): jumlah transaksi pasar beli vs jual dan perkiraan nilainya. Tanpa kata
   "akumulasi" sebagai sinyal. Ditambah tautan ke `/pattern/INSIDER2-AKUM` dan `/pattern/SUBSTANTIAL2-AKUM` dengan label **Not tested**
   / status uji forward yang sebenarnya.

### 3.2 Aturan angka
- **Est. value** = `shares_qty × price` dari formulir. Bila harga formulir kosong, dipakai close `price_bars` pada `transaction_date`
  dan diberi tanda "est." (perkiraan, seperti `*` di Stockbit). Bila keduanya tidak ada, ditulis "—", tidak ditebak.
- Formulir yang tabel transaksinya tidak terbaca (`shares_qty` kosong; 89 baris pada 5 Des): hanya sebelum → sesudah dari header.
  Ditampilkan dengan "transaction table not read" dan tautan PDF; tidak dihitung ke nilai. *(Koreksi: rencana awal menulis
  `row_seq = 0`. Itu salah: `row_seq = 0` adalah baris pertama setiap formulir, 1.965 baris = 1.965 formulir.)*
- Baris "not a market trade" tidak pernah masuk urutan menurut nilai atau ringkasan beli/jual, kecuali filternya dimatikan.
- Satu formulir bisa berisi beberapa baris transaksi: semua tampil, berurutan per `no_pengumuman` (tanpa pengelompokan visual).

### 3.3 Kode
| File | Isi |
|---|---|
| `src/vg/web/insider.py` (baru) | `load(p)` SELECT saja: `disclosure_holdings` JOIN `disclosure_filings` (+ close dari `price_bars` untuk harga kosong); `clean(params)`, `build_view(raw, p)` murni; memakai `non_market_reason`, `row_direction`, dan `stock._role` (dipindah ke modul bersama bila perlu, setelah grep pemakainya) |
| `src/vg/web/app.py` | route `GET /insider`; item `_NAV` (grup "Analysis", dekat Broker stalker); `_SECTION`; cache `TTLCache(..., wait_on_new_version=True)` dengan `_data_version()` |
| `src/vg/web/templates/insider.html` (baru) | halaman; `disclaimer()`; tanpa kata beli/jual sebagai saran (`narrative.FORBIDDEN`) |
| `src/vg/web/templates/stock.html` | tautan "All insider filings" → `/insider?ticker=<KODE>` |
| Indeks DB | `disclosure_holdings` hanya punya indeks `(ticker, filed_date DESC)`. Untuk filter tanggal seluruh pasar, perlu dicek dulu (EXPLAIN di VPS) apakah perlu `(filed_date DESC)`. Bila perlu: perubahan `db/schema.sql` + `vg init-db`, dengan izin terpisah |
| `ARCHITECTURE.md` | baris halaman baru |

### 3.4 Test (menguji perilaku, harus gagal di kode lama)
- Baris repo/gadai tidak masuk default, jumlahnya disebut, dan muncul bila filter dimatikan.
- Est. value: harga formulir dipakai; harga kosong memakai close dan diberi "est."; tanpa keduanya "—".
- Urutan menurut nilai tidak pernah menaruh baris non-pasar di atas.
- Baris tanpa `shares_qty` tidak dihitung ke nilai, tetapi tampil dengan tautan PDF.
- Filter tanggal, saham, aksi, pelapor, nama, dan halaman di HTML yang dirender; parameter jelek dibersihkan (`clean`).
- Route terdaftar di sidebar (`test_web_app_wiring`); halaman tidak memuat kata terlarang; DB mati tetap menampilkan panel error.

### 3.5 Pemeriksaan dulu (hanya baca, di VPS, sebelum kode ditulis)
Query ke tabel yang sudah tersimpan, tanpa feed:
1. Jumlah baris `disclosure_holdings` per bulan sejak Sep 2023, dan jumlah formulir di `disclosure_filings` yang belum punya baris
   (belum diparse).
2. Persentase `row_seq = 0`, `price IS NULL`, `is_insider IS NULL`, `transaction_date IS NULL`.
3. Persentase baris yang ditandai `non_market_reason` (catatan 8 Nov: 6-8%).
4. Contoh 30 hari terakhir dibandingkan dengan yang terlihat di Stockbit tab IDX (jumlah baris per hari, beberapa nama), hanya untuk
   memastikan kelengkapan, tanpa menyalin data Stockbit.
5. `EXPLAIN ANALYZE` query 30 hari seluruh pasar.

### 3.6 Hasil pemeriksaan (VPS, 5 Des 2026, hanya baca, transaksi `READ ONLY`, tanpa feed)
- `disclosure_holdings`: 4.509 baris, 1.965 formulir, 334 saham, 18 Sep 2023 sampai 4 Des 2026. `disclosure_filings`: 1.979; 14
  belum punya baris (semuanya punya PDF).
- Formulir per bulan: Jul 348, Agu 271, Sep 268, Okt 384, Nov 437, Des (s.d. 4) 61; semua bulan sebelum Jul 2026 bersama-sama hanya
  210. Jadi pengumpulan lengkap baru sejak Jul 2026; halaman memberi catatan bila rentang dimulai lebih awal (`FULL_SINCE`).
- Kosong: harga 256 (5,7%), `transaction_date` 166, `shares_qty` 89, `is_insider` 70, nama 68. Arah: buy 2.849, sell 1.347,
  other 224, kosong 89.
- Bukan transaksi pasar: 9,6% (repo 319, opsi 54, grup 48, hibah 10, gadai 3).
- 14 hari terakhir: 25-79 baris per hari (9-20 formulir). 245 baris dilaporkan lebih dari 30 hari setelah transaksi (ditandai di tabel).
- Query 30 hari seluruh pasar: 4,2 ms dengan indeks yang ada. **Indeks baru tidak perlu.**
- `insider_trades` (arjum): 85.815 baris, 945 saham dengan backfill lengkap, terbaru 25 Nov 2026 (diisi manual, memakai kuota feed),
  75% tanpa harga. Dari 2.092 laporan (saham, hari, nama) formulir IDX sejak Jul 2026, hanya 1.408 ada di `insider_trades`. Karena
  itu tidak dipakai di halaman ini (keputusan §5 butir 3).
- Belum dicek: perbandingan jumlah baris per hari dengan Stockbit tab IDX (§3.5 butir 4).

## 4. Tahap 2: sumber KSEI harian, **belum bisa direncanakan**

- `INVENTARIS-SUMBER-DATA.md` (baris 91) mencatat: semua data publik KSEI bersifat bulanan, tanpa feed harian per emiten. Tab KSEI
  Stockbit ("Rec Date", harga perkiraan, kode broker) jadi kemungkinan berasal dari sumber yang tidak publik atau berlisensi. Ini belum
  diverifikasi.
- Langkah: cari publikasi resmi KSEI yang memuat perubahan pemegang di atas 5% beserta tanggal pencatatan (lihat juga pertanyaan di
  `PERTANYAAN-IDX-KSEI.md`). Hanya baca dokumentasi/halaman publik, tanpa kolektor. Hasilnya dilaporkan ke pemilik sebelum ada
  tabel, kolektor, atau perubahan `eod.sh`.
- API internal Stockbit tidak dipakai.

## 5. Keputusan pemilik (5 Des 2026: "jalankan rekomendasimu", yaitu semua usulan di bawah)
1. Letak di sidebar: grup "Analysis", setelah Retail flow.
2. Rentang default: 30 hari.
3. `insider_trades` (arjum) tidak ikut di halaman ini; hanya pembanding di pemeriksaan §3.6.
4. Query hanya-baca §3.5 dijalankan (hasil di §3.6).
Masih menunggu izin terpisah: push dan deploy.
