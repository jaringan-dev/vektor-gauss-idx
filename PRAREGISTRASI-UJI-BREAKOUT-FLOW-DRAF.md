# Pra-registrasi (DRAF): apakah konsentrasi pembeli broker (BPI) membedakan breakout bervolume yang berlanjut dari yang gagal?

Tanggal draf: 13 Des 2026. Status: **beku** oleh commit yang memuat berkas ini (izin pemilik 13 Des 2026: "kerjakan draf praregistrasi
breakout dengan dan tanpa flow"); aturan tidak diubah sesudahnya. Return untuk uji ini belum dihitung dan baru boleh dihitung sesudah
pembekuan; hash commit pembeku dicatat di hasil (`ANALISIS-BREAKOUT-FLOW.md`). Kode belum ditulis. Uji ini retrospektif: bukan dasar
sinyal, tidak menambah tag, tidak mengubah label situs. Panel "Technical × transactions" di `/stock` tetap **Not tested** apa pun hasilnya
sampai sesudah evaluasi forward pertama (`OBSERVATION-CHECKLIST.md` §1, §5).

Latar: kerangka umum "aliran transaksi + teknikal" yang beredar (dibahas dengan pemilik 13 Des 2026) bertumpu pada satu klaim yang bisa
diuji: **aliran transaksi membedakan breakout asli dari fakeout**. Breakout yang disertai pembelian terkonsentrasi oleh beberapa broker besar
dianggap berlanjut; breakout tanpa dukungan itu, atau yang disertai penjualan terkonsentrasi ("markup untuk distribusi"), dianggap gagal.
Uji ini menjawab **satu pertanyaan primer** dengan definisi mekanis, memakai kerangka `research.py` dan pola `ta_flow_research.py`.

## Mode observasi (batas yang dipatuhi)
- Hanya data tersimpan, **in-sample**: kejadian dengan jendela return yang **selesai paling lambat 2026-11-06** (sesi terakhir sebelum
  `FREEZE_SINCE` 2026-11-09). Tidak membaca `signal_snapshot`, tidak menulis `signal_log`, tidak menjalankan `vg compute`.
- Tidak menyentuh `engine/`, `ruleset.py`, `outcomes2.py`. Tanpa panggilan feed.
- Snapshot hasil disimpan di `analysis_snapshot` dengan nama baru (`breakout_flow_research_v1`); tidak dipakai engine atau tag apa pun.

## Yang sudah dilihat sebelum pembekuan (diungkap)
- **Tumpang tindih dengan uji yang sudah gagal; peluang lolos dinilai kecil sebelum melihat hasil.**
  - `ANALISIS-SMC-FLOW.md`: P3 "BOS naik" = `close_t > max(high_(t-20..t-1))`, yaitu breakout 20 sesi yang **sama** dengan uji ini.
    Kombinasinya dengan aliran asing 5 hari F+ (sekunder S3) tidak didukung: D -0,24% [-0,84%, +0,40%], q 1,0. Uji ini berbeda dalam dua
    hal: syarat **volume** dan **breakout pertama**, dan flow primernya **BPI** (konsentrasi broker satu sesi), bukan aliran asing.
  - `ANALISIS-TEKNIKAL-FLOW.md` (13 Des 2026): B+ yang sama (tersil BPI teratas) pada RSI 14 ≤ 30 tidak didukung, D +0,15% [-0,54%, +0,85%]
    pengembangan, -1,23% di luar sampel. Cerminnya (konsentrasi jual pada RSI ≥ 70) berarah terbalik, -0,68%, tidak signifikan.
  - Uji broker (`/research`): BPI 5 sesi kuintil atas tidak lebih baik dari kuintil bawah. `ANALISIS-AKUMULASI-UPTREND.md`: tanda akumulasi
    (termasuk BPI) di saham uptrend tidak didukung. `risk_eval`: stop 2×ATR dan target 1R-3R net negatif setelah biaya.
  - Sembilan uji gabungan pola harga × aliran transaksi sebelumnya tidak ada yang menutup biaya. Uji ini menambah satu ke keluarga itu.
- Audit **frekuensi** saja (jumlah hari-saham, bukan return), VPS, koneksi read-only, tanpa feed, 13 Des 2026, memakai SQL populasi
  `ta_flow_research.signals_sql` (likuiditas, `bpi3`, rights, jendela t+5 ≤ 2026-11-06); "hari" = hari bursa yang punya kejadian.

  | Varian | Pengembangan 2023-2025: kejadian (B+) / hari (hari B+) | Di luar sampel 2026: kejadian (B+) / hari (hari B+) |
  |---|---|---|
  | **BRK primer: volume ≥ 1,5×, breakout pertama** | **1.747 (819) / 586 (440)** | **519 (245) / 135 (107)** |
  | volume ≥ 1,2×, pertama | 2.051 (969) / 612 (480) | 604 (297) / 147 (120) |
  | volume ≥ 2,0×, pertama | 1.326 (600) / 536 (372) | 389 (174) / 121 (88) |
  | volume ≥ 1,5×, tanpa syarat pertama | 3.527 (1.615) / 674 (576) | 1.100 (499) / 165 (133) |
  | tanpa syarat volume, pertama (S5) | 2.536 (1.226) / 649 (533) | 752 (373) / 157 (135) |

  Pengamatan frekuensi yang membentuk desain, dinyatakan sebelum hasil:
  - Porsi B+ pada breakout ±47%, jauh di atas dasar 33% (tersil): BPI dan breakout **tumpang tindih**, seperti F+ dan BOS di uji SMC
    (55,8%). Karena itu perbandingannya B+ vs bukan-B+ **di dalam** kejadian BRK, dan S4 (keadaan saja) wajib dilaporkan.
  - **Batas data di luar sampel**: lengan B+ hanya punya 107 hari = sekitar 21 blok efektif (hari ÷ `BLOCK` 5), di bawah `MIN_EFF_BLOCKS`
    30; lengan bukan-B+ paling banyak 135 hari = 27 blok. Dengan data sampai 2026-11-06, syarat "blok efektif kedua lengan ≥ 30 di kedua
    periode" **hampir pasti tidak terpenuhi**, sehingga putusan terbaik yang mungkin adalah **sebagian**. Tidak ada varian yang mengatasi ini
    (paling banyak 133 hari B+), jadi definisi tidak diubah untuk mengejar jumlah; putusan "didukung" hanya mungkin lewat uji forward
    sesudah evaluasi Februari 2027.
  **Tidak ada return, selisih, atau korelasi dengan return yang sudah dihitung.**

## Definisi (beku setelah commit)
Semua dari tabel tersimpan (`price_bars`, `price_adj`, `signal_components`, `tickers`, `corp_actions`, `ret2_daily`, `index_bars`,
`market_breadth2`). Fungsi teknikal dari `src/vg/technical.py` (fungsi murni, ditest).
- **Harga**: open/high/low/close × `split_factor`, volume ÷ `split_factor` (`price_adj`), seperti `ta_flow_research.BARS_SQL`. Sesi tanpa
  transaksi dilewati (`technical.traded`). Kejadian yang jendela `[t-20, t+H]`-nya memuat ex_date `rights` atau `share_count_change` untuk
  ticker itu **dikeluarkan** (`smc_research.RIGHTS_BACK`).
- **Populasi harian**: sama dengan `ta_flow_research`: rata-rata nilai transaksi 20 sesi sebelumnya (hari t tidak ikut) ≥ Rp5 miliar
  (`research.LIQUID_VALUE_IDR`), tepat 20 sesi tersedia, dan `bpi3` hari t tidak kosong.
- **Breakout** pada sesi bertransaksi t: `close_t > H20_t`, dengan `H20_t` = high tertinggi 20 sesi bertransaksi **sebelum** t
  (`technical.swing`, `SWING_N` = 20). Diketahui pada penutupan t.
- **Breakout bervolume pertama (BRK)**, keadaan primer: breakout pada t, **dan** `technical.volume_ratio` hari t (volume t ÷ rata-rata volume
  20 sesi bertransaksi sebelumnya) ≥ **1,5**, **dan** tidak ada breakout (dengan atau tanpa volume) pada 5 sesi bertransaksi sebelum t.
  Syarat terakhir mencegah hari-hari lanjutan sebuah breakout dihitung berulang.
- **BPI** = `signal_components.bpi3` hari t (`engine.scoring.BandarPower`: nilai beli bruto 3 pembeli terbesar dikurangi nilai jual bruto
  3 penjual terbesar, dibagi nilai transaksi hari itu; dari tangga broker hari t, diketahui setelah EOD t). **B+** = `bpi3` di tersil
  tertinggi populasi harian hari t; **B-** = tersil terendah (SQL `ntile(3)` per hari, urutan `bpi3, ticker`, seperti `ta_flow_research`).
- **F+** (hanya S3) = aliran asing 5 sesi beku di `PRAREGISTRASI-UJI-SMC-DRAF.md` (`smc_features.flow_ratio`), tersil tertinggi per hari,
  persis seperti `ta_flow_research.signals_sql`.
- **Return dan pembanding**: konvensi `research.load_series` tanpa perubahan: return OUTCOME v2 (`ret2_daily`: entri VWAP t+1, keluar close
  disesuaikan t+H), selisih terhadap pembanding sel ukuran × likuiditas hari yang sama (leave-out), bersih biaya `round_trip_cost`,
  winsorisasi 1/99, kontrol sektor + perubahan harga 5 hari + kekuatan 20 hari vs IHSG. Horizon 5 dan 20 sesi.
  Catatan: entri VWAP t+1 berarti uji ini mengukur "membeli sesudah breakout terlihat", bukan menangkap breakout di dalam sesi t.
- **Periode**: pengembangan 2023-01-02..2025-12-31; di luar sampel 2026-01-02..kejadian terakhir yang jendela t+H-nya selesai ≤ 2026-11-06.
  Embargo `research.embargo_for(H)` di batas keduanya. Aturan tidak diubah setelah melihat periode di luar sampel.
- Konstanta statistik dari `research.py` (BLOCK/`block_for`, REPS=2000, SEED, HURDLE_NET, MIN_EFF_BLOCKS, Q_MAX); tidak ditulis ulang.

## Hipotesis primer (satu)
**H-P**: pada kejadian BRK, horizon 5 sesi, **D = (selisih return bersih rata-rata kejadian BRK dengan B+) − (selisih return bersih
rata-rata kejadian BRK bukan-B+) > 0**, setelah kontrol di atas.
- Interval 95% D lewat bootstrap blok per hari (`smc_research.paired_diff`, `research.interval`), galat terklaster saham × waktu
  (`research.two_way`).
- **BPI membedakan breakout (didukung, retrospektif)** bila: batas bawah interval D pada pengembangan > 0, **dan** D di luar sampel > 0
  dengan p satu sisi < 0,05, **dan** blok efektif kedua lengan ≥ `MIN_EFF_BLOCKS` di kedua periode. **Tidak didukung** bila interval
  pengembangan memuat 0 atau seluruhnya di bawah 0. Selain itu: **sebagian**. (Aturan `smc_research.primary_verdict`, sama dengan dua uji
  sebelumnya.)
- **Layak dibahas sebagai sinyal** hanya bila, di atas itu, batas bawah interval selisih bersih kejadian BRK dengan B+ (terhadap pembanding)
  > `HURDLE_NET` (0,5%) pada pengembangan **dan** tandanya sama di luar sampel. Walau begitu, tidak ada tag yang dibuat sebelum evaluasi
  forward pertama selesai; hasil yang mendukung hanya menjadi kandidat praregistrasi forward sesudahnya.
- Satu uji, alfa 0,05.

## Uji sekunder (eksploratif, tanpa lulus/gagal; q-value BH atas kelimanya, ambang `Q_MAX`)
- S1: D yang sama pada horizon 20.
- S2: **"markup untuk distribusi"**: pada kejadian BRK, **D' = edge(bukan-B-) − edge(B-)**, horizon 5 (positif = breakout yang disertai
  penjualan terkonsentrasi lebih buruk).
- S3: aliran asing: pada kejadian BRK, D = edge(F+) − edge(bukan-F+), horizon 5 (versi bervolume dan pertama dari SMC S3 yang gagal).
- S4: keadaan saja: selisih bersih semua kejadian BRK (tanpa syarat flow) terhadap pembanding, horizon 5.
- S5: syarat volume: pada breakout pertama **tanpa** syarat volume, D = edge(B+) − edge(bukan-B+), horizon 5 (apakah syarat volume yang
  membuat perbedaan, bila ada).
- Sensitivitas (dilaporkan, tidak dipilih): rasio volume ≥ 1,2 dan ≥ 2,0; tanpa syarat "breakout pertama"; B+ = kuintil teratas.
  Tidak ada varian yang menggantikan definisi beku.

## Yang sengaja tidak diuji di sini
Retest/pullback ke area breakout, pantulan di support, divergensi, dan aturan keluar (stop, ambil untung bertahap) dari kerangka yang sama:
masing-masing butuh definisi dan uji sendiri, dan menggabungkannya ke sini akan menambah derajat kebebasan sesudah melihat data. Aturan
keluar berbasis ATR sudah diuji (`risk_eval`, net negatif).

## Keterbatasan (dinyatakan sebelum hasil)
Bias penyintas (saham delisting tidak ada di VG); rights issue dikeluarkan, bukan disesuaikan; beta tidak dikontrol; sektor = klasifikasi
sekarang; riwayat broker hanya sejak 2023 (sekitar 3,8 tahun, satu rezim pasar utama); BPI dihitung dari top-25 tangga broker, bukan seluruh
transaksi, dan "konsentrasi pembeli" bukan bukti niat atau "bandar"; breakout berkelompok di hari pasar naik, karena itu blok per hari;
ambang 20 sesi dan 1,5× adalah konvensi, bukan hasil kalibrasi; entri VWAP t+1 sesudah lonjakan bisa membuat hasil lebih buruk dari harga
penutupan t; periode di luar sampel pendek (≤ 10 bulan) dan dipotong di 2026-11-06 karena mode observasi. Hasil retrospektif.

## Proses
1. Commit berkas ini, dengan izin pemilik = pembekuan.
2. Kode `src/vg/breakout_flow_research.py` + perintah `vg research-breakout-flow` + test (data sintetis, tanpa look-ahead, uji paritas
   dengan `vg.technical`, uji bahwa definisi di berkas ini sama byte-per-byte dengan commit pembeku), tanpa mengubah aturan di atas.
   Perintah didaftarkan di `ARCHITECTURE.md`. Setiap langkah dengan izin pemilik.
3. Satu run penuh `--reps 2000 --save` di VPS (hanya membaca tabel; `nice`, di luar jendela EOD, tidak bersamaan dengan backfill).
4. Tulis hasil apa adanya (termasuk negatif) di `ANALISIS-BREAKOUT-FLOW.md` dengan hash commit pembeku, dan satu baris di
   `RINGKASAN-PENGUJIAN.md`.
5. Bahasa deskriptif, tanpa saran beli/jual; label situs tidak berubah.
