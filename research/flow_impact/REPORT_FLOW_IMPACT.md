# Flow impact: Foreign / Retail / Non-retail vs harga IDX

**Status: Not tested** dalam arti AGENTS.md §5. Eksplorasi in-sample, data `session_date` 2023-01-02 s/d 2026-11-06 (sebelum 2026-11-09). Tidak ada klaim prediktif; butuh pra-registrasi + uji ke depan lewat `research.py` / `edge_inference.py`.

## 0. Definisi dan cek kualitas data

- `ffi`, `rfi`: dari `broker_flows_full` (nilai rupiah). Foreign = `side_flag='F'` (daftar statis `FOREIGN_BROKERS`); retail = broker `RETAIL_BROKERS` (AG, CP, PD, XC, XL, YP) yang bukan foreign. Dibagi `price_bars.value`.
- `ifi = -(ffi+rfi)` adalah **sisa**: domestik non-retail ditambah semua salah klasifikasi broker. Tidak ada kolom non-retail eksplisit, jadi zero-sum tidak bisa diverifikasi, hanya ditegaskan oleh definisi.
- **Identitas aljabar**: `ffi + ifi + rfi = 0` (galat maks 1.1e-16) sehingga `ffi + ifi ≡ -rfi`. Akibatnya `caf_5d` = -(jumlah 5 hari rfi), `ae` dan `kyle_lambda` hanya fungsi dari `rfi`, dan `fia`/`srd` bukan sinyal 'smart money' independen. Regresi tidak bisa memuat ketiganya (singular): `ifi` dikeluarkan.
- **Cakupan broker terbatas**: dari 850,856 saham-hari sejak 2023-01-02, hanya 184,920 (21.7%; 923 saham) punya data `broker_flows_full` (total beli broker = value; di baris itu selalu cocok). Pada saham-hari dengan value >= Rp 5 M cakupannya 2.0% (3,172 baris). Sampel analisis (arus ada, adv_20 ada) condong ke saham kecil-menengah; hasil TIDAK berlaku untuk saham besar. Segmen 'Liquid' = 2 kuintil teratas adv_20 *dalam sampel ini*, bukan saham likuid pasar. Baris dengan adv_20 >= Rp 5 M: 5,920.
- Pemilihan saham-hari yang punya data broker tidak acak (hasil backfill terpisah); bias seleksi tidak bisa dinilai dari data ini.
- Baris arus tanpa data tetap berada di deret (NaN) agar jendela rolling 20/5 hari tidak melompati hari; proporsi baris dengan lompatan >5 hari kalender: 0.65%.
- Spearman `ffi` (nilai broker) vs `ffi_vol` (lembar asing price_bars): 0.327.
- Hari ex-date rights ditandai (95); return yang melewatinya dibuang (price_adj tidak menyesuaikan rights). Return dihitung dari close × `split_factor`. Winsor 1%/99% pada regresi dan rata-rata kuintil.
- Z-score 20 hari: `min_periods=10`, di-shift(1). `adv_20` di-shift(1). IC cross-sectional per hari (min 30 saham), t-stat Newey-West (lag = horizon). Holm dipakai atas seluruh uji forward (4 horizon × 8 fitur) per segmen. `pooled_rho` memakai p naif, jadi diabaikan; tidak dilaporkan p-nya.

## 1. Rank IC (Spearman) — All  (saham-hari: 183,215)

| feature | target | mean_ic | t_nw | p_holm | pooled_rho | n_days |
|---|---|---|---|---|---|---|
| ffi | ret_1d | -0.0285 | -9.98 | 0.0000 | -0.0281 | 905 |
| ffi | fwd_ret_1d | 0.0050 | 1.97 | 0.1462 | 0.0066 | 904 |
| ffi | fwd_ret_3d | 0.0116 | 3.73 | 0.0016 | 0.0120 | 902 |
| ffi | fwd_ret_5d | 0.0131 | 4.05 | 0.0005 | 0.0147 | 900 |
| ffi | fwd_ret_10d | 0.0128 | 3.58 | 0.0024 | 0.0151 | 895 |
| ifi | ret_1d | -0.0014 | -0.52 | 1.0000 | -0.0070 | 905 |
| ifi | fwd_ret_1d | 0.0214 | 8.52 | 0.0000 | 0.0224 | 904 |
| ifi | fwd_ret_3d | 0.0206 | 7.21 | 0.0000 | 0.0214 | 902 |
| ifi | fwd_ret_5d | 0.0202 | 6.34 | 0.0000 | 0.0206 | 900 |
| ifi | fwd_ret_10d | 0.0173 | 5.27 | 0.0000 | 0.0164 | 895 |
| rfi | ret_1d | -0.0424 | -15.35 | 0.0000 | -0.0285 | 905 |
| rfi | fwd_ret_1d | -0.0286 | -10.72 | 0.0000 | -0.0303 | 904 |
| rfi | fwd_ret_3d | -0.0290 | -9.86 | 0.0000 | -0.0291 | 902 |
| rfi | fwd_ret_5d | -0.0288 | -8.51 | 0.0000 | -0.0296 | 900 |
| rfi | fwd_ret_10d | -0.0235 | -6.31 | 0.0000 | -0.0246 | 895 |
| srd | ret_1d | 0.0323 | 9.07 | 0.0000 | 0.0226 | 904 |
| srd | fwd_ret_1d | 0.0170 | 5.42 | 0.0000 | 0.0204 | 903 |
| srd | fwd_ret_3d | 0.0145 | 4.46 | 0.0001 | 0.0171 | 901 |
| srd | fwd_ret_5d | 0.0083 | 2.41 | 0.0634 | 0.0126 | 899 |
| srd | fwd_ret_10d | 0.0027 | 0.70 | 0.4840 | 0.0073 | 894 |
| fia | ret_1d | 0.0005 | 0.21 | 1.0000 | -0.0007 | 905 |
| fia | fwd_ret_1d | -0.0138 | -5.41 | 0.0000 | -0.0129 | 904 |
| fia | fwd_ret_3d | -0.0135 | -4.68 | 0.0000 | -0.0118 | 902 |
| fia | fwd_ret_5d | -0.0140 | -4.45 | 0.0001 | -0.0120 | 900 |
| fia | fwd_ret_10d | -0.0148 | -4.16 | 0.0003 | -0.0135 | 895 |
| ae | ret_1d | 0.9286 | 547.89 | 0.0000 | 0.9485 | 905 |
| ae | fwd_ret_1d | -0.0178 | -4.58 | 0.0001 | 0.0065 | 904 |
| ae | fwd_ret_3d | -0.0235 | -5.61 | 0.0000 | 0.0037 | 902 |
| ae | fwd_ret_5d | -0.0231 | -5.00 | 0.0000 | -0.0020 | 900 |
| ae | fwd_ret_10d | -0.0153 | -3.12 | 0.0090 | -0.0085 | 895 |
| caf_5d | ret_1d | 0.0347 | 8.74 | 0.0000 | 0.0379 | 903 |
| caf_5d | fwd_ret_1d | 0.0217 | 5.56 | 0.0000 | 0.0255 | 902 |
| caf_5d | fwd_ret_3d | 0.0197 | 3.75 | 0.0016 | 0.0231 | 900 |
| caf_5d | fwd_ret_5d | 0.0212 | 3.37 | 0.0045 | 0.0249 | 898 |
| caf_5d | fwd_ret_10d | 0.0120 | 1.72 | 0.1707 | 0.0142 | 893 |
| ffi_vol | ret_1d | 0.0747 | 23.44 | 0.0000 | 0.0815 | 905 |
| ffi_vol | fwd_ret_1d | 0.0305 | 11.97 | 0.0000 | 0.0365 | 904 |
| ffi_vol | fwd_ret_3d | 0.0281 | 9.55 | 0.0000 | 0.0369 | 902 |
| ffi_vol | fwd_ret_5d | 0.0253 | 7.91 | 0.0000 | 0.0362 | 900 |
| ffi_vol | fwd_ret_10d | 0.0174 | 4.63 | 0.0001 | 0.0232 | 895 |

## 1. Rank IC (Spearman) — Liquid (2 kuintil teratas adv_20 >= Rp 626 jt)  (saham-hari: 73,286)

| feature | target | mean_ic | t_nw | p_holm | pooled_rho | n_days |
|---|---|---|---|---|---|---|
| ffi | ret_1d | 0.0283 | 6.54 | 0.0000 | 0.0306 | 905 |
| ffi | fwd_ret_1d | 0.0111 | 2.79 | 0.0641 | 0.0129 | 904 |
| ffi | fwd_ret_3d | 0.0118 | 2.53 | 0.1102 | 0.0142 | 902 |
| ffi | fwd_ret_5d | 0.0078 | 1.53 | 0.5028 | 0.0144 | 900 |
| ffi | fwd_ret_10d | 0.0048 | 0.77 | 0.6235 | 0.0135 | 895 |
| ifi | ret_1d | -0.0014 | -0.32 | 0.7502 | -0.0113 | 905 |
| ifi | fwd_ret_1d | 0.0151 | 3.54 | 0.0093 | 0.0207 | 904 |
| ifi | fwd_ret_3d | 0.0163 | 3.49 | 0.0104 | 0.0210 | 902 |
| ifi | fwd_ret_5d | 0.0150 | 2.97 | 0.0392 | 0.0200 | 900 |
| ifi | fwd_ret_10d | 0.0168 | 3.16 | 0.0251 | 0.0176 | 895 |
| rfi | ret_1d | -0.0621 | -14.19 | 0.0000 | -0.0445 | 905 |
| rfi | fwd_ret_1d | -0.0269 | -6.26 | 0.0000 | -0.0337 | 904 |
| rfi | fwd_ret_3d | -0.0268 | -5.53 | 0.0000 | -0.0306 | 902 |
| rfi | fwd_ret_5d | -0.0223 | -4.09 | 0.0012 | -0.0296 | 900 |
| rfi | fwd_ret_10d | -0.0193 | -3.12 | 0.0272 | -0.0239 | 895 |
| srd | ret_1d | 0.0532 | 9.67 | 0.0000 | 0.0382 | 878 |
| srd | fwd_ret_1d | 0.0193 | 3.82 | 0.0035 | 0.0281 | 877 |
| srd | fwd_ret_3d | 0.0181 | 3.24 | 0.0215 | 0.0244 | 875 |
| srd | fwd_ret_5d | 0.0111 | 1.95 | 0.3102 | 0.0190 | 873 |
| srd | fwd_ret_10d | 0.0084 | 1.26 | 0.6235 | 0.0124 | 868 |
| fia | ret_1d | -0.0120 | -2.67 | 0.0151 | -0.0137 | 905 |
| fia | fwd_ret_1d | -0.0141 | -3.30 | 0.0191 | -0.0145 | 904 |
| fia | fwd_ret_3d | -0.0129 | -2.71 | 0.0747 | -0.0109 | 902 |
| fia | fwd_ret_5d | -0.0121 | -2.54 | 0.1102 | -0.0093 | 900 |
| fia | fwd_ret_10d | -0.0182 | -3.26 | 0.0212 | -0.0150 | 895 |
| ae | ret_1d | 0.9154 | 391.44 | 0.0000 | 0.9457 | 905 |
| ae | fwd_ret_1d | -0.0185 | -3.63 | 0.0067 | 0.0080 | 904 |
| ae | fwd_ret_3d | -0.0180 | -3.45 | 0.0116 | 0.0141 | 902 |
| ae | fwd_ret_5d | -0.0135 | -2.44 | 0.1186 | 0.0018 | 900 |
| ae | fwd_ret_10d | -0.0065 | -1.18 | 0.6235 | -0.0153 | 895 |
| caf_5d | ret_1d | 0.0409 | 7.44 | 0.0000 | 0.0477 | 840 |
| caf_5d | fwd_ret_1d | 0.0200 | 3.69 | 0.0056 | 0.0286 | 839 |
| caf_5d | fwd_ret_3d | 0.0233 | 3.24 | 0.0215 | 0.0275 | 837 |
| caf_5d | fwd_ret_5d | 0.0259 | 3.05 | 0.0324 | 0.0315 | 835 |
| caf_5d | fwd_ret_10d | 0.0188 | 2.08 | 0.2620 | 0.0165 | 828 |
| ffi_vol | ret_1d | 0.1404 | 28.07 | 0.0000 | 0.1383 | 905 |
| ffi_vol | fwd_ret_1d | 0.0354 | 8.31 | 0.0000 | 0.0451 | 904 |
| ffi_vol | fwd_ret_3d | 0.0282 | 5.60 | 0.0000 | 0.0450 | 902 |
| ffi_vol | fwd_ret_5d | 0.0226 | 4.10 | 0.0012 | 0.0433 | 900 |
| ffi_vol | fwd_ret_10d | 0.0114 | 1.68 | 0.4638 | 0.0214 | 895 |

## 1. Rank IC (Spearman) — Illiquid (3 kuintil terbawah adv_20 < Rp 626 jt)  (saham-hari: 109,929)

| feature | target | mean_ic | t_nw | p_holm | pooled_rho | n_days |
|---|---|---|---|---|---|---|
| ffi | ret_1d | -0.0681 | -20.11 | 0.0000 | -0.0753 | 904 |
| ffi | fwd_ret_1d | 0.0023 | 0.71 | 0.9510 | 0.0010 | 903 |
| ffi | fwd_ret_3d | 0.0123 | 3.25 | 0.0093 | 0.0096 | 901 |
| ffi | fwd_ret_5d | 0.0169 | 4.26 | 0.0003 | 0.0141 | 899 |
| ffi | fwd_ret_10d | 0.0179 | 4.39 | 0.0002 | 0.0147 | 894 |
| ifi | ret_1d | 0.0031 | 0.99 | 0.3213 | -0.0012 | 904 |
| ifi | fwd_ret_1d | 0.0249 | 7.92 | 0.0000 | 0.0239 | 903 |
| ifi | fwd_ret_3d | 0.0227 | 6.42 | 0.0000 | 0.0219 | 901 |
| ifi | fwd_ret_5d | 0.0230 | 6.07 | 0.0000 | 0.0214 | 899 |
| ifi | fwd_ret_10d | 0.0191 | 4.78 | 0.0000 | 0.0168 | 894 |
| rfi | ret_1d | -0.0343 | -10.60 | 0.0000 | -0.0204 | 904 |
| rfi | fwd_ret_1d | -0.0302 | -9.26 | 0.0000 | -0.0282 | 903 |
| rfi | fwd_ret_3d | -0.0310 | -8.77 | 0.0000 | -0.0282 | 901 |
| rfi | fwd_ret_5d | -0.0328 | -8.48 | 0.0000 | -0.0299 | 899 |
| rfi | fwd_ret_10d | -0.0277 | -6.47 | 0.0000 | -0.0255 | 894 |
| srd | ret_1d | 0.0212 | 4.98 | 0.0000 | 0.0103 | 903 |
| srd | fwd_ret_1d | 0.0155 | 3.70 | 0.0024 | 0.0142 | 902 |
| srd | fwd_ret_3d | 0.0112 | 2.73 | 0.0317 | 0.0110 | 900 |
| srd | fwd_ret_5d | 0.0067 | 1.52 | 0.4571 | 0.0075 | 898 |
| srd | fwd_ret_10d | 0.0014 | 0.30 | 0.9510 | 0.0034 | 893 |
| fia | ret_1d | 0.0051 | 1.63 | 0.2062 | 0.0036 | 904 |
| fia | fwd_ret_1d | -0.0133 | -4.31 | 0.0003 | -0.0126 | 903 |
| fia | fwd_ret_3d | -0.0129 | -3.68 | 0.0024 | -0.0127 | 901 |
| fia | fwd_ret_5d | -0.0147 | -4.00 | 0.0007 | -0.0145 | 899 |
| fia | fwd_ret_10d | -0.0128 | -3.38 | 0.0064 | -0.0138 | 894 |
| ae | ret_1d | 0.9331 | 674.30 | 0.0000 | 0.9504 | 904 |
| ae | fwd_ret_1d | -0.0200 | -4.37 | 0.0002 | 0.0042 | 903 |
| ae | fwd_ret_3d | -0.0308 | -6.30 | 0.0000 | -0.0050 | 901 |
| ae | fwd_ret_5d | -0.0313 | -5.83 | 0.0000 | -0.0067 | 899 |
| ae | fwd_ret_10d | -0.0236 | -4.16 | 0.0004 | -0.0070 | 894 |
| caf_5d | ret_1d | 0.0322 | 5.74 | 0.0000 | 0.0279 | 759 |
| caf_5d | fwd_ret_1d | 0.0286 | 5.19 | 0.0000 | 0.0227 | 758 |
| caf_5d | fwd_ret_3d | 0.0246 | 3.22 | 0.0093 | 0.0187 | 756 |
| caf_5d | fwd_ret_5d | 0.0263 | 2.87 | 0.0244 | 0.0183 | 754 |
| caf_5d | fwd_ret_10d | 0.0167 | 1.58 | 0.4571 | 0.0128 | 748 |
| ffi_vol | ret_1d | 0.0295 | 8.54 | 0.0000 | 0.0356 | 904 |
| ffi_vol | fwd_ret_1d | 0.0267 | 8.50 | 0.0000 | 0.0290 | 903 |
| ffi_vol | fwd_ret_3d | 0.0274 | 7.65 | 0.0000 | 0.0304 | 901 |
| ffi_vol | fwd_ret_5d | 0.0268 | 7.54 | 0.0000 | 0.0306 | 899 |
| ffi_vol | fwd_ret_10d | 0.0222 | 5.50 | 0.0000 | 0.0239 | 894 |

## 2. Kuintil (target `fwd_ret_5d`, log, winsor 1%): Q1 terendah, Q5 tertinggi

Win rate = proporsi return > 0. 'Q5-Q1' dan 'ex' dari rata-rata harian (t Newey-West lag 5). Ties (banyak ffi=0) memakai rata-rata rank. Biaya 0.40% round trip.

### srd — All

| q | mean | median | win | n |
|---|---|---|---|---|
| 1 | -0.0056% | 0.0000% | 41.3% | 22720 |
| 2 | -0.0229% | 0.0000% | 40.8% | 23122 |
| 3 | 0.0253% | 0.0000% | 41.1% | 23068 |
| 4 | 0.1462% | 0.0000% | 42.2% | 23122 |
| 5 | 0.2733% | 0.0000% | 42.6% | 23434 |

Q5-Q1 harian: 0.2444% (t=3.32); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). Q5 ex-universe: 0.1674% (t=3.81); Q1 ex-universe: -0.0769% (t=-1.56).

### caf_5d — All

| q | mean | median | win | n |
|---|---|---|---|---|
| 1 | -0.2166% | 0.0000% | 40.7% | 16147 |
| 2 | -0.2571% | 0.0000% | 40.8% | 16528 |
| 3 | -0.1557% | 0.0000% | 40.9% | 16509 |
| 4 | 0.0167% | 0.0000% | 41.9% | 16528 |
| 5 | 0.4241% | 0.0000% | 42.9% | 16858 |

Q5-Q1 harian: 0.5157% (t=3.15); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). Q5 ex-universe: 0.3874% (t=3.97); Q1 ex-universe: -0.1283% (t=-1.35).

### srd — Liquid (2 kuintil teratas adv_20 >= Rp 626 jt)

| q | mean | median | win | n |
|---|---|---|---|---|
| 1 | -0.7173% | -0.4640% | 41.2% | 5581 |
| 2 | -0.4201% | 0.0000% | 42.7% | 5669 |
| 3 | -0.2811% | 0.0000% | 42.7% | 5695 |
| 4 | 0.0548% | 0.0000% | 44.0% | 5669 |
| 5 | -0.1628% | 0.0000% | 43.3% | 5807 |

Q5-Q1 harian: 0.5419% (t=3.15); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). Q5 ex-universe: 0.1139% (t=1.08); Q1 ex-universe: -0.4280% (t=-3.25).

### caf_5d — Liquid (2 kuintil teratas adv_20 >= Rp 626 jt)

| q | mean | median | win | n |
|---|---|---|---|---|
| 1 | -1.0274% | -0.5115% | 40.6% | 4070 |
| 2 | -0.8215% | -0.4914% | 41.8% | 4141 |
| 3 | -0.6427% | -0.4320% | 42.3% | 4157 |
| 4 | -0.5894% | -0.3697% | 42.7% | 4141 |
| 5 | 0.0990% | 0.0000% | 43.4% | 4257 |

Q5-Q1 harian: 1.3518% (t=3.80); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). Q5 ex-universe: 0.8124% (t=4.27); Q1 ex-universe: -0.5394% (t=-2.48).

### srd — Illiquid (3 kuintil terbawah adv_20 < Rp 626 jt)

| q | mean | median | win | n |
|---|---|---|---|---|
| 1 | 0.3539% | 0.0000% | 41.8% | 11915 |
| 2 | 0.2121% | 0.0000% | 39.9% | 12231 |
| 3 | 0.2502% | 0.0000% | 41.0% | 12245 |
| 4 | 0.3362% | 0.0000% | 41.5% | 12231 |
| 5 | 0.5039% | 0.0000% | 42.1% | 12564 |

Q5-Q1 harian: 0.1513% (t=1.50); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). Q5 ex-universe: 0.1583% (t=2.70); Q1 ex-universe: 0.0070% (t=0.11).

### caf_5d — Illiquid (3 kuintil terbawah adv_20 < Rp 626 jt)

| q | mean | median | win | n |
|---|---|---|---|---|
| 1 | 0.8009% | -0.2201% | 39.8% | 2428 |
| 2 | 0.6536% | 0.0000% | 40.7% | 2493 |
| 3 | 0.8969% | 0.0000% | 41.6% | 2502 |
| 4 | 1.1649% | 0.0000% | 41.8% | 2493 |
| 5 | 1.8954% | 0.0000% | 44.4% | 2577 |

Q5-Q1 harian: 1.1451% (t=2.35); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). Q5 ex-universe: 0.8331% (t=2.51); Q1 ex-universe: -0.3120% (t=-1.17).

### Ringkas semua fitur (5 hari, long-only, selisih terhadap rata-rata semua saham hari itu, dikurangi biaya)

| segment | feature | Q5-Q1 | t(Q5-Q1) | Q5 ex | Q5 ex - biaya | t(Q5) | Q1 ex | Q1 ex - biaya | t(Q1) |
|---|---|---|---|---|---|---|---|---|---|
| All | ffi | 0.296% | 3.63 | 0.207% | -0.193% | 4.23 | -0.089% | -0.489% | -1.55 |
| All | ifi | 0.503% | 5.87 | 0.475% | 0.075% | 8.77 | -0.028% | -0.428% | -0.47 |
| All | rfi | -0.695% | -7.83 | -0.171% | -0.571% | -2.99 | 0.524% | 0.124% | 9.92 |
| All | srd | 0.244% | 3.32 | 0.167% | -0.233% | 3.81 | -0.077% | -0.477% | -1.56 |
| All | fia | -0.213% | -2.65 | 0.011% | -0.389% | 0.27 | 0.224% | -0.176% | 4.01 |
| All | ae | 0.596% | 4.40 | 0.311% | -0.089% | 3.39 | -0.285% | -0.685% | -3.93 |
| All | caf_5d | 0.516% | 3.15 | 0.387% | -0.013% | 3.97 | -0.128% | -0.528% | -1.35 |
| All | ffi_vol | 0.503% | 6.68 | 0.114% | -0.286% | 1.89 | -0.389% | -0.789% | -5.14 |
| Liquid | ffi | 0.240% | 2.21 | 0.267% | -0.133% | 3.77 | 0.028% | -0.372% | 0.33 |
| Liquid | ifi | 0.472% | 3.87 | 0.325% | -0.075% | 4.34 | -0.146% | -0.546% | -1.88 |
| Liquid | rfi | -0.722% | -5.62 | -0.302% | -0.702% | -3.92 | 0.420% | 0.020% | 5.44 |
| Liquid | srd | 0.542% | 3.15 | 0.114% | -0.286% | 1.08 | -0.428% | -0.828% | -3.25 |
| Liquid | fia | -0.178% | -1.60 | -0.010% | -0.410% | -0.16 | 0.168% | -0.232% | 1.98 |
| Liquid | ae | 0.182% | 1.23 | 0.058% | -0.342% | 0.55 | -0.124% | -0.524% | -1.43 |
| Liquid | caf_5d | 1.352% | 3.80 | 0.812% | 0.412% | 4.27 | -0.539% | -0.939% | -2.48 |
| Liquid | ffi_vol | 0.456% | 4.15 | 0.241% | -0.159% | 3.47 | -0.215% | -0.615% | -2.19 |
| Illiquid | ffi | 0.245% | 2.27 | 0.171% | -0.229% | 2.71 | -0.074% | -0.474% | -1.04 |
| Illiquid | ifi | 0.593% | 5.84 | 0.568% | 0.168% | 9.08 | -0.024% | -0.424% | -0.35 |
| Illiquid | rfi | -0.794% | -7.25 | -0.182% | -0.582% | -2.60 | 0.612% | 0.212% | 9.37 |
| Illiquid | srd | 0.151% | 1.50 | 0.158% | -0.242% | 2.70 | 0.007% | -0.393% | 0.11 |
| Illiquid | fia | -0.243% | -2.43 | 0.027% | -0.373% | 0.47 | 0.270% | -0.130% | 3.92 |
| Illiquid | ae | 0.687% | 4.04 | 0.332% | -0.068% | 3.05 | -0.355% | -0.755% | -3.96 |
| Illiquid | caf_5d | 1.145% | 2.35 | 0.833% | 0.433% | 2.51 | -0.312% | -0.712% | -1.17 |
| Illiquid | ffi_vol | 0.486% | 5.22 | 0.035% | -0.365% | 0.48 | -0.451% | -0.851% | -5.32 |

Catatan: 'ex - biaya' memakai biaya 0,40% sekali per posisi 5 hari; ini hanya batas atas (belum slippage, spread, dan kapasitas).

## 3. Regresi `fwd_ret_5d ~ ffi + rfi + fia + ret_1d + log(adv_20)`

`ifi` dikeluarkan (kolinear sempurna dengan ffi+rfi; koefisien `ifi` = -koefisien `rfi` bila dimasukkan). Utama: Fama-MacBeth (t Newey-West lag 5). Pembanding: pooled dengan efek tetap tanggal, SE cluster per ticker (`fe_*`).

### All  (hari=900, obs=180,889)

| var | coef | t_nw | p | fe_coef | fe_t_cluster |
|---|---|---|---|---|---|
| const | 0.02011 | 2.30 | 0.0214 | – | – |
| ffi | 0.00084 | 0.57 | 0.5704 | -0.00000 | -0.00 |
| rfi | -0.00957 | -8.13 | 0.0000 | -0.01054 | -8.84 |
| fia | -0.00691 | -3.86 | 0.0001 | -0.00660 | -3.82 |
| ret_1d | 0.06748 | 4.32 | 0.0000 | 0.07158 | 5.39 |
| log_adv | -0.00100 | -2.20 | 0.0281 | -0.00154 | -4.56 |

### Liquid (2 kuintil teratas adv_20 >= Rp 626 jt)  (hari=776, obs=71,788)

| var | coef | t_nw | p | fe_coef | fe_t_cluster |
|---|---|---|---|---|---|
| const | -0.02512 | -0.94 | 0.3477 | – | – |
| ffi | 0.00232 | 1.01 | 0.3120 | 0.00158 | 0.67 |
| rfi | -0.00925 | -4.74 | 0.0000 | -0.00916 | -5.08 |
| fia | -0.00548 | -1.90 | 0.0577 | -0.00859 | -3.48 |
| ret_1d | 0.04067 | 1.69 | 0.0904 | 0.04628 | 2.91 |
| log_adv | 0.00114 | 0.88 | 0.3770 | -0.00230 | -2.57 |

### Illiquid (3 kuintil terbawah adv_20 < Rp 626 jt)  (hari=899, obs=109,101)

| var | coef | t_nw | p | fe_coef | fe_t_cluster |
|---|---|---|---|---|---|
| const | 0.00834 | 0.65 | 0.5160 | – | – |
| ffi | -0.00075 | -0.39 | 0.6963 | -0.00070 | -0.32 |
| rfi | -0.01069 | -7.90 | 0.0000 | -0.01126 | -8.17 |
| fia | -0.00692 | -3.35 | 0.0008 | -0.00588 | -2.58 |
| ret_1d | 0.06477 | 3.91 | 0.0001 | 0.07895 | 4.83 |
| log_adv | -0.00035 | -0.51 | 0.6081 | -0.00043 | -0.71 |

## 4. Diagnosis

Aturan (ditetapkan sebelum melihat angka): kontemporer = |t_NW|≥3 pada `ret_1d` dan p_Holm<0,05; prediktif = p_Holm<0,05 pada minimal satu horizon forward. 'Bertahan biaya' = Q5 atau Q1 ex-universe dikurangi 0,40% > 0 dengan |t|≥2.

| segment | feature | IC hari-t | IC t+1/3/5/10 (tanda) | klasifikasi | terbaik setelah biaya |
|---|---|---|---|---|---|
| All | ffi | -0.0285 | ++++ | kontemporer + forward | Q5 -0.193% (t=4.2) ✘ |
| All | ifi | -0.0014 | ++++ | forward saja | Q5 0.075% (t=8.8) ✔ |
| All | rfi | -0.0424 | ---- | kontemporer + forward | Q1 0.124% (t=9.9) ✔ |
| All | srd | 0.0323 | ++++ | kontemporer + forward | Q5 -0.233% (t=3.8) ✘ |
| All | fia | 0.0005 | ---- | forward saja | Q1 -0.176% (t=4.0) ✘ |
| All | ae | 0.9286 | ---- | kontemporer + forward | Q5 -0.089% (t=3.4) ✘ |
| All | caf_5d | 0.0347 | ++++ | kontemporer + forward | Q5 -0.013% (t=4.0) ✘ |
| All | ffi_vol | 0.0747 | ++++ | kontemporer + forward | Q5 -0.286% (t=1.9) ✘ |
| Liquid | ffi | 0.0283 | ++++ | kontemporer saja | Q5 -0.133% (t=3.8) ✘ |
| Liquid | ifi | -0.0014 | ++++ | forward saja | Q5 -0.075% (t=4.3) ✘ |
| Liquid | rfi | -0.0621 | ---- | kontemporer + forward | Q1 0.020% (t=5.4) ✔ |
| Liquid | srd | 0.0532 | ++++ | kontemporer + forward | Q5 -0.286% (t=1.1) ✘ |
| Liquid | fia | -0.0120 | ---- | forward saja | Q1 -0.232% (t=2.0) ✘ |
| Liquid | ae | 0.9154 | ---- | kontemporer + forward | Q5 -0.342% (t=0.5) ✘ |
| Liquid | caf_5d | 0.0409 | ++++ | kontemporer + forward | Q5 0.412% (t=4.3) ✔ |
| Liquid | ffi_vol | 0.1404 | ++++ | kontemporer + forward | Q5 -0.159% (t=3.5) ✘ |
| Illiquid | ffi | -0.0681 | ++++ | kontemporer + forward | Q5 -0.229% (t=2.7) ✘ |
| Illiquid | ifi | 0.0031 | ++++ | forward saja | Q5 0.168% (t=9.1) ✔ |
| Illiquid | rfi | -0.0343 | ---- | kontemporer + forward | Q1 0.212% (t=9.4) ✔ |
| Illiquid | srd | 0.0212 | ++++ | kontemporer + forward | Q5 -0.242% (t=2.7) ✘ |
| Illiquid | fia | 0.0051 | ---- | forward saja | Q1 -0.130% (t=3.9) ✘ |
| Illiquid | ae | 0.9331 | ---- | kontemporer + forward | Q5 -0.068% (t=3.1) ✘ |
| Illiquid | caf_5d | 0.0322 | ++++ | kontemporer + forward | Q5 0.433% (t=2.5) ✔ |
| Illiquid | ffi_vol | 0.0295 | ++++ | kontemporer + forward | Q5 -0.365% (t=0.5) ✘ |


Porsi `fwd_ret_5d` tepat 0 (harga tidak berubah 5 hari): 10.5% di semua sampel, 11.4% di segmen Illiquid. Median kuintil 0% karena itu. Hasil sangat dipengaruhi saham yang jarang bergerak; biaya 0,40% terlalu rendah untuk saham dengan spread lebar.

Peringatan interpretasi: (1) `ret_1d` kontemporer pada saham tidak likuid dipengaruhi bid-ask bounce dan tick size; (2) arah sebab-akibat tidak teridentifikasi: retail yang mengejar harga naik juga menghasilkan `rfi` positif hari itu; (3) `ifi` dan `ffi` memuat salah klasifikasi daftar broker statis; (4) 40+ uji dalam satu keluarga: hanya angka dengan p_Holm yang boleh dibaca sebagai bukti; (5) seluruh data in-sample; belum ada uji ke depan; (6) IC `ae` terhadap `ret_1d` bersifat mekanis (ae = ret_1d / pembagi positif), abaikan; (7) cakupan broker ~22% dan condong ke saham kecil.
