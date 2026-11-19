# Pra-registrasi (DRAF): apakah aliran asing menambah informasi di atas pola harga gaya SMC (FVG, liquidity sweep, BOS)?

Tanggal draf: 19 Nov 2026. Status: **draf; aturan menjadi beku oleh commit yang memuat berkas ini** (dengan izin pemilik). Return pola baru dihitung sesudahnya, dan hash commit pembeku dicatat di hasil (`ANALISIS-SMC-FLOW.md`). Uji ini retrospektif: bukan dasar sinyal, tidak mengubah label situs (semua tetap **Not tested** sampai ada hasil yang mendukung).
Latar: istilah "smart money concept" populer di komunitas chart, tetapi definisinya longgar dan niat institusi tidak bisa dibaca dari candle saja. Yang diuji di sini hanya **tiga definisi mekanis** dan **satu pertanyaan**: bila pola harga muncul, apakah kejadian yang disertai aliran asing bersih beli mempunyai selisih return yang lebih besar daripada yang tidak? Order block dan CHoCH sengaja **tidak** diuji (definisi diskresioner, menambah uji ganda).

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Audit cakupan (SELECT saja, tanpa feed, 19 Nov 2026, VPS): `price_bars` 2020-01-02..2026-11-18 (989 ticker); `broker_flows_full` 2023-01-02..2026-11-18 (923 hari); foreign buy/sell terisi di semua baris 2023+; sektor terisi 962 dari 1.069 ticker; `corp_actions` memuat 349 baris `rights` (96 ber-ex_date 2023-01..2026-11 di semua ticker) dan 371 `share_count_change`; `price_adj` hanya menyesuaikan split/bonus/dividen, **tidak** rights.
- **Frekuensi** kejadian saja (jumlah hari-saham, bukan return), dari hitungan pendekatan (OHLC mentah, ATR dihampiri rata-rata (high-low) 14 hari, populasi 2023-01+, nilai transaksi rata-rata 20 sesi sebelumnya >= Rp5 miliar): 176.035 hari-saham likuid, 58.366 (33,2%) F+. P1 FVG 6.839 kejadian (2.894 F+); P2 sweep 5.857 (1.638 F+); P3 BOS 7.415 (4.140 F+); gabungan P1-P3 17.893 (7.564 F+), dengan 12.696 di pengembangan 2023-2025 dan 5.197 di 2026. **Tidak ada return, selisih atau korelasi dengan return yang sudah dihitung.**
- Pengamatan frekuensi yang membentuk desain: porsi F+ berbeda jauh antar pola (P3 BOS 55,8%, P2 sweep 28,0%, dasar 33,2%). Artinya flow dan pola harga **tumpang tindih**, sehingga pembanding F+ vs F- di dalam pola yang sama dan pembanding "F+ tanpa pola" wajib ada.
- Catatan terkait: definisi "bandar" sederhana dari `broker_flows_full` tidak mencocokkan Bandar Value Stockbit (`ANALISIS-ARTIKEL-BANDARMOLOGY-UBS.md`), jadi flow di uji ini memakai **aliran asing dari `price_bars`**, bukan definisi broker.

## Definisi (beku)
Semua dari tabel tersimpan (`price_bars`, `price_adj`, `tickers`, `corp_actions`, `index_bars`, `market_breadth2`); tanpa panggilan feed.
- **Harga**: open/high/low/close dikalikan `split_factor` (split/bonus) dari `price_adj`. Rights issue tidak disesuaikan: kejadian yang jendelanya `[t-20, t+H]` memuat ex_date `rights` atau `share_count_change` untuk ticker itu **dikeluarkan**.
- **Populasi harian**: saham dengan rata-rata nilai transaksi 20 sesi sebelumnya (hari t tidak ikut) >= Rp5 miliar (`research.LIQUID_VALUE_IDR`), 20 sesi sebelumnya lengkap, OHLC > 0.
- **ATR14_t** = rata-rata true range 14 sesi sampai t (true range standar: maks dari high-low, |high-close_prev|, |low-close_prev|).
- **Pola bullish** (sinyal diketahui pada penutupan t, tanpa informasi setelahnya):
  - P1 FVG naik: `low_t > high_(t-2)` dan `low_t - high_(t-2) >= 0,5 x ATR14_t`.
  - P2 sweep naik: `low_t < min(low_(t-20..t-1))` dan `close_t > min(low_(t-20..t-1))`.
  - P3 BOS naik: `close_t > max(high_(t-20..t-1))`.
  - **Kejadian** = hari-saham yang memenuhi P1 atau P2 atau P3 (gabungan, satu kejadian per hari-saham, tidak dihitung ganda).
- **Pola cermin (bearish)**: P1' `high_t < low_(t-2)` dan `low_(t-2) - high_t >= 0,5 x ATR14_t`; P2' `high_t > max(high_(t-20..t-1))` dan `close_t < max(high_(t-20..t-1))`; P3' `close_t < min(low_(t-20..t-1))`.
- **Flow**: `fr_t` = jumlah (foreign_buy_vol - foreign_sell_vol) 5 sesi sampai t / jumlah volume 5 sesi sampai t. **F+** bila `fr_t` termasuk tersil tertinggi (tersil 3) di antara populasi harian pada hari t; **F-** untuk tersil 1 (dipakai pada cermin); tersil 2 bukan keduanya. Keterbatasan: apakah foreign vol mencakup semua papan atau hanya reguler belum diverifikasi (`PRINSIP-DATA.md`).
- **Return** dan pembanding: konvensi `research.load_series` (selisih terhadap pembanding sel ukuran x likuiditas pada hari yang sama, leave-out tag sendiri, bersih biaya `round_trip_cost`, winsorisasi 1/99, kontrol sektor + perubahan harga 5 hari + kekuatan 20 hari vs IHSG), horizon 5 dan 20 sesi. **Dicek saat menulis kode**: bila konvensi entri berbeda dari "penutupan sesi setelah sinyal", dokumen ini diperbarui **sebelum** pembekuan.
- **Periode**: pengembangan 2023-01-02..2025-12-31; di luar sampel 2026-01-02..sesi terakhir dengan return horizon lengkap (embargo/purge sesuai `research.EMBARGO`). Aturan tidak boleh diubah setelah melihat periode di luar sampel.
- Konstanta statistik dari `research.py` (BLOCK, REPS=2000, SEED, HURDLE_NET, MIN_EFF_BLOCKS, Q_MAX); tidak ditulis ulang.

## Hipotesis primer (satu)
**H-P**: pada kejadian bullish gabungan, horizon 5 sesi, **D = (selisih return bersih rata-rata kejadian F+) - (selisih return bersih rata-rata kejadian bukan-F+) > 0**, setelah kontrol di atas.
- Interval 95% D lewat bootstrap blok per hari (`research.block_bootstrap`/`interval`), galat terklaster saham x waktu (`research.two_way`).
- **Nilai tambah flow didukung (retrospektif)** bila: batas bawah interval D pada pengembangan > 0, **dan** D di luar sampel > 0 dengan p satu sisi < 0,05, **dan** blok efektif >= `MIN_EFF_BLOCKS`. **Tidak didukung** bila interval pengembangan memuat 0. Selain itu: **sebagian**.
- **Layak dibahas sebagai sinyal** hanya bila, tambahan di atas, batas bawah interval selisih bersih kejadian F+ (terhadap pembanding) > `HURDLE_NET` (0,5%) pada pengembangan **dan** tanda sama di luar sampel. Bila tidak, flow mungkin menambah informasi tetapi tidak cukup membayar biaya.
- Hipotesis primer diuji sendiri pada alfa 0,05 dua sisi (satu uji).

## Uji sekunder (eksploratif, tanpa lulus/gagal; q-value BH atas ketujuhnya, ambang `Q_MAX`)
- S1-S3: D yang sama untuk P1, P2, P3 masing-masing (horizon 5).
- S4: D gabungan pada horizon 20.
- S5: cermin bearish, kejadian F- vs bukan-F-, horizon 5 (arah sama, tanda dibalik).
- S6: pola tanpa syarat flow: selisih bersih gabungan P1-P3 terhadap pembanding (apakah pola sendirian punya selisih).
- S7: **baseline flow**: F+ **tanpa** pola vs pembanding (apakah flow sendirian menjelaskan, sehingga pola tidak menambah apa-apa).
- Sensitivitas (dilaporkan, bukan dipilih): jendela 10 dan 40 hari, ambang celah 0,25 dan 1,0 x ATR, F+ = kuintil teratas. Tidak ada varian yang menggantikan definisi beku.

## Keterbatasan (dinyatakan sebelum hasil)
Bias penyintas (saham delisting tidak ada di VG); rights issue dikeluarkan, bukan disesuaikan; beta tidak dikontrol; sektor = klasifikasi sekarang; riwayat flow hanya sejak 2023 (sekitar 3,9 tahun, satu rezim pasar utama); foreign flow adalah proxy aliran institusi, bukan "smart money"; kejadian berkelompok di hari yang sama (satu hari pasar bisa memuat ratusan kejadian), karena itu blok per hari; definisi SMC diterjemahkan oleh kami, bukan definisi baku, sehingga hasil negatif tidak membantah praktik SMC diskresioner. Hasil retrospektif.

## Proses
1. Commit berkas ini (dengan izin pemilik) = pembekuan. 2. Kode `smc_features.py` dan `smc_research.py` + test (data sintetis, tanpa look-ahead), tanpa mengubah aturan di atas. 3. Satu run penuh `--reps 2000 --save`, simpan JSON keluaran. 4. Tulis hasil apa adanya (termasuk negatif) di `ANALISIS-SMC-FLOW.md` dengan hash commit pembeku. 5. Bahasa deskriptif, tanpa saran beli/jual dan tanpa istilah "smart money" di situs.
