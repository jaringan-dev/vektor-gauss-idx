# Pra-registrasi (DRAF): apakah konsentrasi pembeli broker (BPI) menambah informasi di atas keadaan teknikal (RSI, Bollinger)?

Tanggal draf: 13 Des 2026. Status: **beku** oleh commit yang memuat berkas ini (izin pemilik 13 Des 2026); aturan tidak diubah sesudahnya.
Return untuk uji ini baru dihitung sesudah pembekuan, dan hash commit pembeku dicatat di hasil (`ANALISIS-TEKNIKAL-FLOW.md`). Uji ini
retrospektif: bukan dasar sinyal, tidak menambah tag, tidak mengubah label situs. Panel "Technical × transactions" di `/stock` tetap
**Not tested** apa pun hasilnya sampai sesudah evaluasi forward pertama (`OBSERVATION-CHECKLIST.md` §1, §5).

Latar: panel `/stock` (deploy `b20b3af`, 13 Des 2026) menyandingkan bacaan teknikal klasik dengan aliran transaksi. Pertanyaan yang wajar
dari tampilan itu: bila sebuah saham berada di keadaan teknikal tertentu, apakah hari yang disertai pembelian terkonsentrasi oleh beberapa
broker besar berbeda nasibnya dari hari tanpa itu? Uji ini menjawab **satu pertanyaan primer** dengan definisi mekanis, memakai kerangka
`research.py` dan pola uji `smc_research.py`.

## Mode observasi (batas yang dipatuhi)
- Hanya data tersimpan, **in-sample**: kejadian dengan jendela return yang **selesai paling lambat 2026-11-06** (sesi terakhir sebelum
  `FREEZE_SINCE` 2026-11-09). Tidak membaca `signal_snapshot`, tidak menulis `signal_log`, tidak menjalankan `vg compute`.
- Tidak menyentuh `engine/`, `ruleset.py`, `outcomes2.py`. Tanpa panggilan feed.
- Snapshot hasil disimpan di `analysis_snapshot` dengan nama baru (`ta_flow_research_v1`); tidak dipakai engine atau tag apa pun.

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Riset terkait yang sudah selesai dan membentuk desain:
  - `ANALISIS-SMC-FLOW.md` (FVG / sweep / BOS × aliran asing): tidak didukung. Karena itu uji ini **tidak** memakai pola SMC dan
    **tidak** memakai aliran asing sebagai syarat primer.
  - `ANALISIS-AKUMULASI-UPTREND.md` (uptrend MA × tanda akumulasi, termasuk BPI jendela): tidak didukung, arahnya justru negatif. Karena itu
    keadaan teknikal primer di sini adalah **RSI rendah**, bukan uptrend. Tumpang tindih diakui: BPI pernah menjadi salah satu tanda
    akumulasi di uji itu.
  - Uji broker (`/research`): BPI 5 sesi rata-rata (top kelima) tidak menunjukkan edge. Uji ini memakai BPI top-3 **satu sesi** dalam
    keadaan RSI tertentu, pertanyaan yang belum diuji.
- Audit cakupan (SELECT saja, tanpa feed, 13 Des 2026, VPS):
  - `signal_components.bpi3` terisi sejak 2023: 73.898 (2023), 70.616 (2024), 86.985 (2025), 78.162 (2026) baris; 0 sebelum 2023.
  - `broker_levels` dan `broker_flows_full` 2023-01-02..2026-12-11 (940 hari); `ret2_daily` r5/r20 sampai 2026-11-27.
- **Frekuensi** kejadian saja (jumlah hari-saham, bukan return), dari `vg.technical` atas harga tersimpan (2023-01-02..2026-11-06,
  populasi likuid seperti di bawah): 174.613 hari-saham likuid, 169.989 (97,4%) punya `bpi3`.
  RSI 14 ≤ 30: 5.901 di pengembangan (5.752 dengan BPI), 3.545 di 2026 (3.259 dengan BPI).
  RSI 14 ≥ 70: 9.610 di pengembangan, 2.568 di 2026. Bollinger sempit (peringkat lebar ≤ 0,20): 24.072 di pengembangan, 8.184 di 2026.
  Angka 2026 belum dipotong oleh syarat jendela return lengkap. **Tidak ada return, selisih, atau korelasi dengan return yang sudah dihitung.**

## Definisi (beku setelah commit)
Semua dari tabel tersimpan (`price_bars`, `price_adj`, `signal_components`, `tickers`, `corp_actions`, `ret2_daily`, `index_bars`,
`market_breadth2`). Spesifikasi yang bisa dibaca: `src/vg/technical.py` (fungsi murni, ditest sejak `0ddfc50`).
- **Harga**: open/high/low/close × `split_factor`, volume ÷ `split_factor` (`price_adj`). Sesi tanpa transaksi (volume 0 atau high/low 0)
  dilewati, seperti ATR engine (BL-14). Rights issue tidak disesuaikan: kejadian yang jendela `[t-20, t+H]`-nya memuat ex_date `rights`
  atau `share_count_change` untuk ticker itu **dikeluarkan** (aturan `smc_research.RIGHTS_BACK`).
- **Populasi harian**: rata-rata nilai transaksi 20 sesi bertransaksi sebelumnya (hari t tidak ikut) ≥ Rp5 miliar
  (`research.LIQUID_VALUE_IDR`), dan `bpi3` hari t tidak kosong.
- **RSI 14** = `technical.rsi` (Wilder) atas close sesi bertransaksi; diketahui pada penutupan t.
- **Bollinger sempit** = `technical.bollinger` 20/2; peringkat lebar hari t di antara lebar yang terdefinisi pada 120 sesi bertransaksi
  sampai t ≤ 0,20 (`technical._rank`, `SQUEEZE_LOOKBACK`), dengan syarat tambahan uji ini: minimal 60 lebar terdefinisi di jendela itu
  (`technical._rank` sendiri hanya butuh 2; tanpa syarat ini saham baru tercatat dengan peringkat dari jendela pendek).
- **BPI** = `signal_components.bpi3` hari t (`engine.scoring.BandarPower`: nilai beli bruto 3 pembeli terbesar dikurangi nilai jual bruto
  3 penjual terbesar, dibagi nilai transaksi hari itu, rentang −1..1; dari tangga broker hari t, diketahui setelah EOD t). Positif = sisi
  beli lebih terkonsentrasi daripada sisi jual. **B+** = `bpi3` termasuk tersil tertinggi di antara populasi harian hari t; **B-** = tersil terendah. Tersil seperti
  `smc_features.bucket` (SQL `ntile(3)`).
- **F+** (hanya uji S3) = definisi aliran asing beku di `PRAREGISTRASI-UJI-SMC-DRAF.md` (`smc_features.flow_ratio`, tersil tertinggi).
- **Return dan pembanding**: konvensi `research.load_series` tanpa perubahan: return OUTCOME v2 (`ret2_daily`: entri VWAP t+1, keluar
  close disesuaikan t+H), selisih terhadap pembanding sel ukuran × likuiditas hari yang sama (leave-out), bersih biaya
  `round_trip_cost`, winsorisasi 1/99, kontrol sektor + perubahan harga 5 hari + kekuatan 20 hari vs IHSG. Horizon 5 dan 20 sesi.
- **Periode**: pengembangan 2023-01-02..2025-12-31; di luar sampel 2026-01-02..kejadian terakhir yang jendela t+H-nya selesai
  ≤ 2026-11-06. Embargo `research.embargo_for(H)` di batas keduanya. Aturan tidak diubah setelah melihat periode di luar sampel.
- Konstanta statistik dari `research.py` (BLOCK/`block_for`, REPS=2000, SEED, HURDLE_NET, MIN_EFF_BLOCKS, Q_MAX); tidak ditulis ulang.

## Hipotesis primer (satu)
**H-P**: pada kejadian RSI 14 ≤ 30, horizon 5 sesi, **D = (selisih return bersih rata-rata kejadian B+) − (selisih return bersih rata-rata
kejadian bukan-B+) > 0**, setelah kontrol di atas.
- Interval 95% D lewat bootstrap blok per hari (`smc_research.paired_diff`, `research.interval`), galat terklaster saham × waktu
  (`research.two_way`).
- **Nilai tambah BPI didukung (retrospektif)** bila: batas bawah interval D pada pengembangan > 0, **dan** D di luar sampel > 0 dengan
  p satu sisi < 0,05, **dan** blok efektif kedua lengan ≥ `MIN_EFF_BLOCKS` di kedua periode. **Tidak didukung** bila interval pengembangan
  memuat 0 atau seluruhnya di bawah 0. Selain itu: **sebagian**.
- **Layak dibahas sebagai sinyal** hanya bila, di atas itu, batas bawah interval selisih bersih kejadian B+ (terhadap pembanding)
  > `HURDLE_NET` (0,5%) pada pengembangan **dan** tandanya sama di luar sampel. Walau begitu, tidak ada tag yang dibuat sebelum evaluasi
  forward pertama selesai; hasil yang mendukung hanya menjadi kandidat praregistrasi forward sesudahnya.
- Satu uji, alfa 0,05.

## Uji sekunder (eksploratif, tanpa lulus/gagal; q-value BH atas kelimanya, ambang `Q_MAX`)
- S1: D yang sama pada horizon 20.
- S2: cermin: kejadian RSI 14 ≥ 70, **D' = edge(bukan-B-) − edge(B-)**, horizon 5 (positif = konsentrasi jual menambah informasi ke bawah).
- S3: kejadian Bollinger sempit, D = edge(F+) − edge(bukan-F+), horizon 5 (aliran asing, keadaan teknikal yang tidak diuji di SMC).
- S4: keadaan saja: selisih bersih kejadian RSI 14 ≤ 30 (semua, tanpa syarat BPI) terhadap pembanding, horizon 5.
- S5: BPI saja: selisih bersih hari B+ **tanpa** RSI 14 ≤ 30 terhadap pembanding, horizon 5 (apakah BPI sendirian sudah menjelaskan).
- Sensitivitas (dilaporkan, tidak dipilih): RSI ≤ 25 dan ≤ 35; B+ = kuintil teratas; Bollinger peringkat ≤ 0,10. Tidak ada varian yang
  menggantikan definisi beku.

## Keterbatasan (dinyatakan sebelum hasil)
Bias penyintas (saham delisting tidak ada di VG); rights issue dikeluarkan, bukan disesuaikan; beta tidak dikontrol; sektor = klasifikasi
sekarang; riwayat broker hanya sejak 2023 (sekitar 3,8 tahun, satu rezim pasar utama); BPI dihitung dari top-25 tangga broker, bukan seluruh
transaksi, dan "konsentrasi pembeli" bukan bukti niat atau "bandar"; RSI ≤ 30 berkelompok di hari pasar turun (ratusan kejadian sehari),
karena itu blok per hari; ambang 30/70 adalah konvensi, bukan hasil kalibrasi; periode di luar sampel pendek (≤ 10 bulan) dan dipotong di
2026-11-06 karena mode observasi. Hasil retrospektif.

## Proses
1. Commit berkas ini, dengan izin pemilik = pembekuan (status di atas diubah menjadi "beku" di commit yang sama).
2. Kode `src/vg/ta_flow_research.py` + perintah `vg research-ta-flow` + test (data sintetis, tanpa look-ahead, uji paritas dengan
   `vg.technical`), tanpa mengubah aturan di atas. Perintah didaftarkan di `ARCHITECTURE.md`.
3. Satu run penuh `--reps 2000 --save` di VPS (hanya membaca tabel; `nice`, di luar jendela EOD, tidak bersamaan dengan backfill).
4. Tulis hasil apa adanya (termasuk negatif) di `ANALISIS-TEKNIKAL-FLOW.md` dengan hash commit pembeku.
5. Bahasa deskriptif, tanpa saran beli/jual; label situs tidak berubah.
