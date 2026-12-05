# Validasi `FOREIGN_BROKERS` terhadap asing resmi `price_bars` (27 Nov 2026)

Status: **Not tested** (eksplorasi in-sample). Data: 184.920 saham-hari 2023-01-02..2026-11-06 yang punya `broker_flows_full` lengkap
(total beli broker = value). Hanya SELECT ke VPS. Skrip: `validate_foreign_brokers.py`, `validate_foreign_brokers2.py`.

Metode: regresi tanpa konstanta `(foreign_buy_vol - foreign_sell_vol)/volume ~ net_vol_broker/volume` untuk broker kandidat, winsor 0,5%,
SE cluster per ticker, per tahun. Kemiringan ~1 = arus broker itu sebagian besar asing; ~0 = bukan. Satuan buy_vol broker sama dengan lembar price_bars (kemiringan AK/BB ~1).

| Broker (daftar F) | Kemiringan 2023 / 2024 / 2025 / 2026 | Bacaan |
|---|---|---|
| AK, BB, BK, KZ | 1,0-1,4 di semua tahun (t 4 sampai 38) | konsisten asing |
| RX, DP | 0,9-3,6 (RX 2024 t=1,4) | asing, tetapi arus bersama broker lain; kemiringan >1 bukan "lebih asing" |
| AI, YU, ZP | 0,3-0,6 | campuran: sekitar 40% arusnya bergerak bersama asing resmi (wajar: ada klien domestik) |
| DR | -0,06 (t=-4,9) | **tidak sejalan dengan asing resmi** |
| CS, CG, DB, ML, MS | ~0 / tanpa aktivitas di sampel | dormant (`FOREIGN_DORMANT_FROM`); tidak bisa diuji |

Broker domestik yang diperiksa (KI, IU, AT, QA, OD, LH, GR, DX, PG, LS, CD): tidak ada yang layak dipindah ke F.
KI (korelasi gabungan 0,71) hanya karena korelasi bersama saham besar; setelah dikontrol kemiringannya 0,14 (t=1,4). AT, GR, LS, CD negatif. QA tidak stabil (0 / 29 / 5 / 2,5).

Daya jelas set F secara keseluruhan: `ffi` dari jumlah broker F saat ini terhadap asing resmi: R² 0,13, korelasi 0,355 (R² 0,24 bila tiap broker
diberi bobot sendiri). Menambah KI atau KI+IU+AT+QA+OD tidak memperbaiki (R² 0,128 / 0,099).

**Artinya:** broker di daftar F umumnya benar (kecuali DR), tetapi daftar itu hanya menangkap sebagian kecil arus asing resmi; sisanya lewat broker
domestik yang tidak teridentifikasi (belum diuji broker mana). `ffi` dari broker adalah proksi lemah; untuk kesimpulan tentang asing gunakan
`ffi_vol` (price_bars). Belum diverifikasi: apakah asing price_bars semua papan atau reguler saja (PRINSIP-DATA.md), dan broker domestik mana yang membawa sisanya
(perlu regresi atas semua broker, bukan 11 kandidat). Tidak ada perubahan pada `FOREIGN_BROKERS` (bagian ruleset, mode observasi sampai paling awal 15 Feb 2027).

## Lanjutan: regresi atas semua broker (27 Nov 2026)

Skrip: `export_all_brokers.py` (SELECT, 98 broker, 184.920 saham-hari), `regress_all_brokers.py`. Model: `(net asing resmi/volume) ~ Σ β_b · (net_b/volume)`, tanpa konstanta,
91 broker dengan >=300 saham-hari aktif, SE cluster per ticker, winsor 0,5% pada nilai non-nol.

**Koreksi metode (dua kali):** (1) jumlah net semua broker per saham-hari = 0, jadi tanpa broker acuan regresi singular dan beta tidak teridentifikasi
(percobaan pertama memberi angka yang tidak boleh dipakai). Broker acuan **YP** dibuang (retail domestik terbesar, diasumsikan β=0); β lain = selisih terhadap YP.
(2) Winsor per kolom pada kuantil seluruh nilai menjadikan broker jarang aktif nol semua dan menghasilkan β palsu; diperbaiki, rank design 90/90.
Sensitivitas terhadap pilihan acuan belum diuji ulang pada versi final (percobaan acuan CC dilakukan pada versi yang salah).

| Hasil | Angka |
|---|---|
| Broker F terkonfirmasi (β, t) | AK 1,03 (29), BK 1,04 (12), DP 0,86 (38), KZ 0,81 (13), RX 0,77 (19), BB 0,67 (17), CS 0,80 (11), AI 0,36 (7), YU 0,38 (11), ZP 0,39 (10) |
| DR (di daftar F) | β −0,03 (t −2,4): **bukan asing** menurut data |
| Broker non-F dengan β berarti | CC 0,23 (t 22; aktif 178 ribu saham-hari), QA 0,92 (t 8,8; tidak stabil antar tahun), KK 0,08, DX 0,29, SS 0,16, PG 0,18 (t 2-3,5) |
| R² | semua broker 0,35; set F dengan β bebas 0,29; jumlah F bobot sama (= `ffi` pipeline) 0,21 |
| Luar-sampel (fit 2023-24, uji 2025-26) | semua broker 0,338; set F β bebas 0,290; jumlah F bobot sama 0,198 (korelasi 0,58 / 0,54 / 0,44) |

**Bacaan:**
- Daftar F benar, kecuali DR. Yang kurang adalah **bobot**: `ffi` memberi bobot 1 ke ZP, YU, AI padahal hanya ~0,36-0,39 dari arus mereka yang sejalan dengan asing resmi.
- Satu-satunya broker non-F yang membawa arus asing berarti dan stabil secara skala adalah **CC** (β 0,23): sekitar seperempat arusnya sejalan dengan asing. Bila dimasukkan dengan bobot 1 justru memburukkan, jadi bukan kandidat untuk F.
- Seluruh 91 broker hanya menjelaskan 35% variansi net asing resmi. Sisanya tidak terlihat di net broker. Penyebab belum diketahui: bisa karena cakupan papan (asing `price_bars` mungkin semua papan, broker `broker_flows_full` mungkin reguler saja), klien asing yang transaksinya saling hapus di dalam satu broker, atau kualitas data.
- Pada sampel saham kecil-menengah ini. Tidak berlaku untuk saham besar (cakupan 2%).

Tidak ada perubahan pada `FOREIGN_BROKERS`, ruleset, atau tag (mode observasi).

## Uji nonreg_value (27 Nov 2026)

Pertanyaan: apakah batas 35% disebabkan asing `price_bars` hanya papan reguler sementara broker mencakup semua papan? Skrip `test_nonreg.py`, data lokal saja.
Prediksi hipotesis: makin besar `nonreg_value/value`, makin buruk kecocokan, dan rasio (asing resmi / asing broker) makin kecil.
Prediktor = net broker F berbobot β (dari regresi semua broker) dibagi volume; pembanding = net asing resmi / volume.

| nonreg/value | n | korelasi | slope | R² | rasio gross resmi/broker |
|---|---|---|---|---|---|
| 0 (93% dari sampel uji) | 172.223 | 0,54 | 1,005 | 0,29 | 0,98 |
| 0–10% | 4.874 | 0,66 | 1,00 | 0,43 | 1,01 |
| 10–50% | 1.426 | 0,54 | 0,91 | 0,30 | 1,13 |
| 50–100% | 746 | 0,56 | 1,07 | 0,31 | 1,32 |
| >100% | 5.651 | 0,44 | 1,05 | 0,19 | 1,69 |

**Hasil: hipotesis tidak didukung.** (1) Pada 93% baris nonreg = 0, R² tetap 0,29, jadi batas 35% bukan akibat nonreg. (2) Rasio gross resmi/broker naik (bukan turun)
dengan porsi nonreg: asing resmi justru memuat lebih banyak dibanding broker F saat nonreg besar, yang tidak cocok dengan "resmi = reguler saja". (3) Pada nonreg=0, gross asing
resmi ≈ gross broker F (rasio 0,98) dan slope prediktor ≈ 1: skala dan tingkat cocok; yang tidak cocok adalah arah net harian. (4) Kecocokan membaik di kuintil value tertinggi (R² 0,25 → 0,36).
Anomali: di 3% baris `nonreg_value` > `value` (mis. AADI hari pertama), jadi `value` mungkin tidak selalu memuat nonreg; definisinya belum dipastikan.
Tidak diuji: pemisahan papan di sisi broker (kolom `board` pada `broker_flows_full` tidak diekspor), netting klien di dalam satu broker, dan pembandingan dengan `done_by_price`
(foreign_buy_qty/foreign_sell_qty dari done-details; hanya tersedia untuk hari tertentu).

## Uji done_by_price (27 Nov 2026)

Data: `done_by_price` (done-details, lot; 1 lot = 100 lembar) hanya ada untuk **5 saham besar (ADRO, ANTM, BBCA, BBRI, TLKM)** pada 17 hari (2026-09-24, 2026-11-06..11-27): 81 saham-hari.
Dibandingkan dengan `price_bars` (lembar) dan broker F. Skrip `export_done.py` (SELECT), analisis ringkas dijalankan langsung dari `data/done_vs_pricebars.csv`.
Ini cek definisi data, bukan uji hasil; sampel kecil dan hanya saham besar, jadi bukan bukti untuk saham kecil.

| Temuan | Angka |
|---|---|
| Satuan | `qty_ng` = `nonreg_volume`/100 (median 1,000); `qty_rg + qty_ng` = total |
| Asing `price_bars` = asing RG (beli dan jual, ±2%) | **69 dari 81** saham-hari |
| Asing `price_bars` = asing semua papan | 49 dari 81 (sebagian besar karena NG asing = 0) |
| Hari dengan NG asing > 1.000 lot (31) | cocok RG 23, cocok semua papan hanya 3 |
| Tidak cocok keduanya | 12 (5 di antaranya done < 95% volume, jadi kekurangan data done) |
| Korelasi net asing `price_bars` vs RG / vs semua papan | 0,991 / 0,989 |

**Kesimpulan:** pada 5 saham ini asing di `price_bars` adalah **papan reguler**; arus asing di papan negosiasi umumnya tidak ikut (contoh BBCA 11 Nov: NG asing 401.653 lot tidak ada di `price_bars`).
Ini berarti hipotesis "asing resmi reguler saja, broker semua papan" **tidak bisa ditolak** oleh uji ini, berbeda dari uji nonreg_value yang tidak mendukungnya;
perlu dicatat bahwa uji nonreg hanya melihat porsi nonreg_value pada saham kecil-menengah (93% baris nol), sedangkan di sini NG besar hanya muncul pada saham besar.
Dari 31 hari dengan NG asing besar, 8 tidak cocok RG; di antaranya (BBCA 6, 13, 18 Nov; BBRI 13, 17, 18 Nov) menunjukkan `price_bars` memuat **sebagian** NG
(40-75%), tanpa pola yang bisa dijelaskan: waktu ambil (`fetched_at`) berbeda tidak menjelaskan (baris cocok dan tidak cocok sama-sama diambil ulang 3 sesi kemudian).
Hal lain: `price_bars.volume` sendiri kadang RG saja (13 baris, mis. BBCA 11 Nov: done semua papan = 1,44 × volume) dan kadang semua papan (61 baris); definisinya tidak konstan, sejalan dengan anomali `nonreg_value > value` (3% baris).

**Dampak:** (1) membandingkan broker (semua papan menurut `value`) dengan asing resmi (RG) pada saham dengan NG besar akan menurunkan kecocokan; (2) 92,5% baris sampel analisis punya nonreg=0,
jadi ini tidak menjelaskan R² 0,29 di sana. Sisa variansi pada saham kecil-menengah belum dijelaskan. (3) Belum diverifikasi: kolom `board` di `broker_flows_full`.

## Uji kolom board broker_flows_full (27 Nov 2026)

**Koreksi:** `broker_flows_full` tidak punya kolom `board` (kolom: session_date, ticker, broker_code, side_flag, buy_val, sell_val, buy_vol, sell_vol, fetched_at, raw_sha).
`board` hanya ada di `broker_flows` (tabel hari-terakhir). Catatan sebelumnya yang menyebut "kolom board di broker_flows_full" keliru. Papan yang dicakup disimpulkan dari total: 80 saham-hari
5 saham besar yang punya broker dan `done_by_price`.

| Pembanding | Hasil (80 saham-hari) |
|---|---|
| total beli broker = `price_bars.volume` (±1%) | **80 dari 80** (rasio 1,000 di semua baris) |
| total beli broker = lot RG × 100 (±1%) | 69 |
| total beli broker = lot semua papan × 100 (±1%) | 46 (hanya di hari NG kecil) |
| korelasi net F broker vs asing done RG / semua papan | 0,896 / 0,893 (hari NG>1.000 lot, n=46: 0,916 / 0,915) |

**Bacaan:** total broker selalu persis sama dengan `price_bars.volume`, termasuk hari ketika volume hanya RG (mis. BBCA 11 Nov: broker = RG saja) dan hari ketika volume memuat NG
(BBCA 6 Nov: broker = semua papan). Jadi basis papan broker mengikuti `volume`, bukan selalu semua papan dan bukan selalu RG. Cek "total broker = value" di laporan utama dengan demikian
**bukan validasi independen** kelengkapan broker; itu kesamaan dengan angka feed yang sama. Korelasi net tidak membedakan RG dari semua papan (0,896 vs 0,893), jadi uji ini tidak memutuskan papan asing resmi.
Ketidakcocokan hanya muncul di hari volume memuat NG tetapi asing `price_bars` memuat NG sebagian (BBCA 6/13/18 Nov, BBRI 12/13/17/18 Nov): rasio broker/RG 1,1–1,4.

**Temuan penting:** pada 5 saham besar net F broker berkorelasi **0,90** dengan asing resmi (R² ≈ 0,8), sedangkan pada sampel utama (saham kecil-menengah) hanya 0,54 (R² 0,29).
Batas penjelasan 35% jadi bukan cacat sistematis daftar F atau definisi papan; ia khas saham kecil-menengah (arus asing kecil per lot, sering nol, klien asing lewat broker domestik).
Peringatan: 5 saham besar, 17 hari, bukan sampel acak; perbedaan bisa juga karena likuiditas dan jumlah broker aktif.
