# Pra-registrasi (DRAF): apakah zona harga di halaman saham (masuk di bawah/di dalam pita biaya, stop dan target dari riwayat saham itu sendiri) menghasilkan return bersih positif?

Tanggal draf: 19 Nov 2026. Status: **draf; aturan menjadi beku oleh commit yang memuat berkas ini** (dengan izin pemilik). Return aturan ini dihitung sesudahnya, dan hash commit pembeku dicatat di hasil (`ANALISIS-ZONA-EDGE.md`). Uji ini retrospektif: bukan dasar sinyal; label panel "Price zones" tetap **Not tested** kecuali hasilnya mendukung.
Latar: panel "Price zones" (`838b556`) menampilkan, untuk tiap saham, level harga yang tersentuh di q% jendela 5/10 sesi miliknya sendiri, plus pita "harga rata-rata pembeli terbesar dan VWAP reguler". Kalibrasi (`ANALISIS-KALIBRASI-ZONA-HARGA.md`) hanya memeriksa bahwa q% benar; ia tidak menjawab apakah **aturan** yang bisa dibaca dari panel itu untung. Aturan tetap lama (stop 2 x ATR, target 1R-3R) sudah dinilai: net negatif (`risk_eval_v1`, 15 Nov).

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Hasil kalibrasi di atas dan hasil `risk_eval_v1` (aturan ATR lama), serta hasil uji BPI 8 Nov (kuintil atas tidak lebih baik dari bawah). **Tidak ada return dari aturan zona di bawah yang sudah dihitung.**
- Hitungan jumlah saja (SELECT di VPS, 19 Nov 2026): hari-saham likuid (definisi di bawah) 2023-01-02..2026-11-18: 177.069, terdiri dari 127.337 pengembangan dan 49.732 di luar sampel; 924 sesi, 635 ticker; 170.800 (96%) di antaranya punya tangga pembeli kotor (`broker_levels`, sisi B) pada hari itu.
- Konsekuensi yang diketahui sebelum uji: biaya bolak-balik 1,7% besar dibanding target mekanis (level "high 25%" sekitar +3% sampai +5%). Karena itu hasil mungkin negatif; ini dicatat di muka dan tidak mengubah definisi.

## Definisi (beku)
Semua dari tabel tersimpan (`price_bars`, `price_adj`, `corp_actions`, `broker_levels`, `signal_components`); tanpa panggilan feed. Kode memakai ulang `zones.py`, `zones_check.levels_at`, `risk_eval.trace` dan `outcomes2.entry_vwap`.
- **Harga**: OHLC dikalikan `split_factor` dari `price_adj`. Rights issue tidak disesuaikan: (a) kejadian yang jendelanya `[t-20, t+H+1]` memuat ex_date `rights` atau `share_count_change` ticker itu dikeluarkan; (b) jendela riwayat `[j, j+H]` yang memuatnya dikeluarkan dari perhitungan level.
- **Populasi harian**: nilai transaksi rata-rata 20 sesi sebelumnya (t tidak ikut) >= Rp5 miliar (`research.LIQUID_VALUE_IDR`), 20 sesi lengkap, OHLC > 0.
- **Horizon H** = 10 sesi (utama), 5 (sekunder). **Level pada penutupan t**, hanya dari jendela riwayat yang jalurnya sudah selesai pada t (`zones_check.levels_at`, 750 jendela terakhir, minimal 100): `stop_t = close_t x (1 + MAE_q20)` dan `target_t = close_t x (1 + MFE_(1-0,25))`, yaitu level "low 20%" dan "high 25%" di panel, **tanpa pembulatan tick**.
- **Entri**: VWAP semua papan sesi t+1 (`outcomes2.entry_vwap`, toleransi 2%); tanpa VWAP sah = tidak ada trade. Bila `entry <= stop_t` atau `entry >= target_t`, tidak ada trade (dihitung dan dilaporkan).
- **Keluar**: ulang H bar sesudah bar entri dengan `risk_eval.trace` (gap di bar pembuka keluar di harga buka; stop dulu bila stop dan target di satu bar); tanpa sentuhan, keluar di close bar ke-H. **Net** = harga keluar / entri - 1 - 0,017 (`risk_eval.ROUND_TRIP_COST`, sama dengan gerbang forward-test).
- **Pita biaya**: `cost10_t` = rata-rata tertimbang nilai (disesuaikan split) harga 5 pembeli kotor terbesar per hari selama 10 sesi sampai t (>= 5 hari tangga ada); `vwap10_t` = VWAP papan reguler 10 sesi sampai t ((nilai - nilai nego) / (volume - volume nego), >= 5 sesi sah). `hi_t = max(cost10_t, vwap10_t)`; bila salah satu tak ada, hari itu tak masuk lengan pita.
- **Lengan**: **Z-IN** = trade pada hari `close_t <= hi_t` (di dalam atau di bawah pita); **Z-OUT** = trade pada hari `close_t > hi_t`; **Z-ALL** = semua trade; **HOLD** = tanpa stop/target: entri sama, keluar close bar ke-H, net sama, pada hari-saham yang sama.
- Periode: pengembangan 2023-01-02..2025-12-31; di luar sampel 2026-01-02..sesi terakhir dengan jalur H+1 bar lengkap. Aturan tidak boleh diubah setelah melihat periode di luar sampel.
- Statistik dari `research.py` (BLOCK=5, REPS=2000, SEED, HURDLE_NET=0,5%, MIN_EFF_BLOCKS=30, Q_MAX=0,10); selisih memakai bootstrap blok **berpasangan per hari** (kedua lengan diambil dengan blok yang sama), blok = H sesi.

## Hipotesis primer (satu)
**H-P**: untuk aturan di atas pada H = 10, **D = (rata-rata net trade Z-IN) - (rata-rata net trade Z-OUT) > 0**.
- Interval 95% D lewat bootstrap blok berpasangan; blok efektif = hari berisi trade dibagi 5.
- **Pita biaya memisahkan hasil (retrospektif)** bila: batas bawah interval D pada pengembangan > 0, **dan** D di luar sampel > 0 dengan p satu sisi < 0,05, **dan** blok efektif >= `MIN_EFF_BLOCKS`. **Tidak didukung** bila interval pengembangan memuat 0. Selain itu: **sebagian**.
- **Layak dibahas sebagai aturan** hanya bila, tambahan di atas, batas bawah interval rata-rata net Z-IN > `HURDLE_NET` (0,5%) pada pengembangan **dan** tanda sama di luar sampel. Bila tidak, pita mungkin memisahkan hasil tetapi aturannya tidak membayar biaya.
- Diuji sendiri pada alfa 0,05 dua sisi (satu uji).

## Uji sekunder (eksploratif, tanpa lulus/gagal; q-value BH atas kelimanya, ambang `Q_MAX`)
- S1: rata-rata net Z-ALL dikurangi rata-rata net HOLD pada hari-saham sama (apakah stop/target menambah dibanding hold).
- S2: selisih HOLD antara hari Z-IN dan Z-OUT (apakah pita saja yang berarti, tanpa stop/target).
- S3: Z-IN dipecah "di bawah pita" (`close_t < min(cost10, vwap10)`) vs "di dalam pita"; selisih net antara keduanya.
- S4: H-P pada H = 5.
- S5: di dalam Z-IN, hari dengan `bpi5` di kuintil teratas antar saham hari itu vs lainnya (BPI hanya konteks; bila ada beda, dilaporkan, tidak menjadi aturan).
- Sensitivitas (dilaporkan, bukan dipilih): pasangan (stop q10, target q50), (q10, q25), (q20, q50); biaya 0,4% dan 1,0%; 3 dan 10 pembeli teratas; pita hanya `cost10`. Tidak ada varian yang menggantikan definisi beku.

## Keterbatasan (dinyatakan sebelum hasil)
Bias penyintas (saham delisting tidak ada); rights dikeluarkan, bukan disesuaikan; tanpa kontrol beta, sektor atau momentum, sehingga selisih Z-IN vs Z-OUT dapat mencerminkan momentum jangka pendek (di bawah pita berarti harga turun belakangan), bukan "zona"; pembulatan tick diabaikan; tangga pembeli hanya top 25 per hari (batas bawah biaya modal); VWAP semua papan memuat nego; level dihitung dari tiga tahun terakhir milik saham itu (satu rezim); biaya 1,7% datar (spread, dampak harga dan komisi digabung); satu hari pasar memuat ratusan trade yang berkorelasi, karena itu blok per hari; hasil retrospektif dan bukan saran.

## Proses
1. Commit berkas ini (dengan izin pemilik) = pembekuan. 2. Kode `zones_research.py` + test sintetis (tanpa look-ahead, hand-checkable), tanpa mengubah aturan di atas. 3. Satu run penuh `--reps 2000 --save`, simpan JSON keluaran. 4. Tulis hasil apa adanya (termasuk negatif) di `ANALISIS-ZONA-EDGE.md` dengan hash commit pembeku. 5. Bahasa deskriptif, tanpa saran beli/jual; label panel hanya berubah bila syarat "layak" terpenuhi.
