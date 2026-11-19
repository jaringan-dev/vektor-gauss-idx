# Analisa Namora Quant (namoraquant.com), 19 Nov 2026

Telaah sekilas versi trial (sudah login) lewat browser. Hanya membaca: tidak ada klik yang mengubah data akun, tidak ada
panggilan langsung ke API mereka. Label: **[Terlihat]** = diamati langsung di layar atau jaringan; **[Dugaan]** = tafsir
saya, belum diverifikasi; **Not tested** = klaim produk yang belum diuji lewat kerangka kita (`research.py`, `edge_inference.py`).

Catatan metode: konten dasbor ada di dalam iframe sehingga tidak terbaca sebagai teks; angka dibaca dari screenshot dan
perlu dicek ulang di layar sebelum dikutip.

## 1. Apa produknya
Dasbor analisa kepemilikan saham IDX ("Quantitative Intelligence by Namora Hub", versi V1.2). Menu samping: Homepage,
Stock Information, Funda Summary. Ticker "Daily Update" di atas memuat transaksi pemegang saham besar per hari.

## 2. Isi per halaman [Terlihat]
**Homepage (IDX Dashboard)**: IHSG dan perubahan harian, YTD, volume, nilai, frekuensi, PER/PBV pasar, USD/IDR, market
cap; net foreign hari ini dan YTD; top stock dan broker; distribusi performa harga; indeks sektor dan unggulan (LQ45,
IDX30, indeks syariah, dll.); World Index per regional; chart IHSG (tampil kosong saat dilihat).

**Stock Information** (contoh AADI), dengan tab Stock / Investor / Broker / Type:
- Badge sektor, grup (mis. "Boy Thohir Group"), keanggotaan indeks; posisi ritel dan asing vs bulan lalu.
- Retail %, Big Player %, scriptless ratio, market cap, pemegang saham terbesar.
- Investor Type Ratio (Controller / Affiliate / Above 1% / Public) dan rincian per jenis investor.
- Investor Map Intelligence: kategori dominan, lokal vs asing, skor konsentrasi, teks insight otomatis.
- Tabel pemegang saham (filter 1% / 5%) dengan afiliasi ke emiten lain.
- Big Player Transactions: log perubahan posisi per tanggal, investor, tipe, broker, harga, lot, % perubahan.
  Catatan di halaman: "Asumsi transaksi di Reguler Market".
- Historical Correlation: korelasi % satu kelompok (mis. Asing) dengan harga, per bulan; label Signal dan Strength.
  AADI: r = +0,33, Signal "Accumulation", Strength "Weak" (sekitar 10 titik bulanan).
- Free Float Calculator: free float resmi vs hasil kalkulasi setelah investor terpilih dikeluarkan; tab Histori.
  AADI Sep 26: resmi 18,18% vs kalkulasi 20,44%.
- Affiliation Network: grafik jaringan kendali grup dan kepemilikan efektif (AADI: Adaro Strategic 48,60%,
  Garibaldi Thohir 6,88%, Edwin Soeryadjaya 5,89%).

**Funda Summary**: pencarian emiten; kartu "Insight AI", peringkat sub-industri, "Sales vs Harga QoQ" berlabel
"UNDERHYPE"; tren aset vs harga; radar "Fundamental DNA Map"; Sales vs Profit; tabel perbandingan per kuartal; Peer
Comparison; scatter "Valuation vs Quality" (ROE tinggi dan PER rendah disebut "menarik").

**Tab Investor, Broker, Type**: pada akun trial ini, tiap klik mengembalikan ke Homepage (3 dari 3 percobaan). Sebab tidak
diketahui (terkunci di trial atau bug); isinya tidak pernah terlihat.

## 3. Arsitektur dan sumber data
`namoraquant.com` hanyalah cangkang; tiap halaman adalah iframe ke aplikasi Firebase Hosting, datanya dari backend Google
Cloud Run region Jakarta (`asia-southeast2`, project yang sama).

| Halaman | Frontend | Backend |
|---|---|---|
| Homepage | `namoraquant-ihsg.web.app` | `ihsg-backend-…run.app` |
| Stock Information | `namoraquant.com` | `bpd-api-fix-…run.app` |
| Funda Summary | `namoraquant-funda.web.app` | `backend-fundamental-…run.app` |

[Terlihat] endpoint yang dipanggil:
- Homepage: `/api/snapshot`, `/api/manual-stock-dist`; IHSG intraday dari **Yahoo Finance** (`^JKSE`) lewat proxy
  `/yf/…` mereka, dengan cadangan proxy publik `api.allorigins.win` dan `corsproxy.io` (saat dilihat: 503 dan 403,
  kemungkinan penyebab chart IHSG kosong).
- Stock Information: `/api/meta`, `/api/quote/{kode}`, dan `/uploads/slot_N_<timestamp>.csv`.
- Funda: `/api/stocks`, `/api/fundamental`, `/api/fundamental/history`, `/api/fundamental/subindustry-peer-codes`,
  `/subindustry-peer-stats`, `/dna-sector-medians`, `/api/price/quarter-closes`. Chart.js dari jsDelivr.
- Parameter `?symbol=BBCA` pada halaman Funda diabaikan (tetap memuat AADI).

[Dugaan]:
- Data kepemilikan dan big player kemungkinan di-upload manual sebagai CSV ("slot" bernomor; endpoint
  `manual-stock-dist` juga bernama "manual"), diolah dari laporan KSEI/OJK. Sejalan dengan kolom broker/harga yang sering
  kosong atau "Unidentified".
- Angka di nama CSV tampak seperti epoch ms; tidak saya konversi.
- Sumber asli CSV dan laporan keuangan tidak terlihat dari browser. Isi respons API tidak dibaca.

## 4. Catatan kualitas data [Terlihat]
- Pratinjau gratis vs versi login berbeda untuk AADI: Retail % 0,00% vs 15,43%; market cap Rp 60,40 T vs Rp 75,92 T;
  % perubahan transaksi 6 Nov mis. +1,54% vs +11,84% (mana yang benar belum diketahui).
- Kepemilikan efektif Adaro Strategic 48,60% (jaringan afiliasi) vs 41,10% (tabel pemegang saham); mungkin dihitung lewat
  rantai kepemilikan, belum diverifikasi.
- IHSG bersumber Yahoo Finance (tidak resmi): bisa tertunda atau berbeda dari angka IDX.
- Perubahan besar 6 dan 10 Nov di AADI (Adaro Strategic -32 juta lot, empat pihak lain naik) terlihat seperti transfer
  atau restrukturisasi, bukan perdagangan biasa [Dugaan].

## 5. Klaim produk yang belum teruji (Not tested)
"Accumulation", "Underhype", "menarik" (ROE tinggi dan PER rendah), "Insight AI", dan skor korelasi. Korelasi r = 0,33 dari
sekitar 10 titik bulanan adalah lemah dan tidak menunjukkan pola yang bisa dimanfaatkan. Tidak ada klaim ini yang boleh
tampil di web atau Telegram kita (lihat AGENTS.md bagian 5) tanpa melewati kerangka uji.

## 6. Relevansi untuk repo ini
- Nilai tambah mereka yang tidak ada di tabel broker kita: **pemetaan investor ke grup dan afiliasi, kepemilikan efektif,
  jaringan kendali**, free float hasil hitung.
- Konsisten dengan `LANSKAP-KOMPETITOR.md` dan `PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md` (uji pemegang saham): sebelum
  menyalin ide, pastikan sumber kita (KSEI/IDX) dan ketersediaan datanya; kita tidak boleh menarik dari API mereka.

## 7. Belum diperiksa
Tab Investor, Broker, Type; tab Histori di Free Float; isi respons API; sumber asli CSV dan fundamental; saham selain AADI.
