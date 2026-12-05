# Pra-registrasi (DRAF): apakah tekanan beli di menit-menit terakhir sesi memberi keunggulan bila dibeli di harga penutupan hari itu?

Tanggal draf: 21 Nov 2026. Status: **DRAF, belum beku. Not tested.** Tidak boleh dibekukan selama mode observasi
(`OBSERVATION-CHECKLIST.md` §1): paling cepat sesudah evaluasi forward pertama (paling awal 15 Feb 2027). Tidak ada kode engine, ruleset, atau
`outcomes2.py` yang diubah untuk draf ini; uji ini kelak berjalan sebagai modul riset terpisah di atas tabel yang sudah tersimpan.

## Latar
- Semua tag EOD menilai entri di **VWAP sesi t+1** (`outcomes2.py`). Riset in-sample 21 Nov 2026 menunjukkan keunggulan yang ada
  (±0,3-0,5% per 5 sesi relatif terhadap saham sebaya) habis oleh biaya (±1,1-1,3% per transaksi di saham likuid), dan sebagian
  keunggulan sebuah sinyal bisa sudah terbayar oleh gap pembukaan t+1 sebelum entri.
- Pertanyaan draf ini: bila tanda tekanan beli bisa dibaca **sebelum pre-closing hari t** dari data per menit, apakah membeli di
  **harga penutupan t** (lelang pre-closing) memberi return yang lebih baik daripada saham sebaya, sesudah biaya?

## Data dan batasnya (dicek 21 Nov 2026, hitungan saja, tanpa return)
- `trade_flow_1m` (perekam running trade, `vg.tradeflow`): ada sejak **2026-11-06**, 11 sesi, rata-rata ±860 saham per sesi. Kolom per
  (sesi, saham, menit): `n_buy`, `n_sell`, `buy_lot`, `sell_lot`, `buy_val`, `sell_val` (sisi = agresor: HAKA/HAKI), `max_val` (transaksi
  tunggal terbesar), `px_open/high/low/close`. `minute` = menit sejak 00:00 waktu bursa: 538 = 08:58, 949 = 15:49, **950-959 hampir kosong**
  (lelang pre-closing), 960 = pencocokan penutupan 16:00, 961+ = post-trading.
- `done_by_price` (done details HAKA/HAKI per harga): hanya watchlist, ±5 saham per sesi. **Tidak cukup** untuk uji lintas saham; tidak dipakai
  di hipotesis primer.
- `trade_lots_daily`: sejak 2026-11-09, ±755 saham per sesi.
- **Seluruh data intraday ada di periode forward** (sejak 6 Nov). Tidak ada in-sample: uji ini murni prospektif. Aturan dibekukan sebelum
  satu return pun dihitung, dan sesi yang direkam sebelum pembekuan hanya boleh dipakai bila pembekuan terjadi sebelum return mereka dilihat.
- Celah perekaman (putus koneksi, `run_log` phase `trade_record` bukan ok, cakupan menit < 90% dari menit perdagangan sesi) = saham-hari itu
  dikeluarkan dan dihitung di laporan.

## Definisi (usulan, ditetapkan saat pembekuan)
- **Jendela baca**: menit 920-949 (15:20-15:49). Hanya data yang tersedia sebelum lelang pre-closing; tidak ada yang dari menit ≥ 950.
- **Fitur** per saham-hari (jendela baca), semuanya dari `trade_flow_1m`:
  - `AGR` = `buy_val / (buy_val + sell_val)` (porsi nilai yang agresor-nya pembeli, HAKA);
  - `BLK` = porsi nilai jendela dari menit yang `max_val` ≥ Rp500 juta (proksi transaksi blok di pasar reguler);
  - `PRS` = `AGR` jendela dikurangi `AGR` sesi sampai menit 919 (tekanan yang MENINGKAT menjelang penutupan).
- **Lengan primer**: saham likuid (rata-rata nilai 20 sesi sebelumnya ≥ `research.LIQUID_VALUE_IDR`, Rp5 M) dengan `PRS` di kuintil
  teratas hari itu DAN `AGR` ≥ 0,60, dibandingkan dengan saham likuid lain di sel ukuran x likuiditas yang sama (pembanding leave-out
  `research.py`).
- **Entri**: harga penutupan resmi hari t (`price_bars.close`, hasil lelang pre-closing). Saham-hari yang terkunci ARA di penutupan
  dikeluarkan (`outcomes2.LOCK_UP`), seperti aturan entri v2.
- **Horizon**: 1 dan 5 sesi (keluar di penutupan t+1 / t+5), disesuaikan harga acuan IDX dan dividen seperti `outcomes2.py`.
- **Biaya per transaksi**: `research.round_trip_cost` (komisi `research.FEE` 0,4% + satu tick + dampak akar-kuadrat `research.KAPPA`),
  dengan ukuran order `min(Rp100 juta, 1% dari nilai jendela 15:20-15:49)`: membeli lebih dari porsi kecil volume lelang penutupan tidak realistis.
  Dilaporkan juga dengan dampak dua kali lipat (lelang penutupan punya kedalaman yang terbatas).

## Hipotesis primer (satu per horizon, koreksi Holm)
**H-PRS(H)**: rata-rata return bersih (setelah biaya) lengan primer dikurangi pembandingnya > 0, sesudah kontrol sektor + momentum 5 hari +
kekuatan relatif 20 hari (`research.py`).
- Statistik: block bootstrap per hari (blok = `research.block_for(H)`), galat terklaster saham x waktu, `research.HURDLE_NET` 0,5% untuk klaim
  "membayar biaya".
- **Syarat sebelum uji dijalankan**: blok efektif ≥ `research.MIN_EFF_BLOCKS` (30) pada lengan primer, yaitu ≥ 150 sesi bersinyal untuk H = 1
  dan H = 5 (blok 5 sesi). Dengan perekaman sejak 6 Nov 2026, itu paling cepat sekitar **Juli 2027**. Sebelum itu tidak ada angka yang
  dihitung atau ditampilkan, termasuk "sekadar intip".

## Risiko yang diketahui
- **Perekam bukan data resmi**: urutan kedatangan ≠ urutan bursa sesudah reconnect (`vg.tradeflow`); sisi agresor dari feed. Bandingkan dulu
  dengan done details pada saham watchlist (`vg compare-flow`) sebelum pembekuan; selisih besar = fitur `AGR` tidak dipakai.
- **Lelang penutupan bisa dimanipulasi** dan harganya bisa meloncat dari harga menit 949: uji sensitivitas dengan entri di VWAP menit 940-949.
- **Uji ganda**: tiga fitur, dua horizon. Hanya `PRS` + `AGR` yang primer; `BLK` sekunder dan dilaporkan sebagai eksplorasi.
- **Kapasitas**: ukuran order dibatasi 1% nilai jendela; untuk saham kecil itu bisa jauh di bawah Rp100 juta, sehingga hasil tidak berlaku untuk
  ukuran lebih besar.
