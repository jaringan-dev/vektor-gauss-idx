# CHECKPOINT — catatan harian (terbaru di atas)

Dibaca PERTAMA kali setiap sesi baru dibuka. Tujuannya: kalau sesi tertutup / kehabisan limit, kita tahu persis harus mulai dari mana.
Clone yang hidup = **WSL `/home/vg/vektor-gauss`** (bukan clone Windows). Buka: `wsl -d Ubuntu-24.04` → `cd /home/vg/vektor-gauss` → `claude`.
**AUDIT INDEPENDEN SELESAI (Fase 0–12, 11–12 Nov 2026, commit `e70a0ab`). BACA DULU: `/home/vg/vg-audit/research/NEXT_STEPS.md` (yang belum selesai + keputusan D20–D24 menunggu user); status lengkap di `RESEARCH_LEDGER.md` (folder di LUAR repo; baris ini sengaja tidak di-commit). Perubahan audit pada sistem: `.env` `VG_DIGEST_TRADE_CALLS=false` dan 3 rilis backup lama GitHub dihapus (perintah user).**


## 2026-11-20 (Jumat)

### 🔒 PEMBEKUAN: uji "jumlah pemegang saham" (HOLD-DOWN-FLAT), 20 Nov 2026
Aturan di bawah dipindahkan dari `PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md` (draf 18 Nov, commit `ee4be3a`) dan **beku sejak commit yang memuat bagian ini**
(cari: `git log -S PREREGISTRATION_FROZEN -- src/vg/holders_research.py`). Kode: `src/vg/holders_research.py` (`PREREGISTRATION_FROZEN`, `IN_SAMPLE_UNTIL`,
`FORWARD_SINCE`, `MIN_BLOCKS_H20`). Perubahan apa pun sesudah ini = uji BARU, dilaporkan terpisah dengan alasannya. **Belum ada return yang dibuka**;
`holders_research.run` belum pernah dijalankan.

**Keputusan pemilik (18 dan 20 Nov 2026), bagian dari aturan beku:**
- D1 (b): horizon 5 dan 20 sesi, 6 pengujian bersama. Ambang lulus `q_net < 0,05` per run (BH per run horizon; 0,10 dibagi 2 horizon), disetujui pemilik 20 Nov 2026.
- D2: "datar" = kuintil 2-4 dari return 20 sesi. D3: buang `|chg| >= 50%` dari semua kelompok, jumlahnya dilaporkan.
- **Horizon 20, syarat data (20 Nov 2026):** lulus hanya bila tag punya **>= 25 blok 20 sesi yang berisi sinyal** (`research.signal_blocks`: blok kalender
  20 sesi berurutan yang memuat paling sedikit satu hari bersinyal, pada skop `liquid`). Kurang dari 25 = **"data kurang"**, bukan lulus dan bukan gagal.
  Alasan: `MIN_DAYS` 150 hari hanya sekitar 7,5 blok 20 sesi, dan LBRE terbit di 10-20 sesi per bulan; 30 blok terlalu mepet karena 3-4 bulan awal
  hilang untuk pemanasan (100 laporan dalam 90 hari). Horizon 5 memakai ambang `research.py` apa adanya.
- **Rentang data:** in-sample = semua laporan tersimpan dengan hari bendera **<= 2026-11-20** (tanggal pembekuan; `IN_SAMPLE_UNTIL`). Forward-test (bagian 7)
  = hari bendera **>= 2026-11-23** (sesi pertama sesudah pembekuan; `FORWARD_SINCE`), hanya dipakai bila in-sample lulus.
- **Syarat menjalankan:** `vg research-holders` (pengukuran) baru boleh dijalankan setelah backfill LBRE selesai (atau bulan yang gagal dicatat dengan alasannya)
  dan `vg research-holders --coverage` (tanpa return) sudah dilaporkan. Kode menolak tanpa `--backfill-complete`. Status 20 Nov 00:10: 16 dari 41 bulan
  (Agu 2025 - Nov 2026), loop `lbre-daily.sh` di VPS tiap 00:05.

#### 1. Data dan syarat masuk
- Sumber: `free_float_monthly` (`holders`, `holders_prev`, `holders_basis`), dari LBRE emiten di IDX. Sinyal memakai **perubahan dalam satu laporan**:
  `chg = holders / holders_prev - 1`. Level tidak pernah dibandingkan lintas laporan atau lintas `holders_basis` (templat berganti antara Jan dan Jun 2026).
- Rentang: laporan Agu 2023 (diumumkan Sep 2023) sampai laporan terakhir yang masih punya return 5 hari penuh. Backfill hanya MENGUMPULKAN data; tidak ada
  kueri return per sinyal dijalankan sebelum pembekuan.
- Satu baris per (saham, laporan). Versi yang dipakai = versi yang tersimpan dengan `announced_at`-nya (bukan angka koreksi sebelum dipublikasikan).
- Dibuang dari SEMUA kelompok (jumlahnya dilaporkan, bukan disembunyikan): `holders` atau `holders_prev` kosong atau 0; `|chg| >= 50%` (dugaan aksi
  korporasi, penggabungan data, atau perubahan definisi; contoh yang terlihat 18 Nov: ZATA 10.070 -> 23.304). Ambang 50% ditetapkan SEKARANG, sebelum data dibuka.
  Sensitivitas 25% dan 100% hanya diagnostik, bukan kriteria lulus.
- Cakupan utama (scope) = `liquid` (nilai transaksi >= Rp5 M/hari, sama dengan uji broker). Semua saham = diagnostik.

#### 2. Waktu sinyal (tanpa melihat ke depan)
- Tanggal bendera `t` = sesi bursa pertama pada atau sesudah tanggal `announced_at`. Entry = VWAP sesi `t+1` (outcome v2, seperti semua uji lain). Informasi
  sudah publik sebelum entry.
- Satu bendera per laporan, bukan "setiap hari selama aturan berlaku" (lain dengan RF-SELL/RF-BUY): sinyalnya bulanan.

#### 3. Sinyal (tanpa ambang yang di-tune; kuintil seperti uji BPI)
**Koreksi 18 Nov 2026 (sebelum pembekuan; kesalahan draf pertama):** draf pertama meranking `chg` terhadap semua laporan di bulan yang sama. Itu memakai laporan
yang BELUM terbit saat laporan awal keluar (look-ahead). Aturan yang benar: batas **persentil ke-20 dan ke-80 dari `chg`** dihitung dari laporan emiten likuid
(nilai transaksi >= Rp5 M pada hari bendera mereka) dengan `holders_basis` yang sama yang **sudah diumumkan SEBELUM hari bendera**, dalam **90 hari kalender** terakhir,
minimal **100 laporan** (kurang dari itu: tidak ada bendera hari itu, jadi bulan-bulan paling awal tanpa sinyal). `HOLD-DOWN` = `chg` <= persentil ke-20,
`HOLD-UP` = `chg` >= persentil ke-80. Batas dihitung dari saham likuid dan dipakai untuk semua saham (scope "semua saham" memakai aturan yang sama).
Perubahan harga = return 20 sesi (`price_bars_adj.close_adj`, disesuaikan split/bonus) dari penutupan sesi `t-21` ke `t-1`; "datar" = di atas persentil ke-20
dan sampai persentil ke-80 dari perubahan harga saham likuid pada hari `t` (kuintil 2-4). Diimplementasikan di `src/vg/holders_research.py` (tanpa `ntile` lintas bulan).

| Tag | Aturan | Peran |
|---|---|---|
| `HOLD-DOWN-FLAT` | `chg` kuintil TERBAWAH (pemegang turun paling banyak) DAN perubahan harga di kuintil 2-4 ("datar" = bukan ekstrem) | **hipotesis utama** |
| `HOLD-DOWN` | `chg` kuintil terbawah, harga apa pun | pembanding: apakah "datar" menambah sesuatu |
| `HOLD-UP` | `chg` kuintil TERATAS | cermin; harus lebih buruk kalau ceritanya benar |

3 tag x 2 horizon (5 dan 20 hari) = 6 pengujian. BH q dihitung per run horizon (3 tag), jadi kelulusan memakai `q_net < 0,05` (= 0,10 / 2 horizon, pembagian Bonferroni antar-horizon), bukan 0,10.

#### 4. Pengukuran
`research.py` apa adanya, lewat modul baru `holders_research.py` yang bentuknya sama dengan `retail_research.py` (SQL sinyal + `SOURCE`, hanya baca tabel
tersimpan, nol panggilan feed): entry VWAP t+1, benchmark size x likuiditas (leave-out), kontrol sektor + momentum, winsorisasi, biaya K13 (Rp100 jt per order),
block bootstrap 2000x, cluster dua arah (saham x blok hari), fold setengah tahun, regime, BH q.
Dua run: `horizon=5` (blok 5 hari, embargo fold 10) dan `horizon=20` (kolom `ret2_daily.r20`, blok 20 hari, embargo fold 20; benchmark pasar = rata-rata `r20` semua saham hari itu). Entry tetap VWAP t+1, biaya satu kali round-trip untuk kedua horizon. `HURDLE_NET` 0,5% per transaksi dan ambang `MIN_N`/`MIN_DAYS` (100 sinyal, 150 hari bersinyal) tidak diubah untuk horizon 20; **di atasnya** horizon 20 butuh >= 25 blok 20 sesi bersinyal (keputusan pemilik 20 Nov, di atas).

#### 5. Kriteria lulus (sama dengan uji broker)
Pada scope `liquid`, tag lulus bila `research.strength()` melaporkannya: interval bawah edge neto biaya > 0 DAN q_net < 0,05 (dua horizon) DAN >= 70% fold
setengah tahun positif, `n >= 100` dan >= 150 hari bersinyal (`MIN_DAYS`), serta bertahan di kontrol sektor + momentum dan cluster dua arah.
Dua kalimat vonis tetap dipisah: **ada sinyal sebelum biaya?** dan **membayar setelah biaya?** (`research.layers`).

#### 6. Keputusan sesudah hasil (ditetapkan sekarang)
- Lulus penuh -> kandidat; bekukan, mulai forward-test (bagian 7), halaman saham boleh menyebut "diuji" dengan angkanya.
- Ada sinyal sebelum biaya tapi tidak membayar -> tampil sebagai data deskriptif dengan label hasil uji; tidak ada klaim.
- Selain itu -> jumlah pemegang tetap deskriptif, label "diuji, tidak ada bukti". Tidak ada saran beli/jual/hindari di kasus mana pun (`narrative.FORBIDDEN`).
- Sampai ada hasil, label di web tetap **Not tested**.

#### 7. Forward-test
`FORWARD_SINCE` = bulan pertama setelah commit pembekuan (laporan yang diumumkan sesudahnya). Bukan `VG_FORWARD_SINCE` (4 Sep): aturan ini ditulis dengan data
2023-2026 di depan mata, jadi periode itu in-sample. Ringkasan mingguan seperti `research-retail` hanya bila lulus.

#### 8. Diagnostik (BUKAN kriteria lulus; dilaporkan apa adanya)
- Komposisi kuintil terbawah: apakah memilih saham kecil, sepi, atau sektor tertentu.
- Sebaran `chg` per `holders_basis` dan per bulan; berapa saham yang dibuang filter 50%.
- Hanya data sebelum pergantian templat; hanya `jumlah_pemegang_saham`; hanya `pemilik_sid` (kekuatan hasil tidak boleh bergantung pada satu basis).
- Korelasi peringkat bulanan `chg` terhadap return maju (versi kontinu), dengan bootstrap per bulan.
- Konsistensi data: `holders` laporan bulan M vs `holders_prev` laporan M+1 (selisih = data diperbarui/koreksi).
- Daya uji: dengan hanya ~37 potongan lintas-saham bulanan, efek kecil bisa tidak terdeteksi. "Tidak terbukti" BUKAN "terbukti tidak ada".

#### 9. Aturan proses
- Tidak ada kueri return per kelompok sinyal sebelum commit pembekuan. Menjalankan `holders_research.py` sebelum itu dihitung sebagai membuka data.
- Perbaikan bug parser sebelum pembekuan boleh, dicatat di sini dengan tanggal; sesudahnya tidak.
- Jumlah saham, laporan, dan baris dibuang dilaporkan sebelum return dibuka (cek cakupan, bukan hasil).

- [ ] Backfill LBRE selesai (41 bulan, atau bulan gagal dicatat) *(Otomatis; Claude memantau)*
- [ ] `vg research-holders --coverage` dilaporkan (tanpa return) *(Claude)*
- [ ] Pengukuran `vg research-holders --backfill-complete --save`, hasil apa adanya di `ANALISIS-PEMEGANG-SAHAM.md` *(Claude, dengan izin pemilik)*

---

### 🔎 AUDIT RUMUS BACKTEST (baca-saja, tanpa ubah kode) — 14 Nov 2026
Hitung ulang independen dari harga mentah (salinan baca-saja produksi; skrip di scratchpad sesi, bukan di repo). Tidak ada perubahan kode/aturan sinyal (uji forward beku sejak 9 Nov tetap utuh).
1. **Implementasi BENAR.** Return per-sinyal (entry VWAP t+1, exit close t+H, penyesuaian reset harga IDX + dividen) dan benchmark `market_breadth2` cocok dengan produksi sampai ~1e-15, jumlah episode identik; gross `KSEI-RITEL-EXIT` H10 +0,209% (n=1305) dan `BANDAR-CANDIDATE` H5 +0,091% / H10 +0,039% (n=4497) terbukti.
2. **MASALAH METODE: pembanding skop likuid terlalu keras.** `edge_inference` mengurangi rata-rata SEMUA saham (tak dipotong) dari return sinyal likuid; 10 hari: rata-rata semua saham +0,795% vs saham likuid saja +0,011% (ekor saham kecil menaikkan rata-rata). Dengan pembanding likuid (bootstrap resmi `research.interval`, 2000 ulangan, blok 5 dan 10 hari, BH atas 156 uji, 2 pola dihitung ulang, 154 lain tetap dari snapshot): `BANDAR-CANDIDATE` gross H1 +0,27% / H3 +0,35% / H5 +0,61% / H10 +0,91% (CI H10 +0,49..+1,35), p=0,0005 (batas bawah 2000 ulangan), **q=0,014 di semua horizon** (lolos q<0,10; blok 10 hari tak mengubah). `KSEI-RITEL-EXIT` hanya H10 +0,65% dan q 0,53-1,0 (tidak lolos). Vonis resmi "No evidence" untuk BANDAR-CANDIDATE karena itu menyesatkan; kode `edge_inference.py` BELUM diubah (keputusan user; menyentuh definisi pembanding, jangan di tengah uji forward). Caveat: in-sample; 154 uji lain belum dihitung ulang (q BANDAR kemungkinan makin kecil, bukan makin besar); keunggulan H1 +0,27% besar dan penjelasan mekanis (VWAP ke close) belum disingkirkan; ukuran keluarga snapshot = 156 (112 punya vonis + 44 data kurang).
3. **Model biaya ~1,38% WAJAR, bukan penyebab "rugi".** Rincian BANDAR-CANDIDATE (hitung ulang 1,28%, resmi 1,38% beda ATR): fee 0,40% + spread 1 tick 0,55% + impact 0,34%. Biaya sangat beda per kelas: harga <Rp200 1,9%, >=Rp2000 0,9%; nilai Rp5-20 M 1,6%, >Rp100 M 0,85%. Keunggulan kotor justru menyusut di saham biaya rendah (H10: harga>=2000 gross +0,66% vs biaya 0,89%; nilai>=Rp100 M gross +0,14% vs 0,85%), jadi tidak ada kelompok yang bersih positif. H10 semua saham: net -0,34% (resmi -0,47%), t=-1,66 (belum beda dari nol); H1/H5 jelas negatif. Tanpa impact pun H10 net ~0 (fee+spread ~0,95% ~ gross 0,95%). Tak terverifikasi: tarif broker nyata (fee 0,4% = asumsi retail), ukuran order Rp100 jt dan kappa 0,5 (asumsi; impact cuma 0,34% dari total), likuiditas hari keluar tidak dihitung.
4. **Audit stop & target (`risk_eval.py`, halaman `/risk-test`), 14 Nov ±07:00, baca-saja.** Snapshot produksi `risk_eval_v1` memakai `--entry close` (penutupan hari sinyal, tidak bisa dibeli) dan `--cost flat` (1,7%). Dijalankan ulang di VPS TANPA `--save` (nice, snapshot tidak berubah): `vg risk-eval --entry vwap --cost model --scope liquid --reps 1000 --no-grid` (skop `all` dihentikan; proses sudah mati, file keluaran dihapus). (a) Pembanding halaman ini = rata-rata trade saham SKOP YANG SAMA di bawah aturan yang sama, jadi skop likuid sudah dibanding saham likuid (label teks "ALL STOCKS ... not size/liquidity matched" menyesatkan, hitungannya benar). Karena itu halaman ini TIDAK punya masalah pembanding `edge_inference`: BANDAR-CANDIDATE excess sebelum biaya +0,52..0,75% (entry close) dan +0,70..0,96% (entry vwap), q 0,008-0,011, interval di atas nol; MARKUP, TIKET-BESAR-AKUM, FOREIGN-INST, BROKER-DOMISILI-KONFIRM juga; KSEI-RITEL-EXIT dan TIKET-KECIL-MARKUP tidak. (b) Entry close TIDAK menggelembungkan: entry vwap memberi excess lebih besar. (c) Biaya flat 1,7% terlalu berat vs model (~1,3%): BANDAR-CANDIDATE net hold -1,14% (flat) vs -0,51% (model, CI -1,16..+0,09) dan 3R -0,46% (CI -0,97..+0,05): belum beda dari nol, tetap tidak untung. (d) Stop/target tidak menambah: hold -0,51% vs 3R -0,46%; di 3R hanya 5% kena target, 31% stop, 64% waktu; keunggulan = pilihan saham, bukan aturan keluar. Caveat: in-sample; vwap tidak memodelkan gerak setelah isi di hari entry; q 0,008 = lantai 1000 ulangan. Usulan (BELUM dikerjakan, menunggu user): default `--cost model --entry vwap` di `scripts/eod.sh`. 
5. **Audit Track Record (`web/edge.py`, `edge_portfolio.py`), 14 Nov ±08:00, baca-saja.** (a) Statistik mentah (n, win, mean, median, p5, worst, avg win/loss, payoff, pf; semua sinyal dan episode; 4 horizon) dihitung ulang dari harga mentah untuk BANDAR-CANDIDATE dan KSEI-RITEL-EXIT: n identik dengan produksi (10.173/7.040 dan 193.735/4.637), selisih nilai <= 4e-16 (satu pf KSEI H10 2e-5 = urutan penjumlahan). (b) Definisi episode sama dengan `edge_inference`. (c) Mesin portofolio benar: kurva pasar saya 1,901/2,098 vs produksi 1,905/2,100 (H5/H10); kurva strategi saya sedikit di atas produksi hanya karena biaya hitungan ATR sendiri. (d) MASALAH: kurva "pasar" portofolio = rata-rata SEMUA saham (`ret2_hH_all`, tanpa biaya) untuk pola skop likuid yang sudah dipotong biaya: BANDAR-CANDIDATE H10 pasar semua saham 2,10 vs pasar likuid 0,93 vs strategi bersih 0,63-0,68 vs strategi tanpa biaya 2,13. Halaman membuat strategi tampak jauh di bawah pasar; terhadap pasar likuid yang sebanding strategi menang sebelum biaya dan kalah setelah biaya. (e) Sinyal berulang: tabel "semua sinyal" 1,4x episode (BANDAR) dan 41,8x (KSEI-RITEL-EXIT), jadi n bukan sampel independen (halaman menampilkan "dup"). Mean mentah BANDAR H10 +1,0% sebagian besar drift pasar (semua saham +0,8%), win 49,8%, median 0%. (f) Uji forward: 12.272 sinyal sejak 9 Nov tertangkap tepat waktu (`captured_at`), 0 hasil karena `outcomes2.backfill` baru mengisi setelah sesi t+10 ada (`outcomes2.py` baris 125), bahkan untuk H1; hasil pertama ±23 Nov. Itu desain, bukan bug. Tidak ada perubahan kode.
6. **Verifikasi review eksternal + usulan perbaikan, 14 Nov.** (a) Review eksternal (butir 1-6) diperiksa per klaim terhadap kode dan data; klaim 3 dan 6 keliru dan sudah dikoreksi di balasan; sisanya sesuai temuan butir 1-5. (b) Usulan diff butir 1 (pembanding likuid di `edge_inference`), 4 (catatan: hasil forward beku baru ada setelah t+10, pertama ±23 Nov, evaluasi ≥ ±Feb 2027) dan 5 (tabel digest mingguan diberi label BRUTO/sebelum biaya) ada di branch `proposal/liquid-benchmark`, commit `8a1241f`, SUDAH di-push, BELUM merge ke `main`, BELUM deploy. Sidik jari aturan, `engine/`, `ruleset.py`, `FORWARD-REGISTER.md` tidak disentuh. 66 tes lulus (+2 tes baru). (c) Uji baca-saja di VPS (`edge_inference.run(reps=1000)`, tanpa simpan): skop `all` identik dengan snapshot (selisih 0,0); skop likuid vonis berubah dari 112 "No evidence" menjadi 62 "No evidence" + 44 "Real before costs, not after" + 6 "Looks good alone"; 0 "Survives costs". BANDAR-CANDIDATE gross H1/3/5/10 +0,273/+0,346/+0,606/+0,908% (q 0,005), net -1,112/-1,039/-0,779/-0,477%; KSEI-RITEL-EXIT H10 +0,654% q 0,079. Pasar likuid portofolio BANDAR H10 berakhir 0,934 vs strategi 0,628. Caveat: 44 uji "Real before costs" banyak gross kecil (+0,05..+0,3%); pembanding likuid tidak disesuaikan ukuran. Jika di-deploy, vonis halaman Track Record skop likuid berubah setelah EOD berikutnya; deploy sesudah EOD Sab 14 Nov 19:15 dan hanya dengan izin user. Alternatif: snapshot terpisah (belum dikerjakan).
**Audit rumus SELESAI:** implementasi benar di semua halaman; satu masalah metode berulang = pembanding "pasar" semua saham untuk pola likuid (`edge_inference` dan portofolio; `/risk-test` sudah benar).
**Kesimpulan:** BANDAR-CANDIDATE kemungkinan keunggulan kotor nyata (in-sample) tetapi TIDAK untung setelah biaya wajar. Audit `web/edge.py` selesai (butir 5). Keputusan terbuka: pembanding likuid di `edge_inference.py`; `VG_DEEP_BUDGET_WEEKEND` (cek EOD Sab 14 Nov 19:15). Bukan saran investasi.


### ✅ CEK EOD JUM 13 NOV + PERBAIKAN LABEL "QUALITY GATE BLOCKED" — di-deploy ke Helipod 14 Nov 00:55 (`2443b3f`; cadangan `~/vg-src-before-sourceblocked`) — 14 Nov ±01:00
- EOD Jum 13 Nov SUKSES: 19:15:01 -> 19:44:03 (±29 mnt), tanpa FAILED/Traceback; harga 945, broker 340/340 + "Cek broker: lolos", order-flow 5/5, gerbang kualitas "lolos, tanpa temuan"; `edge_inference_v1.computed_at` 19:44:02 (baris "-- edge inference snapshot" tanpa FAILED), `status_last_v1` 19:41:39; digest Telegram 2 pesan; 0 OOM, RAM tersedia 2.317 MB, disk `/` 61% (23 GB bebas), `healthz` 200 di :8787 (BUKAN :8000). `run_log` 13 Nov: 386 ok, 4 no_data, 1 partial (`collect_free_float` 44 tersimpan, 1 galat parse), 1 blocked (`collect_hsc` HTTP 403). `eod.log` ada di `/home/ubuntu/eod.log` (bukan `~/vektor-gauss/`).
- BUG DITEMUKAN + DIPERBAIKI: digest 13 Nov 🔴 "Quality gate blocked the compute step 1x" padahal gerbang lolos. Penyebab: `status._run_log_facts` menghitung SEMUA baris `run_log` berstatus `blocked` (termasuk `collect_hsc` 403) sebagai gerbang. Kini hanya phase `quality_gate` -> `blocked_24h` (BAD); phase lain -> `source_blocked_24h` -> peringatan kuning "Source blocked (collect_hsc x1); the quality gate is not involved". 2 tes baru di `tests/test_status.py` (23 lulus; 6 tes `test_web_watchlist.py` gagal SEBELUM dan sesudah perubahan = tak terkait). Terukur di produksi: `blocked_24h`=0, `source_blocked_24h`={collect_hsc:1}. `vg-web` restart, healthz 200, 0 galat. Rollback: salin balik dua file dari cadangan + `git reset --hard 6680db4` + `sudo systemctl restart vg-web`. CEK: digest EOD Sab 14 Nov 19:15 (bila HSC masih 403 harus kuning, bukan merah).
- K7: rentang utama SELESAI (805/805 hari, 13 Nov 00:33, `rc=0`; run 14 Nov 00:11 = 0 panggilan). Fase illiquid (`broker-illiquid --budget 40500`) run 14 Nov SELESAI 01:19:34 (`rc=0`, `run_log` ok): 40.333 panggilan, 173 hari tersimpan, berhenti karena budget; sisa ±115.675 panggilan (turun dari ±155.774; ±3 malam lagi, estimasi kasar dari laju). 0 OOM, RAM tersedia 2.409 MB, disk `/` 61% (23 GB bebas). Digest 01:19 menampilkan 2 peringatan: "Source blocked (collect_hsc x1)" (label baru bekerja di produksi) dan ⚠ "Feed quota: only 682 calls left today of 41,000 - the next collection may be cut short" (backfill illiquid menghabiskan hampir seluruh kuota harian arjum). CEK: EOD Sab 14 Nov 19:15 tidak terpotong kuota; bila terpotong, kecilkan budget backfill illiquid atau jadwalkan agar kuota pulih sebelum EOD. Kuota arjum pasca ±6 Des belum dicek ulang (butir 14 AGENDA-VPS: putuskan <= 1 Des). CAKUPAN ILLIQUID (dihitung 14 Nov ±02:50, baca-saja): 294.109 dari 409.784 stock-day > Rp0,1 M (2 Jan 2023..2 Jun 2026) punya data broker = 71,8%; ±115.675 belum (= sisa `--plan`, 663 dari 805 hari bolong; ±175 panggilan/hari bolong). HARI PENUH (100%) hanya 21 Okt 2025 -> 2 Jun 2026 (142 hari; batas bersih, tak ada bolong di dalamnya). Sebelum itu tak ada hari penuh: Okt 2025 81%, Sep 2025 68%, Jan-Agu 2025 57-62%, Jul-Des 2024 60-63%, 2023..Jun 2024 61-68% (dugaan: itu saham liquid-pada-hari-itu dari K7 utama; ekor illiquid belum diambil, belum diverifikasi per ticker). AKIBAT: backtest yang butuh broker untuk SEMUA saham > Rp0,1 M baru valid pada 21 Okt 2025..2 Jun 2026; di luar itu hasil bisa condong ke saham liquid. Perkiraan selesai ±malam 17->18 Nov 00:10 (budget Min 40.500, Sen/Sel 37.500; estimasi kasar). Catatan: `broker_flows` (lama) dan `broker_flows_full` (all_data) dihitung sama sebagai 'ada'; cakupan setelah 2 Jun 2026 (EOD harian ±340 saham) belum diperiksa. TERBUKA: budget akhir pekan 40.500 menyisakan ±500 panggilan/hari padahal EOD jalan tiap hari (komentar `deep_backfill.sh` keliru bahwa akhir pekan tak ada EOD; pemakaian kuota EOD akhir pekan belum diukur); usul: `VG_DEEP_BUDGET_WEEKEND=37500` di `.env` VPS, menunggu keputusan user / hasil EOD Sab 14 Nov 19:15.
- BACKTEST SAHAM LIKUID (snapshot produksi `edge_inference_v1`, 13 Nov 19:44; in-sample, jendela sinyal 2020-01-02..2026-10-30, likuid = nilai transaksi >= Rp5 M/hari, biaya model fee 0,4% + tick + impact): 156 tes pola x horizon -> 112 "No evidence of an edge", 44 "Too little data", **0 lolos setelah biaya**. Dari 112 tes berdata cukup: gross>0 hanya 5, net>0 = 0, q net <= 0,1 = 0; gross terbaik ±+0,2% (`KSEI-RITEL-EXIT` H10 +0,21%, net -1,35%, biaya 1,56%) vs biaya ±1,4-1,6%. Semua saham: 0/120 lolos; `BROKER-ASING-DIST` H5/H10 gross +1,80%/+2,31% (q 0,06/0,08, n=507) tapi net -4,34%/-3,83% (biaya ±6,1%). Angka sedikit beda dari catatan 12 Nov (likuid 120 tanpa bukti/36 data kurang -> kini 112/44; dugaan: lantai n efektif 13 Nov, belum diverifikasi). Hasil likuid TIDAK bergantung pada backfill illiquid (saham likuid sudah 100% di K7 utama). Uji forward beku sejak 9 Nov baru bisa dinilai paling cepat ±Feb 2027; ini bukan saran investasi.
- AKSES: SSH dari Ubuntu ini memakai kunci SEMENTARA `~/.ssh/vg_helipod` (ed25519, komentar `vg-helipod-ubuntu`) yang dipasang user lewat konsol web Helipod; kunci WSL lama `vg_helipod`/`helipod_ed25519` tidak ada di mesin ini. `~/Downloads/vektorgauss.pem` = kunci Biznet lama (ditolak Helipod), hapus (AGENDA butir 10). Satu password tertempel di chat oleh user: anggap bocor, ganti. Insiden kecil: klik Chrome salah membuka dialog "Restore entire server?" di panel Helipod; dibatalkan (Cancel), tanpa restore/ketikan; titik pulih 13 Nov 06.39 utuh.
- KEPUTUSAN USER 14 Nov: kunci `vg-helipod-ubuntu` DISIMPAN (tidak dihapus) supaya sesi berikutnya bisa mengecek VPS sendiri; ia hanya ada di `~/.ssh/vg_helipod` mesin Ubuntu ini (jangan disalin ke repo/chat). BELUM: ganti password yang bocor; hapus `~/Downloads/vektorgauss.pem`; cabut kunci ini dari `authorized_keys` VPS bila sudah tak dipakai.
### ✅ EOD MINGGU 15 NOV TERVERIFIKASI + FOLDER ROLLBACK DIHAPUS (izin user "Ya, hapus setelah EOD Minggu") — 15 Nov 21:47
- Dicek (VPS): EOD mulai 19:45 (menunggu relay 30 mnt) selesai `----- done 20:06:44` (±21 mnt, tak ada proses eod.sh tersisa); log tanpa `FAILED`/`Traceback`/`!!`; bagian `-- edge inference snapshot`, `-- Sunday: refresh the stop/target test` dan `... edge analysis` ada tanpa 'timed out'; `analysis_snapshot`: `risk_eval_v1` 19:59, `research_v1` 20:02, `edge_inference_v1` 20:06 (semua 15 Nov); `vg-web`+`postgresql` active, healthz 200, OOM 0, RAM tersedia ±2,4 GB, swap terpakai 253 MB dari 4 GB, disk `/` 27 GB bebas (54%).
- DIHAPUS (nama persis): `~/vg-src-before-batching|edgeaudit|eodinference|riskaudit|gridcluster`. TIDAK disentuh: m0, pr5, pr6, `deploy-bak-*`, dan folder `vg-src-before-*` lain (bl33, cache2 dst., sebagian dari sesi lain).
- ANOMALI (bukan akibat kode): relay `VektorGauss-Relay` terjadwal Senin-Jumat saja (`DaysOfWeek 62`), jadi EOD Sabtu/Minggu berjalan TANPA tunnel: `collect_disclosure`/`collect_trading_halts` x4, `collect_hsc` (ConnectionError ke proxy 127.0.0.1) dan jendela harga/indeks 10-13 Nov 'blocked rows=0' (data sudah ada dari hari kerja; tak ada data bursa baru akhir pekan) + 30 mnt menunggu relay. Status digest menampilkan '9 failed runs'. Senin 16 Nov jendela terisi ulang. Pilihan: biarkan, atau ubah trigger relay ke 7 hari (PC harus hidup) / lewati tunggu relay di akhir pekan (`eod.sh`).
- Beban berat pertama (risk-eval + research + edge-inference di VPS) selesai tanpa OOM: tak perlu `VG_RESEARCH_WORK_MEM`.

### ✅ collect-hsc DIBLOK 403 — penyebab ketemu + coba-ulang — DEPLOYED 14 Nov 11:35 (7bd99bc di VPS, tanpa restart: hanya dibaca cron; ada commit sesi lain yg ikut digabung via rebase; nilai asli teruji di EOD Minggu/Senin)
- Riwayat `run_log`: 10, 11, 12 Nov `ok` (89 event) di VPS; 13 Nov `blocked` (0 event). Arsip mentah `data/artifacts/idx_hsc_page/2026-11-13/*.html` = halaman tantangan Cloudflare ("Just a moment...", managed challenge), pukul 19:26 (±11 mnt setelah EOD mulai menembak IDX lewat relay yg sama). Jadi sementara/berbasis laju, BUKAN blokir permanen IP data center. Dampak kecil: HSC hanya lencana dasbor (tak ada perhitungan yg membacanya) dan halaman memuat SELURUH riwayat -> hari terlewat pulih sendiri saat sukses lagi.
- UBAH (`sources/hsc.py`): `IdxHscPageSource.fetch` mencoba ulang hasil `blocked` setelah jeda `RETRY_WAITS=(45, 120)` dtk (koneksi baru tiap kali; maks +165 dtk di EOD); ok/error/no_data dikembalikan seketika. 3 tes baru di `test_hsc.py` (14 lulus). Belum teruji live (relay hanya hidup 19:00-22:30 hari kerja): nilai asli terlihat di EOD Minggu/Senin: `grep collect-hsc ~/eod.log`.
- Jika tetap diblok setelah coba-ulang: opsi berikut = jalankan `collect-hsc` sekali lagi di akhir EOD (jauh dari rentetan panggilan IDX) atau pakai kunci jeda antar-panggilan IDX.

### ✅ CACHE /stock/{ticker} DAN /health — DEPLOYED 13 Nov 17:19 (6680db4; cadangan `~/vg-src-before-cache2`; terukur: `/stock/BBCA` 1,72 dtk pertama -> 0,08 berikutnya, TLKM 1,13 -> 0,06, `/health` 0,41, `/stalker` 0,004, `/track-record` 0,13, jurnal 0 galat) — 13 Nov ±17:40
- Sebelum: `/stock/BBCA` 1,6 dtk (tanpa cache, 686 KB), `/health` 1,25 dtk (cache 60 dtk tanpa SWR + panel `run_log` tak di-cache). Sesudah (`app.py`): `_STOCK_CACHE` (300 dtk, SWR, `max_entries=400` krn ticker dipilih pengunjung), `_HEALTH_CACHE` kini SWR, `_RUNLOG_CACHE` 60 dtk SWR, `system_health` ikut `_warm_pages`. `TTLCache(max_entries=)` baru = buang entri tertua dulu. Tes: `test_max_entries...`; `tests/conftest.py` membersihkan ketiga cache tiap tes dan tiap `monkeypatch.setattr` (tes lama memalsukan loader utk ticker yg sama berulang). 1.674 lulus (+1 gagal lingkungan `test_task_scripts`).
- Catatan jujur: data `/stock` kini bisa setua ±5 menit (+ satu pemuatan) dan `/health` ±1 menit; cap waktu bangun halaman lain tak berubah. Pengunjung pertama per ticker tetap menunggu ±1,5 dtk.

### ✅ DEPLOY KE HELIPOD: BL-33 + label KSEI + kecepatan web + log putus perekam — SELESAI 13 Nov 16:51 (izin user "Ya, kerjakan butir 1 dan gabung deploy-nya")
- Langkah: push `094c90c` ke GitHub; di VPS cadangan kode lama `~/vg-src-before-bl33` (+ `~/Caddyfile.before-bl33`), `git merge --ff-only` (e171045 -> 094c90c), `systemctl restart vg-web`, Caddyfile baru divalidasi lalu `systemctl reload caddy`. Tak ada EOD/perekam berjalan saat itu.
- TERVERIFIKASI di produksi: healthz 200; header CSP/COOP/CORP/Permissions-Policy/HSTS ada; header `Server` TIDAK ada; `/docs`, `/redoc`, `/openapi.json` = 404 walau dgn login; tanpa login 401; POST tanpa Origin = 403; jurnal `vg-web` 0 galat. Kecepatan setelah pemanasan: `/stalker` 17,8 dtk (hitungan pertama pasca-restart) -> 0,003 dtk; `/track-record` 0,11; `/coverage` 0,005; `/today` 0,03. Masih lambat: `/health` 1,25 dtk dan `/stock/BBCA` 1,6 dtk (tanpa cache).
- BELUM diperiksa: tampilan di browser (CSP + font Google) — user perlu membuka https://vektorgauss.biz.id sekali dan memastikan halaman/font normal; bila rusak, rollback = salin `~/Caddyfile.before-bl33` dan `~/vg-src-before-bl33` lalu restart. Perekam baru ikut mencatat putus mulai Senin 16 Nov.

### ✅ PEREKAM: SATU BARIS PER PUTUS + RINGKASAN UPTIME — 13 Nov ±17:00
- Latar: 13 Nov 103 koneksi/102 putus (buta cuma 15,8 dtk) vs 12 Nov 73/72 (buta 2.537 dtk, HTTP 502); `tradeflow.py` mendokumentasikan putus ±tiap 10 mnt sejak awal, kini ±tiap 4 mnt. Log hanya berisi ringkasan, jadi pola (periodik atau acak) tak bisa dibaca.
- UBAH (`tradeflow.py`): `Recorder.drop_log` (diisi `record()` dgn `print`) menulis `drop HH:MM:SS up <dtk>s close_code=<kode> <galat>` tiap koneksi yg berakhir sebelum hari selesai; `Stats.uptimes`; ringkasan menambah `uptime per connection min/median/max a/b/c s`. Logger yg gagal tak mengganggu perekaman. 2 tes baru (`test_tradeflow.py`, 83 lulus). Berlaku mulai perekam Senin 16 Nov 08:55: baca `grep ^drop ~/record_trades.log` dan lihat apakah uptime konstan (batas sesi/proxy penyedia) atau acak; lalu lapor ke penyedia.

### ✅ KECEPATAN WEB — pengunjung tak lagi menunggu hitung ulang (kode lokal, BELUM di-deploy) — 13 Nov ±17:15
- UKUR (produksi, dari VPS ke 127.0.0.1:8787, cache dingin vs hangat): `/track-record` **28,5 dtk** dingin / 0,1 hangat; `/stalker` **15,8 dtk**; `/coverage` 2,4; `/` 1,6; `/today` 1,8; `/health` 1,5; `/stock/BBCA` 0,86 hangat (686 KB HTML); halaman lain < 0,4 dtk. Caddy sudah `encode zstd gzip`, jadi ukuran HTML besar tidak jadi masalah di jaringan. Penyebab lambat: cache TTL kedaluwarsa (30 mnt utk tracker) lalu pengunjung berikutnya menunggu hitung ulang; `/stalker` = `GROUP BY` atas `broker_levels` (13,8 jt baris, ±18 dtk) + `broker_flows` (6,0 jt baris, ±4,5 dtk) hanya utk daftar ±99 broker yang hampir tak berubah.
- UBAH: `TTLCache(serve_stale=True)` = stale-while-revalidate (`web/cache.py`): bila nilai sudah ada, pengunjung TIDAK pernah menunggu; nilai kedaluwarsa/versi berubah dikembalikan seketika (cap waktu hitung aslinya tetap tercetak) dan SATU thread latar per kunci membangunnya ulang; hanya hitungan pertama yang memblokir; `?fresh=1` tetap memaksa hitung ulang; kegagalan rebuild mempertahankan nilai lama. Dipakai di cache berat: EVAL, TODAY, PATTERN, HOME, ANALYSIS, COVERAGE, RISK, RESEARCH + `_BROKERS_CACHE` baru (6 jam). Cache 'live'/strip/health TIDAK diubah. `_lifespan` kini menjalankan `_warm_loop` (awal + tiap 240 dtk memanggil `forward_tracker`, `stalker`, `coverage`) dan berhenti saat shutdown. 6 tes baru di `tests/test_web_cache.py`; suite 1.671 lulus (1 gagal `test_task_scripts::test_detach...` juga gagal di pohon bersih = lingkungan /mnt/c, bukan kode).
- BELUM: push + deploy (butuh izin; sama dgn BL-33, bisa satu kali deploy). SISA ide: `/stock/{ticker}` 0,86 dtk hangat (tak ada cache) dan HTML 686 KB; daftar broker bisa pakai tabel ringkas bila ingin start dingin < 1 dtk.

### ✅ BUTIR 2-4 SARAN URUTAN (DB shadow, BL-33/BL-07, bug KSEI) — DB shadow DIHAPUS di produksi; kode BL-33 + label KSEI di clone lokal (`8b5da15` + commit berikutnya), BELUM di-push/di-deploy — 13 Nov ±16:50
- (2) DB SHADOW DIHAPUS (izin user "Mulai dari butir 2 sampai 4"): sebelum `dropdb` diperiksa: 0 koneksi, tak ada cron aktif yg menyebut shadow, isinya salinan LAMA (price_bars sampai 11 Nov, produksi 12 Nov; signal_log 2,36 jt vs 2,46 jt). `sudo -u postgres dropdb vektorgauss_shadow` -> disk `/` **17 GB -> 23 GB bebas**; produksi utuh (7.509 MB, price_bars 1.402.406 sampai 12 Nov, healthz 200, postgresql + vg-web aktif). Sisa: `~/vektor-gauss/.env.shadow` (menunjuk DB yang sudah tak ada; tak dipakai) dan `~/eod-shadow.log`.
- (3) BL-33 (VG-SEC-007) KODE SELESAI + 293 tes web/keamanan lulus, BELUM di-deploy: `/docs`, `/redoc`, `/openapi.json` mati (404 walau dgn kata sandi); Content-Security-Policy (`self` + font Google saja; tes mencocokkan SEMUA template dgn kebijakan itu), Permissions-Policy, COOP/CORP; **POST tanpa `Origin` DITOLAK** (fallback hanya `Sec-Fetch-Site: same-origin` atau `Referer` host sendiri; dulu curl/tes tanpa Origin diterima); tabel throttle dibatasi `MAX_TRACKED=5000` (klien yg terkunci tetap terkunci) + batas GLOBAL `GLOBAL_MAX_FAILURES=120`/5 mnt: tebakan salah dari semua alamat ditolak 429 tanpa dievaluasi, kata sandi BENAR selalu lolos; `uvicorn server_header=False`; `deploy/vps/Caddyfile` membuang header `Server` (harus diterapkan MANUAL di server: `sudo cp` + `sudo caddy reload`). ⚠ SEBELUM/SESUDAH deploy: buka dasbor di browser dan pastikan halaman + font tampil (CSP baru); rollback = `~/vg-src-before-*` + Caddyfile lama.
- (3) BL-07 (VG-SEC-005) SUDAH SELESAI sebelumnya: `telegram.TelegramError` hanya memuat status HTTP/nama kelas, tanpa URL berisi token (`tests/test_telegram_token.py`); log VPS (`eod.log`, `status.log`, `record_trades.log`, `deep_backfill.log`, `backup.log`, jurnal `vg-web`) dan log WSL tidak memuat string mirip token (0 kecocokan). TOKEN BOT SENDIRI tetap TIDAK diputar (risiko diterima user D3b).
- (4) BUG KSEI `scripless_pct` ternyata SUDAH DITANGANI (catatan lama "belum diperbaiki" usang, memori dikoreksi): tag v2 `KSEI2-*` tidak mengukur melewati lompatan scripless >= 5 poin dan hanya memakai berkas yg sudah terbit; `signal_flags` menandai sinyal v1 (`ksei_scripless_jump` 46.849 sinyal = ±10% dari KSEI-INST-AKUM/RITEL-EXIT v1; `ksei_unpublished` 102.603); baris v1 tak diubah (aturan beku, BL-01). Dampak: sinyal v1 yg ditandai punya rata-rata ret2_h5 LEBIH RENDAH (INST-AKUM 0,11% vs 0,29%; RITEL-EXIT 0,01% vs 0,21%) = artefak mengencerkan, bukan menggelembungkan; edge matched v2 (+0,09..0,10%) = v1, jadi kesimpulan audit tahap 3 tidak bertumpu pada artefak. SISA nyata yg diperbaiki: tooltip grafik kepemilikan berbunyi "% of all shares" padahal basisnya saham terdaftar KSEI -> kini "% of the KSEI-registered shares" (`charts.py`, tes di `test_web_ownership.py`).
- BELUM: push + deploy BL-33/label (butuh izin; jendela 16:20-18:55 atau akhir pekan; urutan: cadangan, `git merge --ff-only`, restart `vg-web`, terapkan Caddyfile + reload, cek browser, 0 error jurnal); BL-33 sisa kecil: Basic auth satu faktor + user bawaan `vg` (di `config.py`), tanpa pengerasan lanjut.

### ✅ UPDATE OS HELIPOD — pembaruan paket DITERAPKAN, upgrade rilis DITUNDA (keputusan user: tetap di 24.04) — 13 Nov 08:27
- Keadaan VPS (`ssh ubuntu@43.173.51.206`): Ubuntu **24.04.5 LTS**, kernel `6.8.0-149-generic`, uptime ±1 hari, `unattended-upgrades` aktif (keamanan otomatis), tanpa paket ditahan. `apt-get update` -> hanya 3 paket tertunda, **0 pembaruan keamanan**, tanpa kernel, tanpa reboot-required. DITERAPKAN atas izin user ("update ubuntu ... upgrade juga jika tersedia"): `sudo apt-get upgrade -y` -> hanya `gh` 2.103.3 -> 2.104.0 (2 paket `distro-info` ditahan rilis bertahap Ubuntu, akan naik sendiri). Tanpa restart layanan (needrestart bersih); postgresql/caddy/vg-web/cron aktif, healthz 200, `gh auth` tetap login jaringan-dev (backup mingguan bergantung padanya).
- RILIS BARU tersedia: `do-release-upgrade -c` -> **26.04.1 LTS** (`Prompt=lts`). TIDAK dijalankan; user memilih "Tetap di 24.04 (Disarankan)". Alasan: (1) venv aplikasi `~/vektor-gauss/.venv/bin/python -> python3` memakai Python 3.12.3 SISTEM -> upgrade rilis mengganti Python sistem dan merusak venv (`vg ...`, EOD, vg-web gagal) sampai venv dibangun ulang; (2) PostgreSQL 16.15 (cluster `16/main`, 14 GB data) perlu migrasi cluster (`pg_upgradecluster`) bila paket diganti ke versi baru; (3) Caddy 2.6.2 dari repo Ubuntu ikut naik; (4) kernel baru butuh reboot (perekam transaksi, EOD, relay terputus); (5) disk 17 GB bebas (dump penyedia 12,4 GB) tipis utk unduhan beberapa GB; (6) tak ada snapshot penyedia yang bisa dipastikan dari sini; (7) 24.04 LTS didukung sampai 2029 dan tak ada pembaruan keamanan tertunda; (8) sewa Helipod berakhir ±9 Des -> lebih baik server baru langsung 26.04 saat migrasi (Python 3.14 + venv baru, `pg_dump`/restore PG, uji penuh di server salinan, lalu cutover).
- BILA SUATU SAAT DIINGINKAN (rencana ringkas, belum dikerjakan): jendela Sabtu/Minggu pagi di luar EOD 19:15-±21:30 dan perekam 08:55-16:05 (hari kerja); cadangan penuh dulu (`pg_dumpall` + `~/vektor-gauss/data` + `.env` + `backup.key` di luar VPS) dan snapshot penyedia; `do-release-upgrade` lewat `tmux`; sesudahnya bangun ulang venv (`python3 -m venv .venv && pip install -e '.[web]'`), `pg_upgradecluster`, `vg init-db`, jalankan tes di VPS, cek `crontab`, `vg-web`, healthz, dan EOD pertama.
- Pantau: disk VPS 17 GB bebas (dump penyedia `/var/backups/helipod-db/postgres-all.sql` 12,4 GB); folder rollback `~/vg-src-before-*` dihapus setelah EOD Minggu 15 Nov terverifikasi.

### ✅ LANJUTAN AUDIT, 4 BUTIR (n efektif, grid + risk-parity, cluster dua arah + matched tanpa potong, pembersihan) — di GitHub (`6205b62`) + DI-DEPLOY ke Helipod 13 Nov 08:10, diukur di produksi 08:11–08:22 — 13 Nov ±08:30
- Commit lokal (di atas `dacbddf` = `origin/main` = Helipod `232d659`+catatan): `3da35dc` n efektif; `e14b9c6` cluster dua arah + matched tanpa potong; `d922feb` grid sensitivitas + portofolio risk-parity. Semua tes terkait lulus di WSL (104 + 177).
- (1) LANTAI n EFEKTIF: `research.MIN_EFF_BLOCKS=30`, `MIN_DAYS=150` hari sinyal (30 blok x 5) berlaku utk `research._thin` (strength/pays/signal_exists/avoid/layers), `edge_inference` dan `risk_eval.inference` (dulu 40 hari = 8 blok; itu yg meloloskan `INSIDER2-AKUM` 147 sinyal/45 hari). Pola di bawahnya: angka tampil, tak pernah dilabeli nyata/kandidat/positif/avoid. Efek: banyak tag kecil kini "Too little data" (bukan "No evidence").
- (2) GRID + RISK-PARITY (`risk_eval`): `vg risk-eval --grid` (tersirat `--save`, `--no-grid` utk melewati): aturan pada SEMUA saham (bukan pola), stop 1/1,5/2/3 ATR x tahan 5/10/20 x target 1/2/3R, tiap sesi ke-10 per saham; panel `#grid` di `/risk-test`. Irisan nyata (WSL, sejak 2026-06-01; 59 dtk, puncak 123 MB): **0 dari 48 sel di atas nol setelah biaya** (terbaik 3 ATR/10 sesi/hold −1,02%). Portofolio risk-parity Rupiah (`risk_parity_portfolios`: bobot 1/jarak stop, slot 10 sesi, modal Rp100 jt, pembanding bobot sama, porsi trade saham < Rp5 M) di snapshot `portfolio`; panel `#rp-portfolio`. Run penuh di produksi SUDAH (13 Nov 08:18; lihat angka resmi).
- (3) CLUSTER DUA ARAH + TANPA POTONG (`research`): `two_way` (Cameron-Gelbach-Miller saham x blok 5 hari; agregat di SQL `r_cell`/`r_e`; hanya jendela penuh), diuji terhadap perhitungan langsung; `edge_unc`/`q_unc` (matched tanpa winsorize); `matched_ok`/`factor_ok`/`pays`/`avoid_signal` juga butuh interval cluster; label baru "Weak: not robust to the same stocks being flagged repeatedly" dan "Depends on clipping extreme returns"; kolom baru di `/research`; `vg research --data-since DATE` = irisan diagnostik (ditolak bersama `--save`). SQL divalidasi di Postgres pada irisan sejak 2026-06-01 (276 dtk; semua pola "Too little data" krn <150 hari). ✅ Run PENUH query cluster DIUKUR di produksi (lihat bullet PUSH + DEPLOY: 217 dtk, memori min 1.940 MB); di salinan WSL tidak pernah dijalankan penuh (host Windows kehabisan memori: 0,2 GB bebas).
- (4) PEMBERSIHAN (atas permintaan user): dihapus di VPS hanya file BUATAN SAYA (skrip analisis `snap_*.py`, `sum_vps.py`, `res_snap.py`, `sector_chk.py`, `prod_*.py`; log/keluaran `risk-eval.*`, `edge-inference.*`; `/tmp/risk_eval_v1.json`, `/tmp/pg.html`, `/tmp/rt.html`) dan di WSL `/tmp/re_*`, `ei*_`, `rs*_`, `reb.*`, `page.html`. DIBIARKAN: `~/vg-src-before-batching|edgeaudit|eodinference|riskaudit` (rollback aktif, ±10 MB; hapus setelah EOD Minggu 15 Nov terverifikasi), dan semua yg bukan milik sesi ini (`vg-src-before-m0|pr5|pr6`, `deploy-bak-*`, dll.).
- ⚠ TEMUAN DISK VPS: `/var/backups/helipod-db/postgres-all.sql` = **12,4 GB** (dibuat 02:37 oleh penyedia Helipod, bukan kita); disk `/` 70% terpakai, **17 GB bebas** (sebelumnya ±29 GB). Pantau: bila dump ini bertambah/berlipat tiap malam disk bisa penuh (+ tabel sementara riset/`risk-eval`); keputusan retensi ada di user/penyedia.
- ✅ PUSH + DEPLOY (atas izin user "Push dan deploy", 13 Nov 08:10; VPS idle): `dacbddf..6205b62` di `origin/main`; Helipod `dacbddf -> 6205b62` (cadangan `~/vg-src-before-gridcluster/`; `bash -n` + `py_compile` ok; 157 tes lulus di VPS; `vg-web` restart, healthz 200). UKUR DI PRODUKSI (skrip sekali-pakai dgn pengawas memori < 300 MB dan `PGOPTIONS statement_timeout=1500000`; skrip + log DIHAPUS 13 Nov ±09:00 atas izin user, polanya: jalankan di latar dgn `setsid nohup`, sampel `free -m`/`df` tiap 3 dtk, `kill` bila tersedia < 300 MB): **`vg risk-eval --save --reps 1000` (kini + grid + portofolio) exit=0, 434 dtk, memori tersedia MIN 1.856 MB; `vg research --save` (kini + cluster dua arah + tanpa potong) exit=0, 217 dtk (3 mnt 37 dtk), MIN 1.940 MB; disk bebas minimum 15,8 GB (tabel sementara ±1,5 GB, dilepas); killed=0; 0 OOM.** `/risk-test` 200 (panel #grid, #rp-portfolio, #exits ada), `/research` 200 (kolom "Matched, by stock and time"/"unclipped" ada), 0 error di jurnal `vg-web` -> EOD Minggu 15 Nov 19:15 (`timeout 2400` utk `risk-eval` dan `research`) aman dari sisi memori/waktu. Snapshot produksi `risk_eval_v1` (08:18) dan `research_v1` (08:22) SUDAH versi baru.
- ANGKA RESMI PRODUKSI (data penuh): `research_v1` 39 pola semua saham: 7 "Fades after sector and momentum controls" (MARKUP +0,24→−0,18, KSEI-KONFIRM, KSEI2-KONFIRM, CROSSING-TINGGI, DISTRIBUSI-ASING, BROKER2-ASING-DIST, BROKER-DOMISILI-KONFIRM), **3 "Depends on clipping extreme returns"** (KSEI-RITEL-EXIT, KSEI2-RITEL-EXIT, KSEI2-INST-AKUM: matched tanpa potong tak lagi > 0), 5 "Real but too small" (tersisa mis. KSEI-INST-AKUM +0,11 [+0,04,+0,18], dua arah [+0,02,+0,20], tanpa potong [+0,02,+0,18]), 15 tanpa bukti, 9 data tipis (< 150 hari), 0 Candidate; **0 pola "not robust to repeated stocks"** (interval dua arah hanya sedikit lebih lebar: KSEI-RITEL-EXIT bootstrap [+0,02,+0,18] vs dua arah [+0,00,+0,19], 856 saham); avoid-signal 2: `DOM-RETAIL` (0,15%/trade 5 hari) dan `AKUM-NETRAL-WASH` (0,51%). `risk_eval_v1`: **grid semua saham 4 dari 48 sel di atas nol setelah biaya (terbaik 2 ATR / 20 sesi / hold +0,20%) — KOREKSI atas "0 dari 48" yg saya tulis dari irisan Juni–Okt; lingkup likuid 0 dari 48 (terbaik −1,52%)**: sel positif kecil = hold jangka panjang pada seluruh pasar (drift 2020–2026), bukan keahlian aturan keluar. Portofolio risk-parity Rp100 jt, hold 10 hari bergulir tiap sesi (≈25 putaran modal/tahun x biaya 1,7% = beban besar): baseline semua saham −80,7% (Rp19 jt; bobot sama −75,5%), likuid −92,0% (Rp8 jt); dari 30 pola non-tipis hanya 1 di atas Rp100 jt (`BROKER-ASING-DIST` Rp209 jt), likuid 0 dari 29. Inferensi semua saham: 104 tanpa bukti, 7 bagus-sendiri, 9 mengalahkan pasar sebelum biaya tapi tidak sesudah, 36 data tipis, **0 "Positive after costs"** (5 palsu sebelumnya, `INSIDER2-AKUM`/`SUBSTANTIAL2-AKUM`, kini "Too little data").
- BELUM: median/worst matched dan kalibrasi impact dari `trade_tape` (forward-only); n efektif tetap "hari/5" sebagai tampilan (CI cluster yg memperhitungkan ketergantungan sudah ada); hapus `~/vg-src-before-batching|edgeaudit|eodinference|riskaudit|gridcluster` (rollback) setelah EOD Minggu 15 Nov terverifikasi; pantau disk VPS (dump penyedia 12,4 GB, 17 GB bebas). EOD Jum 13 Nov 19:15 -> cek baris "-- edge inference snapshot" tanpa FAILED; EOD Minggu 15 Nov -> baris `risk-eval` + `research` (kini versi baru) di `eod.log`.

### ✅ AUDIT KUANTITATIF TAHAP 2 (Stop & Target) + TAHAP 3 ("Is the edge real?") — di GitHub + DI-DEPLOY ke Helipod (`1dc3b6a`), snapshot `risk_eval_v1` produksi diperbarui — 13 Nov 07:30
- Commit (semua di `origin/main`, clone Windows + WSL): `6b0a759` MAE/MFE + batas bar ambigu + path; `8b68db6` net dalam R, biaya per sinyal, inferensi vs pasar; `c0ff485` halaman `/risk-test` (Exploratory, #exits #ambiguity #path #inference, `web/riskview.py`); `6f5c36b` run Minggu `risk-eval` dibatasi (`nice`, `timeout 2400`); `00462b6` opsi `--entry vwap`; `98a13d4` gerbang ekonomi + `q_neut=None` gagal + uji sisi negatif/avoid-signal di `/research`; `c7c4552` edge terkoreksi sektor + momentum; `19cb6a6` query riset jadi tabel sementara berindeks; `1519f28` `risk-eval` memuat saham per 80 (memori terbatas).
- HASIL tahap 2 (salinan WSL, data ≤ 28 Okt; `risk-eval`): 0 pola positif setelah biaya pada inferensi (flat dan model); 33 pola n≥200, hanya `BROKER-ASING-DIST` (sampel kecil) net 2R positif di kedua mode entry. Bar ambigu hanya 0,1% trade (selisih stop-first vs target-first ≤ 0,04 pp) = urutan stop/target TIDAK relevan. Blok 61% time-exit rata-rata net −0,3% s/d −1,1%; stop (26%) rata-rata −11% dgn MFE +0,29R. Excess atas ALL STOCKS dihitung SEBELUM biaya (versi pertama dgn biaya per sinyal menghasilkan excess palsu +1,6–1,9% krn pola KSEI memilih saham besar = murah; ada tes regresi). Entry VWAP t+1 vs close: efek kecil (rata-rata −0,035 pp pada hold; MARKUP −0,26) — bias entry TIDAK sebesar dugaan awal.
- HASIL tahap 3 (WSL, 39 pola, semua saham): verdict beli tak berubah (0 Candidate; 0 lolos biaya, q_net 1,00 semua). Edge terkoreksi sektor+momentum: **6 pola "Fades after sector and momentum controls"** (MARKUP +0,24→−0,18, DISTRIBUSI-ASING +0,25→−0,04, CROSSING-TINGGI, KSEI-KONFIRM, KSEI2-KONFIRM, BROKER2-ASING-DIST) = pola berbasis harga tadinya tampak nyata hanya karena momentum/sektor; tag KSEI besar tetap +0,10% (tetap tak membayar biaya 4,7%). **Avoid-signal 5→2** setelah kontrol: `DOM-RETAIL` (−0,13%/trade 5 hari) dan `AKUM-NETRAL-WASH` (−0,53%); `MARKDOWN`, `DOM-RETAIL2`, `SUBSTANTIAL-AKUM` gugur. Koreksi atas premis auditor: biaya per sinyal 1,7–6,4% (bukan 0,4%); q_matched dan q_net sudah terpisah.
- DI HELIPOD (deploy 13 Nov 00:21, izin user): kode `6f5c36b` (halaman `/risk-test` baru, `edge-inference` di EOD, batas waktu run Minggu); `vg-web` restart; snapshot `edge_inference_v1` ditulis (23:06). K7: rentang utama 805/805 hari selesai 00:33 (rc=0), fase "illiquid" selesai ±01:21, kuota arjum tersisa ±7k pada 01:13; 0 OOM.
- ⚠→✅ KEJADIAN PRODUKSI 13 Nov 01:21 (SUDAH DIPERBAIKI): `risk-eval --save` di VPS dihentikan pengawas memori setelah 61 dtk (tersedia 129 MB < 300; exit 143, tanpa OOM) krn pemuat lama menahan 1,4 jt bar + 1,1 jt sinyal (>2 GB) di VPS 3,6 GB. PERBAIKAN `1519f28` (pemuat per 80 saham) **DI-DEPLOY 13 Nov 07:19–07:20 atas izin user "Ya, deploy 1519f28 ke Helipod"** (VPS idle, load 0; cadangan `~/vg-src-before-batching/`; ff `6f5c36b -> 1dc3b6a`; 114 tes lulus di VPS; `vg-web` restart, healthz 200). Diukur di DB produksi dgn pengawas: **`vg risk-eval --save --reps 1000` selesai exit=0 dalam 340 dtk (5 mnt 40 dtk), memori tersedia MINIMUM 1.837 MB, killed=0, 0 OOM** -> run Minggu 15 Nov 19:15 (`nice -n 10 timeout 2400`) aman. `/risk-test` live: 200, panel exits/ambiguity/path/inference semua ada, tanpa "predates", 0 error di jurnal `vg-web`. (Pengukuran sebelumnya di WSL dihentikan sistem krn host Windows kehabisan memori; tak perlu diulang.)
- ANGKA RESMI `risk_eval_v1` PRODUKSI (dihitung 13 Nov 07:26; jendela 2020-01-15..2026-10-29; biaya flat 1,7%, entry close): lingkup semua saham — baseline ALL STOCKS n=1.051.881, hold −0,86%, net 2R −1,28% (−0,189R), bar ambigu 0,11%, stop/target/time 26/13/61%, rata-rata net stop −11,1% / target +17,9% / time −1,09%; dibiarkan tanpa exit: +1R 33%, +2R 14%, +3R 7%, menyentuh level stop 27%; 33 pola n≥200, **1 positif di 2R**, 10 mengalahkan hold baseline; selisih stop-first vs target-first maksimum 0,04 pp. Likuid — baseline n=248.579, hold −1,63%, net 2R −1,79%; 29 pola, **0 positif**. Inferensi: semua saham 122 tanpa bukti, 12 "bagus sendiri", 9 "mengalahkan pasar sebelum biaya, tidak sesudah" (MARKUP, DISTRIBUSI-ASING, TIKET-BESAR-AKUM, ...), 8 data tipis, **5 "Positive after costs"**; likuid 0 positif, 26 mengalahkan pasar sebelum biaya.
- ✅ BATAS WAKTU `vg research --save` MINGGU (`232d659`, di-deploy ke Helipod 13 Nov 07:28 atas izin user "Ya, deploy ke Helipod"; hanya `scripts/eod.sh` + tes, `vg-web` TIDAK di-restart, VPS idle, cadangan `~/vg-src-before-batching/eod.sh.before-research-timeout`): `nice -n 10 timeout 2400 vg research --save > /dev/null || echo "research FAILED or timed out ..."` (sama seperti `risk-eval` Minggu `timeout 2400` dan `edge-inference` harian `timeout 1200`); kegagalan/timeout hanya menulis satu baris di `eod.log`, halaman memakai snapshot sebelumnya. Query riset baru (tabel sementara berindeks) ±273 dtk di salinan WSL tetapi BELUM diukur di VPS. CEK: EOD Jum 13 Nov 19:15 -> baris "-- edge inference snapshot" tanpa FAILED; EOD Minggu 15 Nov 19:15 -> baris `risk-eval` dan `research` di `eod.log` (durasi, tanpa "FAILED or timed out"); sesudahnya `analysis_snapshot.computed_at` utk `risk_eval_v1`, `research_v1` (kolom sektor+momentum baru), `edge_inference_v1` bergeser. HEAD VPS = `232d659`.
- ⚠ CATATAN 5 "Positive after costs" (semua saham, biaya FLAT 1,7%): semuanya `INSIDER2-AKUM` (n=147, 45 hari sinyal; net +4,1% s/d +7,9%, q 0,049–0,059; hold/1R/2R/3R) dan `SUBSTANTIAL2-AKUM` 1R (n=103, 40 hari; +2,28%, q 0,049). TIDAK dipercaya: sampel sangat tipis (hanya ±9 blok independen; 40 hari = lantai MIN_DAYS), SUBSTANTIAL2-AKUM gagal di 2R/3R/hold, keduanya di luar keluarga 17 tag `FORWARD-REGISTER.md`, dan hasil WSL dgn biaya MODEL tak memuat satupun. Usulan (belum dikerjakan): syarat n efektif (mis. >= 30 blok independen) sebelum verdict "Positive after costs"/Candidate.
- (SUDAH DIKERJAKAN 13 Nov — lihat entri "LANJUTAN AUDIT" di atas: grid, risk-parity, cluster dua arah, matched tanpa potong, pembersihan file bantu) - BELUM: langkah 6 tahap 2 (grid sensitivitas stop/target/horizon) dan portofolio risk-parity Rupiah; tahap 3 langkah 3 (cluster dua arah saham x waktu, n efektif) dan 4 (matched tanpa potong, sensitivitas KAPPA/ukuran order); selisih n baseline `risk-eval` WSL (1.049.080) vs snapshot produksi lama (1.155.869) belum dijelaskan (dugaan batas stop 25% BL-14); bersihkan file bantu di VPS (`~/snap_*.py`, `~/sum_vps.py`, `~/res_snap.py`, `~/sector_chk.py`, `~/risk_after_k7.sh`, `~/risk-eval.*`, `~/vg-src-before-*` x3) dan `/tmp/re_*`, `/tmp/rs*_*` di WSL; query riset yg menggantung di WSL sempat memakai 28 mnt/1,7 GB (dibatalkan per PID; run baru memakai `PGOPTIONS=-c statement_timeout=1500000`).

### ✅ AUDIT KUANTITATIF Q1–Q5 ATAS TABEL "EXPECTANCY BY HORIZON" — langkah 1–6 SELESAI, di GitHub + DI-DEPLOY ke Helipod, hasil PRODUKSI di bawah — 12 Nov malam (deploy 23:05, izin user) (rencana: ~/.claude/plans/pasted-content-id-470d-gunakan-prompt-declarative-lemur.md)
- Asal: auditor eksternal menuduh 5 hal pada tabel `web/edge.py` (halaman `/track-record`). Semua TERBUKTI dari kode: (Q1) avg return = rata-rata aritmetika mentah, tanpa median/avg win/avg loss/payoff/profit factor; (Q2) tabel GROSS, biaya hanya di `/research`; (Q3) tanpa SE/CI, sinyal beruntun tidak di-dedup; (Q4) tanpa koreksi multiple testing, in-sample; (Q5) tanpa max drawdown/equity curve/filter likuiditas. Koreksi premis: horizon di kode H+1/3/5/10 (bukan H+6); "193.590 sinyal" = `KSEI-RITEL-EXIT` (193.445 sinyal -> hanya **4.590 episode** setelah dedup, ±42x terhitung ganda).
- KODE (commit `68469c4` langkah 1–4, `8cdbc60` langkah 5–6; di `origin/main`, clone Windows, clone WSL):
  - `web/edge.py`: `load_stats` (median, p5, worst, avg win/loss, payoff, profit factor; semua sinyal vs EPISODE = flag pertama dari rangkaian hari beruntun, kalender `market_breadth2`), `insample_source`/`frozen_source`, `inference_view`, `portfolio_view`.
  - `edge_inference.py` + `vg edge-inference [--reps N] [--save]` (snapshot `analysis_snapshot` nama `edge_inference_v1`): excess return vs pasar, winsorize harian 1/99 (`ret2_daily`), biaya per sinyal (model `research.py`: FEE+tick+impact Rp100 jt), CI block-bootstrap + p, **BH q atas SEMUA tes (pola x horizon: 148 di lingkup "all", 120 di "liquid")**, lingkup `all`/`liquid` (nilai >= Rp5 M), hanya data IN-SAMPLE (< `FREEZE_SINCE` 2026-11-09).
  - `edge_portfolio.py`: buku bergulir per pola (kohort bobot sama, slot 1/H, hasil dibukukan di hari keluar, H=5/10) -> equity curve, max drawdown, hari di bawah puncak, Calmar, pasar sebagai pembanding.
  - `/track-record`: panel baru "Shape of the returns…" (`#distribution`, baris "frozen forward" muncul bila ada hasil beku), "Is it more than luck…" (`#inference`, `?scope=liquid`), "As a portfolio…" (`#portfolio`). Tes baru: `test_edge_distribution.py`, `test_edge_inference.py`, `test_edge_portfolio.py`; ARCHITECTURE.md diperbarui. 111 tes (file edge+web+arsitektur) lulus di WSL.
- HASIL (basis: DB di WSL per 11 Nov, lihat PERINGATAN): H+5 hampir semua tag **median NEGATIF** sementara rata-rata positif (hit 41–48%, p5 −10% s/d −13%, worst −50% s/d −80%) = ditopang tail winner. Inferensi (148 tes): **0 lolos setelah biaya**; 3 "nyata sebelum biaya, gugur sesudahnya" (`TIKET-BESAR-AKUM` H1 gross +0,03% vs biaya ±3,7%; `BROKER-ASING-DIST` H5/H10 gross +2,5%/+3,2%, net −3,8%/−3,1%); 5 bagus-sendiri-tapi-gugur-setelah-koreksi; 140 tanpa bukti; 8 terlalu sedikit data; lingkup likuid 0 lolos dan 36 dari 120 "terlalu sedikit data" (BROKER-ASING-DIST likuid cuma 19 episode). Tanpa winsorize `BROKER-ASING-DIST` H5 tampak +3,0% (q 0,037) -> winsorize menurunkannya (+2,5%, q 0,049). Portofolio: pola besar (`TIKET-BESAR-AKUM`, `AKUM-ASING`, `KSEI-RITEL-EXIT`) total ±−100% dgn drawdown −100% sepanjang sejarah (biaya x ±50 putaran/tahun; drawdown pasar −22% s/d −25%); hanya `BROKER-ASING-DIST` H10 (semua) bertahan (+10,4%, drawdown −27% selama 226 hari, 3x pasar). Kesimpulan SAMA dgn riset sebelumnya: belum ada pola gratis yang tradeable setelah biaya.
- CATATAN KEHATI-HATIAN: (1) biaya lingkup "all" 3–6% per sinyal = ASUMSI impact (order Rp100 jt di saham tipis), bukan ukuran; (2) drawdown portofolio terlalu optimis (kerugian di dalam masa tahan tak terlihat; tanpa batas posisi/kapasitas); (3) tag KSEI masih terkena bug `scripless_pct` palsu (lihat memori/`vektor-gauss-ksei-scripless-artifact`) -> vonis tag KSEI meragukan; (4) semua in-sample, aturan dirancang dgn sejarah terlihat; slice beku (9 Nov+) masih **0 hasil** (return maju baru terbaca ±23–25 Nov).
- ⚠ DATA: angka di butir HASIL di atas dihitung dari DB **WSL** (salinan pra-cutover, 11 Nov 20:12, SEBELUM perbaikan 64 pasangan broker + opsi A). Jangan dipakai sebagai angka resmi — pakai angka PRODUKSI di bawah. Snapshot `edge_inference_v1` di WSL + server lokal WSL (127.0.0.1:8787, log `/tmp/vg-serve.log`) hanyalah salinan lama.
- ✅ DEPLOY HELIPOD — 12 Nov 23:03–23:10 (izin user "Deploy kode ke Helipod dan jalankan edge-inference --save di sana"; di luar jendela EOD; beban idle, RAM tersedia 2,4 GB): cadangan `~/vg-src-before-edgeaudit/` (src + ARCHITECTURE.md.bak); `git fetch` + `git merge --ff-only origin/main` `3017536 -> 8cdbc60` (10 file, tak ada perubahan tak-terlacak yg tertimpa: .env.shadow, .pyproject.sha1, backup.log utuh); py_compile ok; 25 tes (portfolio/inference/distribution/architecture) lulus di VPS; `sudo systemctl restart vg-web` -> active, healthz 200. `vg edge-inference --reps 1000 --save` (nice 10, setsid) selesai **124 dtk**, exit 0, RAM tersedia minimum 2.031 MB, 0 OOM; snapshot `edge_inference_v1` TERTULIS di DB PRODUKSI (satu-satunya tulisan DB). `/track-record` di VPS: 200, 3 panel baru ada, 78 sparkline; muat pertama (cache dingin) 16,6 dtk, berikutnya 0,08 dtk. Dihitung manual, belum dijadwalkan.
- HASIL PRODUKSI (angka resmi; DB Helipod 12 Nov, sesudah perbaikan data broker): 148 tes lingkup "all": **0 lolos setelah biaya**, 2 "nyata sebelum biaya, gugur sesudahnya" (`TIKET-BESAR-AKUM` H1 gross +0,03% vs biaya 3,7%; `BROKER-ASING-DIST` H5 gross +1,80%, q 0,074, net −4,44%), 7 bagus-sendiri-tapi-gugur-setelah-koreksi, 139 tanpa bukti, 8 terlalu sedikit data. Lingkup likuid: 0 lolos, 120 tanpa bukti, 36 terlalu sedikit data.
  **PERUBAHAN PENTING vs salinan WSL:** `BROKER-ASING-DIST` (485 episode, bukan 403) **H10 tidak lagi nyata** (q gross 0,222 dari 0,049) dan portofolionya H10 jadi **−37,6% (drawdown −51%)** dari +10,4% di WSL; H5 −86,5%. Jadi satu-satunya "pemenang" di WSL sebagian disebabkan data broker SALAH (salinan baris hari lama yang kemudian diperbaiki) — bukti tambahan bahwa tag broker lama tak boleh dipercaya sebelum perbaikan. Portofolio pola besar tetap −100% (`TIKET-BESAR-AKUM`, `AKUM-ASING`, `KSEI-RITEL-EXIT`; drawdown pasar −22% s/d −25%); positif hanya sampel kecil likuid (`SUBSTANTIAL2-DIST`, `INSIDER2-AKUM`, `BROKER-ASING-DIST` 19 episode) = tak bisa dipercaya.
- ✅ DIJADWALKAN DI EOD + DEPLOY KE 2 — 12 Nov 23:13 (izin user "jadwalkan" lalu "deploy ke Helipod diizinkan"; commit `a954257`): `scripts/eod.sh` menjalankan `nice -n 10 timeout 1200 vg edge-inference --reps 1000 --save` SETIAP EOD, sesudah `vg digest`/`vg status`/`remind-checkpoint`, sebelum ping dead-man, dilewati di mode shadow, `|| echo "edge-inference FAILED or timed out..."` (tak pernah menggagalkan/menahan EOD; halaman memakai snapshot sebelumnya). `/track-record` memasukkan `edge_inference.snapshot_stamp()` ke versi cache. Tes `test_backup_script.py::test_eod_refreshes_the_edge_inference_snapshot_last...`. VPS: cadangan `~/vg-src-before-eodinference/` (eod.sh, app.py, edge_inference.py), ff `8cdbc60 -> a954257`, `bash -n` + 18 tes lulus, `vg-web` restart -> active, healthz 200. EOD pertama yang menjalankannya: Jum 13 Nov 19:15 — CEK di `eod.log` baris "-- edge inference snapshot" dan `analysis_snapshot.computed_at` (harapan ±2 mnt, tanpa "FAILED"). Rollback: salin balik cadangan + `git reset --hard 8cdbc60` + `sudo systemctl restart vg-web`. (Catatan: `tests/test_task_scripts.py` gagal bila dijalankan dari /mnt/c di WSL, lulus di clone WSL asli = lingkungan, bukan kode.)
- BELUM / KEPUTUSAN USER: (a) [selesai, lihat butir di atas]; (b) cacat kecil: drawdown pasar 0% tampil "+0.0%"; (c) bersihkan salinan lama di WSL (snapshot `edge_inference_v1` WSL basi); (d) rollback deploy bila perlu: salin balik `~/vg-src-before-edgeaudit/` ke `~/vektor-gauss/src` + `git reset --hard 3017536`, `sudo systemctl restart vg-web` (snapshot di DB tak perlu dihapus; halaman lama mengabaikannya); (e) langkah berikutnya bila diminta: biaya yang diukur (bukan asumsi), uji kapasitas, tunggu uji maju (FORWARD-REGISTER: evaluasi pertama ±12 Feb 2027). K7 00:10 Jum tetap berjalan seperti biasa (deploy selesai 23:10).

### ▶ HALAMAN BARU ALA SECTORS.APP + PERBAIKAN TAMPILAN — 12 Nov malam (rencana: ~/.claude/plans/saya-ingin-tambahan-informasi-fancy-planet.md)
- SUDAH di GitHub+VPS: `b40b951` (CSS form filter seragam) dan `463718a` (grafik /rotation terbaca). TEMUAN SETELAHNYA (belum di VPS): (1) `b40b951` memberi `outline:none` pada fokus form = melanggar tes a11y -> dihapus di kerja tak ter-commit; (2) route `/rotation` masih `tail="8"` sehingga default ekor 5 tak berlaku -> dipakai `rotmod.TAIL_DEFAULT`; (3) tes rotasi menjaga markup lama -> diperbarui.
- Kerja TAK TER-COMMIT di Windows (3 halaman baru, tes 1513+ lulus di WSL via salinan /tmp/vgtest): `/calendar` (`web/tradingcal.py`, nama libur 2026 dari ingatan SKB 3 Menteri — TANGGAL dari `tradeflow.NON_TRADING_DAYS`), `/indices` (`web/indices.py` + `charts.index_line`, 57 indeks dikelompokkan, indeks berhenti dipisah, TANPA konstituen), `/market` (`web/market.py`, pakai movers + 4 feed; TANPA IPO). Tes: `tests/test_web_{tradingcal,indices,market}.py`; ARCHITECTURE.md + wiring diperbarui.
- BELUM: `/groups` (tak ada sumber gratis resmi; butuh daftar kurasi dari user — jangan dikarang); kalender 2027 (tunggu pengumuman BEI, jangan menebak); commit/push/deploy ke Helipod (izin user; hindari jendela EOD 19:15-±21:30).

## 2026-11-12 (Kamis)

### ✅ PEMERIKSAAN PASCA-CUTOVER — EOD LIVE PERTAMA DI HELIPOD LULUS — 12 Nov ±21:55
- EOD cron 19:15:01 -> `----- done` 19:41:37 (26 mnt 36 dtk), 0 `!!`/FAILED/Traceback; relay PC `tunnel up` 19:00:02 (relay.log) dan `eod.log` tanpa "relay ... DOWN"; `run_log` 12 Nov = 373 ok + 1 `no_data` (halts, wajar), tak ada blocked/error.
  Memori tersedia ±2,5 GB, 0 OOM (dmesg + journal), `vg-web` aktif, https://vektorgauss.biz.id/healthz 200, `max(price_bars.session_date)` = 2026-11-12. Digest Telegram terkirim (2 pesan). BL-01 terverifikasi (2.430 baris `2026-11-12.1`).
- K7 per 21:48: 90%, 78 dari 805 hari tersisa (~11.149 panggilan); jalan di VPS 00:10 Jum, cek 00:41 terjadwal (CronCreate sesi Claude, hanya hidup selama sesi).
- Perubahan sesudah EOD (semua sudah dicatat di entri di atas): PR #6 merge + deploy, perbaikan 64 pasangan broker + opsi A (sinyal 49 pasangan dihitung ulang). AGENDA-VPS.md butir 1-3 dicentang, butir 4 menunggu K7.

### ✅ OPSI A SELESAI — sinyal broker dihitung ulang untuk pasangan yang diperbaiki — 12 Nov ±22:30 (izin user "pilih opsi A"; DB produksi Helipod DIUBAH)
- BUKAN `vg compute --date`: `compute_day` menghitung ulang SEMUA saham sesi dgn mesin sekarang dan hanya menghapus tag ber-`ret_h5 IS NULL` -> tag Okt (sudah resolved) yg salah tak akan terhapus. Dipakai skrip sekali-pakai `recompute_pairs.py` (tidak di repo): logika per-ticker disalin dari `engine.compute_day` (helper yg sama), HANYA utk 49 pasangan (16 Okt 29, 20 Okt 11, 22 Okt 9; 25 Sep dilewati krn feed masih menyajikan salinan), dan hanya merekonsiliasi tag bergantung-broker
  (`BROKER-*`, `BROKER2-*`, `BANDAR-*`, `FOREIGN-INST*`, `AKUM-NETRAL-WASH`, `DOM-RETAIL`, `TIKET-BESAR-*`). Dry-run dulu: selisih tag NON-broker = tidak ada (tak ada drift mesin).
- HASIL: `signal_components` 49 baris ditulis ulang (bkr_*/bpi dari data benar; kolom lain ikut nilai mesin sekarang), **21 tag salah DIHAPUS, 62 tag baru DITAMBAH** (signal_log pasangan Okt 150 -> 191), tag baru + outcome v1/v2 diisi (`backfill-outcomes` 68, `backfill-outcomes2` 62), `flag-signals` dibangun ulang: flag `broker_copy` **70 -> 7** (sisa = semua 25 Sep: GRPH NAYZ PRDA REAL, cacat sisi feed, tetap ditandai). Sinyal di luar pasangan tak tersentuh (16 Okt total 1.685 baris).
- Efek sampingan: `signal_snapshot` mendapat baris tag baru utk tanggal Okt dgn `ruleset_version` 2026-11-12.1 (insert-only seperti `compute_day`); snapshot lama utk pasangan ini = 0 baris. Statistik edge in-sample Okt berubah sedikit; sesi Okt BUKAN uji maju (beku sejak 9 Nov).
- CADANGAN (DB `vektorgauss`): `signal_components_fix_bak_20261112` (49), `signal_log_fix_bak_20261112` (150), `signal_snapshot_fix_bak_20261112` (0), plus `broker_flows_fix_bak_20261112` / `broker_flows_fix_pairs_20261112` dari perbaikan data. Hapus semua setelah user menerima hasilnya. Rollback sinyal: hapus baris pasangan di signal_log lalu `INSERT ... SELECT` dari cadangan, kembalikan components, `vg flag-signals`.

### 🔧 PERBAIKAN 52 "SALINAN" BROKER — 12 Nov ±21:50 (izin user "lanjut no. 4"; DB produksi Helipod DIUBAH)
- Cakupan: 64 pasangan (ticker, sesi) = 52 jendela audit + 8 tambahan 15 Okt (pasangan sebelumnya di luar jendela 45 hari, diambil 16 Okt pagi, pola sama) + 4 dari 25 Sep. SMMA 2024-11-25 & BINA 2025-08-07 (1-2 broker, kebetulan wajar) TIDAK disentuh.
  Alur per pasangan: ambil dari arjum historis (`use_date=True`, penjaga STALE_PREFIX aktif) -> HANYA bila jawaban hari benar + ada baris, hapus baris lama + simpan baru (`collect._collect_broker`, arsip mentah ikut) -> verifikasi hash. Kuota arjum 1.607 -> 1.542 (65 panggilan).
- HASIL: **49 diperbaiki** (data asli, hash beda), **11 `no_data`** = 11 saham 15 Okt (AIMS CSMI EDGE MDRN MENN META PTMR SMLE WIKA WSBP WSKT) volume 0 hari itu -> baris lama (20/saham) = baris HANTU salinan hari lama; 211 baris DIHAPUS (tak ada sinyal bertumpu), **4 `same_as_before`** = GRPH NAYZ PRDA REAL 25 Sep: feed MASIH mengembalikan data identik dgn 24 Sep (cacat sisi feed, tak bisa diperbaiki; tetap ditandai).
  `vg audit-data` jendela 30 hari: salinan 52 -> **0** (9.465 stock-day).
- CADANGAN: tabel `broker_flows_fix_bak_20261112` (1.169 baris lama, 64 pasangan) + `broker_flows_fix_pairs_20261112` di DB `vektorgauss` Helipod. Rollback satu pasangan: `INSERT INTO broker_flows SELECT * FROM broker_flows_fix_bak_20261112 WHERE ...` setelah hapus baris barunya. Hapus tabel cadangan setelah perbaikan diterima. Skrip sekali-pakai: `fix_copies.py` (tidak di repo).
- ⚠ **MASALAH TERBUKA (butuh keputusan user, jatuh tempo sebelum EOD Jum 19:15):** 49 sinyal berlabel broker (`BROKER-*`, `FOREIGN-INST`, `BANDAR-CANDIDATE`) pada pasangan ini (16 Okt 26, 20 Okt 11, 22 Okt 8, 25 Sep 4) dihitung dari data SALAH dan kini ditandai `broker_copy` (70 flag total). `flags.rebuild()` (`flag_signals` di EOD) = TRUNCATE + hitung ulang dari `broker_flows` SEKARANG -> 45 flag (yg datanya diperbaiki) HILANG besok malam, sinyal lama tetap salah tapi tampak bersih dan masuk statistik edge in-sample. 4 sinyal 25 Sep tetap terflag.
  Opsi: (A) hitung ulang `vg compute --date` untuk 16/20/22 Okt (rekomendasi, idealnya diuji dulu di DB bayangan `vektorgauss_shadow` dan dibandingkan sebelum ke produksi; efek samping: ulang semua saham di sesi itu dgn mesin sekarang, mis. ATR BL-14); (B) penanda tahan-lama utk 45 pasangan (mis. flag dari tabel `broker_flows_fix_pairs_20261112`); (C) biarkan flag hilang (tidak disarankan). Sesi Okt = in-sample, bukan uji maju (beku sejak 9 Nov).

### ✅ `market_breadth`/`market_breadth2`/`ret2_daily` berhenti 29 Okt = WAJAR (desain), bukan lubang — 12 Nov ±21:30 (hanya baca)
- `outcomes2.py` `_RETURNS`: `WHERE t0.rn + 10 <= max(rn)` -> baris baru masuk `ret2_daily`/`market_breadth2` bila sesi t+10 SUDAH ada; v1 `engine/__init__.py:1359`: `_refresh_market_breadth(cur, cal[-1 - max(_FWD_HORIZONS)])` (cutoff 10 sesi). 29 Okt tepat 10 sesi bursa sebelum 12 Nov (DB: `sessions_before_latest` = 10); semua 3 tabel + `signal_log.ret2_h1/h5` max = 2026-10-29, `ret2_h10` terisi 2.400.829 baris.
- Akibat: return maju (termasuk h1/h5) baru tampil setelah t+10 sesi, jadi sinyal 10 sesi terakhir belum punya return di mana pun. Sesi uji maju 9-11 Nov baru terbaca ±23-25 Nov (perkiraan, bila tak ada libur). Tak ada tindakan; jangan diperbaiki.

### 🛠 PERBAIKAN `broker_partial` (opsi b) — 12 Nov ±22:00, cabang `broker-check-postcollect` = PR #6 (MERGED + DEPLOYED 12 Nov)
- **PR #6** https://github.com/jaringan-dev/vektor-gauss-idx/pull/6 (cabang `broker-check-postcollect`, commit `3498dcb`) dibuka 12 Nov ±22:15. **CI hijau**: job `test` lulus 26 dtk; status `CLEAN`/`MERGEABLE`, masih OPEN. BELUM di-merge (pengaman menolak merge tanpa review; user yang menggabungkan) dan BELUM di-deploy ke Helipod (butuh izin; jendela aman Jum 16:20-18:55). `base.html` yg memerahkan `test_web_a11y` lokal tidak ikut cabang.
- **PR #6 DI-MERGE + DI-DEPLOY — 12 Nov ±21:05** (atas perintah user "merge PR 6 lalu deploy ke Helipod"): merge rebase = `main` `07f6af2`. Deploy ke Helipod (EOD 19:15 sudah selesai, tak ada proses jalan): `src/vg/quality.py`, `src/vg/__main__.py`, `scripts/eod.sh`, `tests/test_quality.py`
  (hash VPS sebelumnya identik dgn main pra-PR -> tak ada perubahan lain tertimpa; cadangan lama di `~/vg-src-before-pr6/`). `bash -n` + `py_compile` ok; 12 tes `test_quality.py` lulus di VPS; `vg quality-gate --broker --no-alert` nyata = "Cek broker 2026-11-12: lolos (340 dari 340 saham universe tersimpan)";
  `vg-web` tidak di-restart (tak perlu), active + healthz 200. Clone WSL di `main` tapi masih `c46ca4f` (tertinggal dari origin/main `07f6af2`): `git pull --ff-only` ditolak karena CHECKPOINT.md + base.html lokal belum di-commit; commit dulu (rencana 21:53) lalu pull.
  VERIFIKASI BESOK: EOD Jum 19:15 -> `eod.log` TANPA "broker 0 saham", ada baris "Cek broker ... lolos", `run_log` fase `quality_gate_broker` terisi.
- Gerbang pra-compute TIDAK lagi menilai broker (`Facts.broker_counts` + query dihapus dari `quality.py`). Baru: `quality.evaluate_broker(day, universe, stored)` + `vg quality-gate --broker`, dipanggil di `eod.sh` SESUDAH `feed vg collect-broker-summary --full` (`feed vg quality-gate --broker || true` -> dilewati di mode shadow).
  Membandingkan baris tersimpan dgn universe yg dipilih kolektor malam itu (`plan_broker_full`), bukan median hari lalu. WARN saja (`broker_missing` bila 0, `broker_partial` bila < 90%), tak pernah exit 1; tulis run_log fase `quality_gate_broker`; Telegram hanya bila ada temuan (`--no-alert` utk mematikan).
- Uji: 5 tes baru/diubah di `tests/test_quality.py`; suite penuh WSL 1490 lulus, 1 gagal = `test_web_a11y::test_the_page_never_disables_zoom_or_removes_the_focus_outline` (BUKAN dari perubahan ini: `src/vg/web/templates/base.html` sudah termodifikasi di worktree sebelum sesi ini, +21 baris, berisi `outline:none`). CLI diuji di DB WSL: "Cek broker 2026-11-11: lolos (343 dari 343)". Di Helipod 12 Nov: universe 340, tersimpan 340 -> akan lolos.
- Deploy ke Helipod (file: src/vg/quality.py, src/vg/__main__.py, scripts/eod.sh; tanpa restart vg-web) di jendela aman (Jum 16:20-18:55). Hasil terlihat di EOD Jum 19:15: log tak lagi memuat "broker 0 saham", run_log punya fase `quality_gate_broker`.

### 🔎 PENYUSUTAN UNIVERSE `broker_flows` + `[WARN] broker_partial` — 12 Nov ±21:30 (hanya baca; kode/DB tidak diubah)
- **Penyusutan 410 -> 343 saham/hari = aturan universe bekerja, mengikuti turunnya likuiditas pasar, BUKAN kegagalan fetch.** Universe = watchlist + holdings + "sticky liquid" (`collect.sticky_liquid`: bertransaksi hari itu DAN pernah > Rp5 M pada salah satu sesi jendela lookback) + radar.
  Cek (jendela 30 hari sbg pendekatan; belum dibaca konstanta lookback sebenarnya, `collect.py:1225`): saham nilai > Rp5 M per hari 190 (awal Okt) -> 127-152 (Nov); total nilai transaksi pasar 9-11 T -> 7,8-8,1 T (6-11 Nov); hitungan sticky 436 -> 336; `broker_flows` 343 ~ sticky 336 + ±7 watchlist/radar. Tiap hari 0 gagal fetch (`collect_broker` ok, errors 0).
  Dampak: saham yg likuiditasnya turun keluar dari riwayat broker top-20 (lubang utk ukuran multi-hari); `broker_flows_full` (semua broker, 343-367/hari sejak 6 Nov) tidak punya masalah ini.
  Catatan: 5-9 Okt `broker_flows` 241-255 saham (resep lama sebelum cakupan penuh 16 Okt), 12-22 Okt >400 (backfill) -> bukan tren sama.
- **`[WARN] broker_partial` = FALSE POSITIVE STRUKTURAL (tiap malam sejak 2 Nov).** `vg quality-gate` di `eod.sh` jalan SEBELUM `collect-broker-summary --full`, jadi hitungan broker hari itu selalu 0 saat dicek vs baseline ≈ 260-285 (run_log: "broker 0 saham vs normal ≈ N" tiap 2-12 Nov; 30 Okt = 196 karena dijalankan ulang). Peringatan tak mengandung informasi dan akan menutupi kegagalan broker sungguhan.
  Usul perbaikan (BELUM dikerjakan, butuh izin): (a) hapus `broker_partial` dari gerbang pra-compute, atau (b) pindahkan ke cek pasca-koleksi (setelah `collect-broker-summary --full`) dgn ambang vs jumlah universe terpilih, bukan baseline hari lalu. Kode: `src/vg/quality.py:66-70`, urutan di `scripts/eod.sh` (quality-gate sebelum baris `collect-broker-summary --full`).

### 🔎 TEMUAN KELENGKAPAN DATA — 12 Nov ±21:00 (atas permintaan user; hanya baca, DB tidak diubah)
- **18 saham hilang dari `price_bars` (963 -> 945 per 10 Nov) = DELISTING PAKSA BEI efektif 10 Nov 2026, BUKAN lubang data.** Jumlah 18 cocok dgn pengumuman BEI (7 pailit + 11 disuspensi > 50 bulan; buyback 11 Mei-9 Nov): bisnis.com, katadata, kontan, bareksa.
  Daftar di DB: COWL DUCK ENVY GOLL LCGP LMAS MABA MTRA PLAS SBAT SKYB SRIL SUGI TDPM TELE TOYS TRIL UNIT. Semua volume 0 sejak 442-1651 hari (5 tak pernah diperdagangkan sejak 2020), harga beku, `listing_board` Pemantauan Khusus/Pengembangan.
  Dampak: 0 -- tak ada di `signal_log` / `broker_flows_full` sejak 10 Nov; riwayat bar tetap tersimpan; `tickers.last_seen` = 2026-11-09. Belum diverifikasi: keanggotaan tiap kode di daftar resmi BEI (hanya jumlah + SRIL/TELE/DUCK/SUGI yg terkonfirmasi lewat judul berita).
  Catatan: `trading_halts` PLAS (6 & 9 Nov) = pencabutan penghentian di Pasar Negosiasi saja. Universe harian kini 945 (832 bertransaksi).
- **52 "salinan persis" tabel broker = sisa bug lama, bukan masalah baru.** Semua pada sesi 15/16/20/22 Okt (3+29+11+9): feed mengembalikan hari terakhir yg sudah terbit lalu disimpan di bawah tanggal baru. Penjaga `STALE_PREFIX` di `sources/vektorgauss.py` (3 Nov) menolak itu; tidak ada salinan sejak 23 Okt.
  Sinyal terkait sudah ditandai `broker_copy` (70) dan dikecualikan. Baris salah MASIH di `broker_flows` -> audit-data tetap ✖ sampai jendela 30 hari lewat (±21 Nov). Opsi (belum dikerjakan, butuh izin): ambil ulang 52 stock-day dari arjum historis (±52 panggilan) setelah cadangkan baris lama, atau biarkan.
- **Kelengkapan umum (90 hari)**: hanya 17 Agu + 25 Agu absen di `price_bars` (libur bursa). Indeks 46/hari; `broker_flows_full` 343-367 saham/hari; `trade_flow_1m`/`trade_lots_daily` terisi sejak 6 Nov; run_log 4 hari = semua ok (kecuali `trading_halts` no_data wajar, `restore_check` skipped karena disk C:).
- **Belum dijelaskan / tindak lanjut**: (a) `broker_flows` (top-20) menyusut pelan 410 -> 343 saham/hari sejak 29 Okt + `[WARN] broker_partial` di gerbang kualitas -- belum ditelusuri; (b) `market_breadth`/`market_breadth2`/`ret2_daily` berhenti 29 Okt (dugaan wajar: menunggu horizon 10 hari terselesaikan; belum diverifikasi di kode); (c) `margin_securities` yatim (tak ada penulis di kode, terakhir 24 Sep, BL-17) dan `pattern_events` kosong.

### ✅ CEK LIVE EOD 19:15 DI HELIPOD — 12 Nov ±20:30 (atas permintaan user; hanya baca, tidak ada perubahan)
- EOD cron `ubuntu` mulai 19:15, selesai 19:41:37 (~26 mnt), 0 error/traceback di `~/eod.log`. Backfill harga 945 saham, broker 343 saham, compute 4 hari semua `ok`; Telegram terkirim (2 pesan, "All systems normal", K7 90% / 78 hari / ~0,7 malam).
- **BL-01 TERVERIFIKASI**: `signal_snapshot` sesi 12 Nov = 2.430 baris semuanya `ruleset_version=2026-11-12.1`, hash `e8eecae4fae9a016…` (sama dgn PR #2), captured_at 19:37. Sesi 11 Nov: 1 baris bertanda (tertulis ulang), 2.394 tidak (dihitung sebelum BL-01 aktif). Sesi 9-10 Nov tidak bertanda. Bukti pembekuan lengkap baru mulai 12 Nov -> catat di FORWARD-REGISTER.md.
- Peringatan di log (belum diselidiki): gerbang kualitas `[WARN] broker_partial: broker 0 saham vs normal ≈ 285` (kemungkinan dievaluasi sebelum harvest broker, yang lalu menyimpan 343); harvest BBRI parsial 400/522 halaman (cap 400).
- Server: vg-web aktif, healthz 200, RAM tersedia 2,5 GB, 0 OOM kernel hari ini, load ~0. Backup terakhir backup-2026-11-10 (jatuh tempo 16 Nov).
- Aneh: `CHECKPOINT.md` + `tests/` di VPS berubah 19:49-20:07 bukan oleh sesi ini (ada proses/sesi lain menulis ke VPS?). Perlu dicek.
- Berikutnya: K7 00:10 Jum, recorder 08:55 Jum (pengisian pertama `trade_tape`; cek tampilan /running-trade), status 08:00.

### ✅ DEPLOY PR #4 + #5 KE HELIPOD + SINKRON REPO — 12 Nov ±11:00-11:20 (atas permintaan user)
- PR #4 (file ops: crontab, remind.sh, AGENDA) sudah identik di VPS; tidak ada yang dikirim. PR #5 (`trade_tape`, daftar transaksi live `/running-trade`): kirim tradeflow.py, web/app.py, web/tape.py (baru),
  running_trade.html, db/schema.sql, ARCHITECTURE.md + 4 tes; cadangan lama di `~/vg-src-before-pr5/`; `vg init-db` membuat `trade_tape` (0 baris); 144 tes terkait lulus di VPS; `vg-web` di-restart (healthz 200,
  /running-trade, /api/running-trade/tape, /screener, /health 200; /stalker 14 dtk cache dingin; 0 error di log). Login dashboard: user `vg`.
- Recorder TIDAK di-restart (sedang jalan, kode lama, selesai ±16:05): `trade_tape` mulai terisi Jumat 13 Nov 08:55. Tampilan halaman saat tape kosong belum diperiksa.
- Repo VPS `~/vektor-gauss` di-`git reset --hard origin/main` (tertinggal 32 commit; selisih hanya dokumen + komentar eod.sh + sync_replica.sh lama); file tak terlacak (.env, .env.shadow, backup.log) utuh.
  Clone WSL juga di-reset ke main (3 file lokal identik dengan main). Semua salinan = `6dabb11` (+ commit catatan ini). Efek samping: ruleset BL-01 + 2 kolom snapshot kini aktif di VPS; BELUM diverifikasi
  bahwa `compute` mencatat id aturan -> cek setelah EOD 19:15.
- Berikutnya: EOD live 19:15 (PC harus menyala 19:00-22:30), cek 21:37 (hasil EOD, ruleset id di compute, OOM/error vg-web), K7 00:10.

### ✅ CUTOVER KE HELIPOD SELESAI — 12 Nov 2026 ±04:05 (user: "lanjut cutover sekarang", dipercepat dari jadwal malam)
- Urutan yang terjadi: 03:07 Disable 4 Task PC (EOD, Status, DeepBackfill, TradeRecorder; Relay TETAP Ready) -> 03:08-03:58 sync final PC->Helipod
  (sync_replica.sh, 3014 dtk: kode + data/ + DB; vg-web di-restart) -> 11 tabel utama IDENTIK (broker_levels 13.328.814, price_bars 1.401.461, signal_log 2.432.348,
  run_log 334.428, raw_artifacts 321.893, dst) -> VG_REPLICA_SSH di .env PC DIKOMENTARI -> `provision_vps.sh --cron prod` (cron produksi di Helipod).
- SEKARANG MASTER = Helipod (ubuntu@43.173.51.206, ~/vektor-gauss). Cron VPS: EOD 19:15 harian, status 08:00, recorder 08:55 Sen-Jum, K7 00:10. PC hanya relay IDX
  (Task VektorGauss-Relay Sen-Jum 19:00-22:30; PC HARUS menyala) + standby. Dashboard https://vektorgauss.biz.id (Basic auth, user `vg`).
- ROLLBACK: (1) `crontab -r` di VPS (hentikan recorder VPS dulu: `pkill -f "vg record-trades"`), (2) Enable-ScheduledTask VektorGauss-EOD/-Status/-DeepBackfill/-TradeRecorder,
  (3) buka komentar VG_REPLICA_SSH di .env PC HANYA bila PC kembali jadi master. JANGAN jalankan dua EOD/recorder bersamaan (kuota + 1 koneksi websocket per akun).
- MASIH TERBUKA: user menjalankan `! ssh -t -i ~/.ssh/helipod_ed25519 ubuntu@43.173.51.206 gh auth login` (akun jaringan-dev) agar backup GitHub jalan (jatuh tempo ±16 Nov);
  simpan salinan backup.key di luar PC/VPS; perpanjang sewa Helipod sebelum 9 Des (saldo dompet Rp 0); backup Helipod bonus s/d 12 Des;
  bersihkan C: PC setelah stabil (actions-runner 2,1 GB, dump lama) atas persetujuan; commit + push perubahan kode (belum di-commit); tambah libur bursa 2027.
- PELAJARAN cutover: setelah pg_restore DB TANPA statistik planner -> /stalker 1738 dtk; `vacuumdb --analyze-only -d vektorgauss -j 2` (9 dtk) -> 4,6 dtk. Sudah dijalankan di Helipod 04:33;
  sync_replica.sh kini menjalankan ANALYZE sebelum swap (clone WSL + Windows). DB `vektorgauss_shadow` di Helipod (±6 GB) dibiarkan sampai EOD live stabil, lalu `dropdb` (aman).
- K7 per 04:31: 90% (78 dari 805 hari, ~11,1 rb panggilan, ~0,7 malam) -> selesai di VPS malam ini 00:10 Jum.
- 12 Nov 07:20 `gh auth login` di VPS SELESAI (akun jaringan-dev; token di ~/.config/gh/hosts.yml, scope gist/read:org/repo/workflow karena izin GitHub CLI lama ikut terbawa).
  BUG dicegah: state backup (~/.local/state/vg: backup_last_ok + backup_artifacts.manifest 223.105 baris, path relatif) ada di PC, bukan di repo; VPS kosong = backup dianggap jatuh tempo
  dan status.sh 08:00 akan mengunggah ulang semua arsip mentah (±4,3 GB). Sudah disalin dari PC ke VPS (backup.sh --if-due -> 'not due 2 d < 6 d'). Backup berikutnya jatuh tempo 16 Nov
  (dump baru + file arsip baru saja). Rollback ke PC: state PC masih ada di /home/vg/.local/state/vg.
- 12 Nov 07:25-07:30 OPTIMASI/UPGRADE Helipod: `apt-get dist-upgrade` 217 paket (0 dihapus; kernel 6.8.0-138 -> 6.8.0-149, libc6, systemd, openssl, openssh, sudo) selesai 2 mnt,
  reboot terkontrol sebelum status 08:00 (±50 dtk): semua layanan aktif, 0 gagal, DB utuh, situs publik 200. Juga: cache apt dibersihkan (223 MB -> 40 KB), journald dibatasi 200 MB
  (/etc/systemd/journald.conf.d/99-vg.conf), NTP sinkron (chrony). Unattended-upgrades aktif (keamanan, TANPA reboot otomatis): kernel/libc baru = reboot MANUAL di jendela aman
  (16:10-18:55 atau 22:30-00:05, bukan saat recorder 08:55-16:05 / EOD 19:15+ / K7 00:10+). Kernel lama 6.8.0-138 masih terpasang sebagai cadangan boot.
- 12 Nov siang AUDIT M0 dikerjakan di cabang `m0` (commit d800860) = **PR #1** https://github.com/jaringan-dev/vektor-gauss-idx/pull/1 — BELUM di-merge (pengaman menolak merge tanpa review; user yang menggabungkan):
  BL-02 CI merah sejak 11be21c = `tests/test_web_holders.py` impor `vg.web.app` (butuh fastapi, ekstra `web`) tanpa guard -> importorskip; CI GitHub di PR #1 HIJAU (replika CI venv bersih
  `.[dev]` tanpa Postgres: 994 lulus/19 dilewati/0 gagal; suite penuh 1424 lulus). BL-03 digest tanpa trade call (digest_trade_calls default False + usang; tes AST). BL-07 TelegramError tanpa URL/token;
  1 baris token di /home/vg/vektor-gauss/eod.log DISAMARKAN (VPS, git, data: bersih; token TIDAK diputar, D3b). BL-14 ATR melewati hari tanpa transaksi + build_plan tolak stop > 25%
  (**mengubah signal_components.atr14 saham jarang diperdagangkan sejak deploy**; likuid tak berubah). BL-23 VG_FORWARD_SINCE rusak = ConfigError + .env.example dilengkapi. BL-24 sudah (93086be).
  BL-06: `eod.yml` dihapus di PR #1; layanan systemd `actions.runner.jaringan-bot-vektor-gauss.vg-wsl-bogor` MASIH AKTIF di WSL + `/home/vg/actions-runner` (2,1 GB, kredensial akun mati)
  — penghapusan ditolak pengaman (destruktif); MENUNGGU izin eksplisit user.
  DEPLOY ke VPS belum: setelah PR #1 di-merge, kirim src/scripts/.env.example ke Helipod di jendela aman (Jum 16:20-18:55), restart vg-web, cek EOD berikutnya.
- 12 Nov ±10:10 AUDIT M0 DI-MERGE + DI-DEPLOY: PR #1 merge `b700003` (rebase) + `dab4e6d` + `b7e5025`; CI main hijau 3x berturut-turut (BL-02 tuntas); kode dikirim ke Helipod (src+tests; cadangan lama
  di ~/vg-src-before-m0), suite penuh di Helipod 1424 lulus (DB scratch vg_pytest, sudah dihapus), vg-web di-restart, `vg digest --dry-run` nyata = 0 kata saran. Uji ATR di DB bayangan: 812/832 sama, 18 turun,
  2 jadi NULL. KOREKSI BL-14: baris tanpa transaksi IDX = high=low=open=0 (3.893 baris 1 Okt-11 Nov) -> ATR lama terlalu TINGGI utk saham jarang (DUTI 1476 -> 129), bukan terlalu rendah.
  KECELAKAAN: tes `test_unconfigured_sender...` (buatan saya) memakai token nyata dari .env VPS lewat fallback CONFIG dan MENGIRIM pesan "x" ke Telegram user (1-2 pesan, 12 Nov ±09:20); diperbaiki (dab4e6d).
  TEMUAN: `/stalker` ±200 dtk saat cache dingin di VPS 4 GB (agenda butir 32). BL-06 runner PC belum dihapus (menunggu izin). Clone WSL = main b7e5025 + dokumen lokal (CHECKPOINT, AGENDA, crontab, remind.sh) utk commit 21:53.
- 12 Nov ±10:45 /stalker + BL-01: (A) /stalker 200 dtk = subquery berkorelasi `SELECT max(broker_name) FROM broker_levels WHERE broker_code = f.broker_code` (99 pindai penuh 2,6 GB; satu pindai penuh 3 dtk);
  perbaikan = 1 agregat + join (±8 dtk, 99 kode + nama IDENTIK) di `main` bde0b4a, tes `tests/test_web_stalker_sql.py`; BELUM di-deploy (izin deploy diperlukan; file: src/vg/web/stalker.py, restart vg-web).
  (B) BL-01 = PR #2 (cabang bl01, commit 206b96e, CI hijau 3.12; BELUM merge/deploy): ruleset.py (RULESET_VERSION 2026-11-12.1, sidik jari e8eecae4fae9a016...), kolom snapshot ruleset_version/ruleset_hash
  (ALTER di schema.sql, diterapkan `vg init-db`), tes pembekuan, FORWARD-REGISTER.md (draf blok bootstrap). Merge/deploy PR #2 menunggu user.
- 12 Nov ±11:00 DEPLOY /stalker + MERGE BL-01 (atas izin eksplisit user "merge PR #2 dan deploy stalker"): `main` = b8145f3 (PR #2 rebase-merge). Hanya `src/vg/web/stalker.py` + tes dikirim ke Helipod
  (cadangan ~/vg-src-before-m0/stalker.py.before-fix), vg-web di-restart: /stalker 11,8 dtk cold (>200 dtk sebelumnya), 2 ms cached, 99 opsi broker; halaman lain 200, 0 OOM.
  BL-01 BELUM di-deploy ke VPS (ruleset.py + 2 kolom snapshot): deploy = kirim src/vg/ruleset.py, src/vg/engine/__init__.py, db/schema.sql lalu `vg init-db` (otomatis di awal EOD); minta izin deploy lagi.
- Pemeriksaan terjadwal (CronCreate, hanya hidup selama sesi Claude): Kam 09:13 (status+recorder), Kam 21:37 (EOD live pertama), Jum 00:41 (K7), Jum 09:13, Jum 21:37.

### ▶ CUTOVER DIJADWALKAN MALAM INI (Kam 12 Nov, ±20:23) — keputusan user "Cutover malam ini saja"
Disiapkan 12 Nov siang: Telegram + 2 healthcheck + backup.key (hash 9ce7bfddda62 sama di PC dan VPS) sudah di .env/VPS; cron shadow aktif sampai cutover.
URUTAN (kalau sesi Claude mati, jalankan manual): (0) tunggu EOD PC 19:15 + sync replika selesai (eod.log: 'done' + 'replica: done in'); (1) shadow VPS 19:25 selesai, lalu
`bash scripts/compare_shadow.sh 5` di WSL — boleh beda hanya filing setelah 19:15; (2) Disable-ScheduledTask VektorGauss-EOD/-Status/-DeepBackfill/-TradeRecorder (Relay TETAP);
komentari VG_REPLICA_SSH di .env PC; `bash scripts/provision_vps.sh ubuntu@43.173.51.206 -i ~/.ssh/helipod_ed25519 --cron prod`; (3) cek crontab VPS, vg-web, https healthz, jumlah price_bars sama;
(4) user: `! ssh -t -i ~/.ssh/helipod_ed25519 ubuntu@43.173.51.206 gh auth login`. ROLLBACK: Enable-ScheduledTask x4, buka komentar VG_REPLICA_SSH, `crontab -r` di VPS (hentikan recorder VPS dulu).
Pemeriksaan lanjutan: K7 di VPS 00:41, status 08:00 + recorder 08:55 (cek 09:13), EOD live pertama Jum 19:15 (cek 21:37).

### ▶ MIGRASI TOTAL PC → HELIPOD (dimulai 12 Nov 02:00; rencana: ~/.claude/plans/rencanakan-migrasi-total-dari-ancient-grove.md di Windows)
- [x] Fase 0 akses: key login ~/.ssh/helipod_ed25519 (Windows) + key relay vg_relay_ed25519 (restrict,permitlisten=127.0.0.1:1080) terpasang
      di ubuntu@43.173.51.206; host key dipin (SHA256:KjLjscEPAl/vr0IF4bB3nDXVcl+znvVhbV1CFIwEG+w). Key lama vg_helipod (WSL) tetap dipakai sync_replica.sh.
- [x] Fase 1 kode (clone WSL sudah memuat; BELUM di-commit/push): __main__.py:73 (%%), eod.sh (VG_EOD_MODE=shadow, VG_ENV_FILE, precheck relay),
      sync_replica.sh --db, compare_shadow.sh, provision_vps.sh, deploy/vps/{crontab,crontab.shadow,README.md}, tes baru
      test_eod_script_skips_every_feed_step_in_shadow_mode. 1416 tes lolos (Python 3.14 + PG18 di Biznet).
- [x] Fase 2 provision Helipod: swap 4 GB, PG tuning, ufw, fail2ban, SSH key-only + tanpa root, auto-update; .env + VG_HOST_DRIVE=/; .env.shadow
      (feed key + Telegram dikosongkan). Backup Helipod 30 GB bonus gratis s/d 12 Des (Rp 0; perpanjangan mati). Snapshot tidak tersedia utk paket ini.
- [x] Fase 3 (sebagian): DB Helipod = replika 11 Nov (1.401.461 price_bars) + data/ 3,9 GB; DB bayangan vektorgauss_shadow dibuat (createdb -T).
      SEED PENUH TERAKHIR dilakukan saat cutover (`sync_replica.sh`, lalu `--db` bila perlu).
- [x] Fase 4 (mulai): shadow pertama 02:40 (data nyata, lewat relay): 7m36s, 0 error, 0 OOM, mem ±1,2 GB; vs master identik kecuali 1 filing
      20:55 (setelah EOD master). Cron shadow 19:25 Sen-Jum terpasang. Relay Task diarahkan ke Helipod (relay.conf host=43.173.51.206 user=ubuntu).
- K7 dihentikan 02:2x atas persetujuan user (WSL macet: RAM host sisa 0,5 GB). K7 tersisa ±58% (335 dari 805 hari, ~48,5 rb panggilan, ~3,2 malam);
  dijalankan lagi di VPS saat cutover (harus selesai sebelum ±6 Des). Kuota arjum 12 Nov sisa ±3,9 rb saat dicek 02:50.
- BELUM (cutover, butuh user): `gh auth login` di VPS (akun jaringan-dev, ! gh auth login), salin Telegram + ~/.config/vg/backup.key ke VPS
  (via scp dari WSL, bukan lewat chat) + simpan salinan kunci backup di luar PC, matikan 4 Task PC, `provision_vps.sh --cron prod`, `sync_replica.sh` akhir,
  kosongkan VG_REPLICA_SSH di PC, pantau recorder 08:55 dan EOD pertama. Usul: cutover Jum 13 Nov malam setelah EOD PC, agar Sab-Min jadi buffer.
- Daftar libur bursa 2027 di src/vg/tradeflow.py perlu ditambah sebelum Jan 2027 (atau VG_EXTRA_NON_TRADING_DAYS).
- Saldo dompet Helipod Rp 0; sewa VPS habis 9 Des: top up/perpanjang sebelum 5 Des.

### ▶ RELAY RUMAH → VPS (hybrid) AKTIF — uji VPS Biznet 139.190.100.191 (login vektorgauss@, key vektorgauss.pem di PC ~/.ssh)
- Hasil uji: IDX memblokir SEMUA IP VPS (Biznet AS133800 dan Helipod Tencent), curl maupun curl_cffi. arjum bisa dijangkau dari VPS.
- Relay: Task Windows VektorGauss-Relay (Sen-Jum 19:00, jendela s/d 22:30) menjalankan C:/Users/NUC 11ATKC4/vg-relay/relay.ps1
  (konfig relay.conf: host/user/key/port) = ssh -R 127.0.0.1:1080 (SOCKS terbalik) ke VPS. Key khusus ~/.ssh/vg_relay_ed25519,
  di VPS dibatasi restrict,port-forwarding,permitlisten="127.0.0.1:1080". VPS .env: VG_IDX_PROXY=socks5h://127.0.0.1:1080.
- Terbukti: 5 collector IDX (price/index/disclosure/halts/hsc) jalan di VPS lewat relay; price_bars 11 Nov + IHSG IDENTIK dgn DB PC.
- arjum dari VPS: listed_shares 945/945 = IDX; broker-summary?flow=N = nonreg_value IDX persis (8/8) -> cadangan bila PC mati.
- BUG: vg crash di Python 3.14 (Ubuntu 26.04): % tak di-escape di src/vg/__main__.py:73 (">5% + insider" -> ">5%% + insider").
  BELUM diperbaiki di repo (hanya di salinan VPS). Laporan: LAPORAN-UJI-VPS-20261112.md (clone Windows).
- BELUM: VPS belum menjalankan eod.sh sendiri (perlu restore DB dari backup / uji bayangan 3-5 hari, lihat RENCANA-MIGRASI-VPS.md);
  PC masih master (EOD 19:15 tetap jalan; JANGAN jalankan dua EOD yang menarik arjum bersamaan - kuota dibagi).
  Dashboard uji di VPS dimatikan; DB VPS vektorgauss kini hanya berisi data IDX asli 11 Nov (data sintetis dibuang).
- Perlu keputusan user: server utama Helipod (Rp118.900, habis 9 Des, Ubuntu 24.04) vs Biznet (Rp139.000+PPN, habis 11 Des).
- Hapus vektorgauss.pem dari OneDrive Desktop dan rotate key arjum setelah uji (key sempat ditempel di chat).

---

## 2026-11-10 (Selasa)

### ▶ SESI MALAM 10 Nov — rencana disetujui: `~/.claude/plans/pasted-content-id-1a1e-penambahan-label-shiny-hammock.md` (Windows)
Urutan: **P (jaga data mentah API, arahan user)** → 0a autocomplete search → 0b Top Movers + tape di `/` → A label HSC (daftar
resmi BEI `Peng-HSC-…`, 83 saham per 6 Nov; badge risiko saja) → B dokumen `ANALISIS-STOCKBIT.md`.
P temuan: BELUM arsip mentah = brokerfull (`vektorgauss_full`), done-details (tick!), freefloat LBRE, trading halts, recorder WS.
Backup terakhir 3 Nov, tak terenkripsi, repo publik, belum uji restore.
- [x] P1 arsip mentah: brokerfull (`vektorgauss_full/<ticker>/<sha>.json` + kolom `broker_flows_full.raw_sha`, sudah di DB),
      done-details (semua halaman tick → `vektorgauss_done/<ticker>/<sha>.jsonl.gz`, `unpack_pages`), trading halts
      (`idx_trading_halt/<tgl>/`), free float (`idx_lbre/` daftar harian + `idx_lbre_pdf/` tiap PDF), recorder WS (`RawTape` →
      `ws_trades/<tgl>/<tgl>-HHMMSS-pid.jsonl.gz`, sync tiap flush). Uji live 10 Nov 22:1x: BBCA 71 + TLKM 58 baris, raw_sha penuh,
      ±25 KB/respons. 1353 tes lolos. CATATAN: tes recorder sempat menulis 2 file kosong ke arsip asli → sudah dihapus + tes diperbaiki.
- [x] P2+P3+P4 (kode): `backup.sh` baru = dump terenkripsi gpg AES256 (kunci `~/.config/vg/backup.key`, dibuat otomatis; USER
      HARUS SIMPAN SALINAN di luar PC), arsip mentah INKREMENTAL (manifest `~/.local/state/vg/`, rilis `artifacts-*` tak pernah
      dihapus), `--if-due` (6 hari) dipanggil tiap pagi oleh `status.sh` + Minggu EOD, flock. `restore_check.sh` bulanan.
      Status: peringatan backup kini > 8 hari.
      ⚠ INSIDEN 10 Nov ±22:15: uji restore pertama memenuhi drive C: (vhdx WSL tumbuh di C:, sisa 0 MB) → WSL + Postgres mati.
      User mengosongkan C:; Postgres pulih normal (price_bars 1.400.516, bff 10 Nov utuh); DB scratch di-drop. Kedua skrip kini
      cek ruang kosong DRIVE HOST (`/mnt/c`), bukan `df /` di WSL: restore butuh 2×ukuran DB + 8 GB (sekarang 16 GB → DILEWATI,
      exit 3, run_log 'skipped'); backup butuh ≥ 8 GB dan men-stream lewat gpg (tanpa file plaintext sementara).
      Belum: vhdx 28 GB belum dipadatkan (butuh `wsl --shutdown` + izin user).
- [x] P5 `vg reparse [source] [--since/--until/--limit]` (`src/vg/reparse.py`, hanya baca): cek sha256 + parse ulang + bandingkan
      dengan baris ber-`raw_sha`. 10 Nov: vektorgauss 5.000 tertua + 982 (Jun 2025) + 704 (9-10 Nov) COCOK semua; full 2/2 cocok.
- [x] P6 `tests/test_raw_archive_rule.py` (tiap Source mengembalikan raw_bytes + tiap modul yang fetch API juga mengarsip),
      `tests/test_reparse.py`, ARCHITECTURE.md (aturan arsip, backup, uji restore, reparse). 1361 tes lolos. Memory feedback disimpan.
- [x] Backup terenkripsi PERTAMA SUKSES 10 Nov 23:15 (`backup.log`): rilis `backup-2026-11-10` (vg_2026-11-10.dump.gpg 1,01 GB) +
      `artifacts-2026-11-10` (223.105 file, 528 MB .gpg). Hanya .gpg yang terunggah (dicek). Uji restore DILEWATI (C: 15 GB < 20 GB).
      Run pertama gagal (cek baca-balik `pg_restore -l` → broken pipe di gpg + pipefail) → diperbaiki (dekripsi penuh + PIPESTATUS).
      USER: salin `/home/vg/.config/vg/backup.key` ke password manager. TANYA USER: hapus rilis lama TAK terenkripsi
      (`backup-2026-11-02`, `backup-2026-11-03`, `data-20261031`) di repo publik?
      RAM host sempit (0,6 GB bebas saat backup) → WSL beberapa kali timeout; kerja berat jangan bersamaan.
- [x] 0a autocomplete `/api/suggest` + combobox (`699bf27`)  - [x] 0b pita movers + 5 kartu di `/` (`dde9619`); dicek di Chrome
      (preview 127.0.0.1:8788 tanpa sandi, sudah dimatikan): dropdown, ↓/Enter → /stock/BBHI, "cr3" → istilah, lebar 390px tanpa
      scroll samping. Dashboard :8787 dijalankan ulang (setsid) — mati saat WSL restart.
- [x] A HSC: sumber = halaman BEI `kepemilikan-saham-terkonsentrasi-tinggi` (state Nuxt, seluruh riwayat; GetAnnouncement
      "Terkonsentrasi" melewatkan TCPI). `vg collect-hsc` (di EOD) → `hsc_events` 89 baris → 83 saham = daftar CNBC 7 Nov PERSIS.
      Badge `HSC` (kuning, tooltip) di makro `ticker` (semua halaman), judul `/stock`, kartu movers, dropdown cari. Penanda risiko
      saja. Dashboard :8787 di-restart, BREN tampil badge, BBCA tidak. 1378 tes lolos.
- [x] B `ANALISIS-STOCKBIT.md` (dilihat di Chrome: Broker Activity XL + Stock Activity BBCA). Intinya: 5 dari 7 fitur datanya sudah ada;
      intraday per broker + Sankey pembeli→penjual TIDAK bisa jujur dengan data gratis. Bonus: Number of Shareholders sudah ada di
      `free_float_monthly.holders_sid`. Prioritas P0–P2 di §3 — MENUNGGU PILIHAN USER. Keputusan kuota §5: sisa K7 pakai all_data?
### 11 Nov 00:xx — fitur pilihan user dari ANALISIS-STOCKBIT §3: "P0 + P1 kecil" (SELESAI, belum push)
- [x] P0 bug repo insider → tag v2 `INSIDER2-AKUM/DIST`, `SUBSTANTIAL2-AKUM/DIST` (V2_TAGS, jam forward baru; v1 utuh).
      Aturan `src/vg/disclosure_rules.py` (repo/gadai, eksekusi, hibah, transfer grup, opsi; buyback TETAP dihitung).
      Data nyata: v2 membuang 188 tag-hari v1 (I-AKUM 63, I-DIST 67, S-AKUM 27, S-DIST 31), menambah 39 (arah baris ≠ header).
      Tabel filing `/stock`: kolom Purpose + badge "not a market trade". Riwayat in-sample v2 BELUM diisi (`vg backfill-tags-v2`, opsional).
- [x] P1 jumlah pemegang saham (`free_float_monthly.holders_sid`) + P1 local vs asing 12 bulan dengan tanda lompatan scripless
      (`stock.holders_view` / `holding_view`, `_own_panel.html`); kalimat "number of shareholders is not in our data" dihapus.
- [x] Bug status: cek Disk dulu mengukur `/` WSL (93% bebas) → kini drive host "C: 8% free (16.3 GB)" (WARN). 1409 tes lolos.
### 11 Nov 00:2x–00:55 — audit `/research` (permintaan user) + 5 perbaikan (`6f26e4a`, belum push)
- Diaudit dengan data: sumber return konsisten (0 beda dari 1,16 jt), blok bootstrap 20/60 hari hampir sama, KSEI v1≈v2
  (tak ada look-ahead). SALAH: pembanding bucket memuat saham bertag itu sendiri (FOREIGN-INST 55%) → edge mengecil; q & Folds+
  hanya sesudah biaya (selalu 1,00/0%); komisi 0,3% terlalu rendah; momentum tak dinetralkan; snapshot basi (7 Nov, broker 264 hari).
- Diperbaiki: leave-out benchmark, q + Folds+ untuk edge matched, verdict "Weak" bila q matched ≥ 0,10, FEE 0,4%, tanda
  "price-based: may be momentum". `vg backfill-tags-v2` (insider v2 443 baris in-sample) + `backfill-outcomes2` + `vg research --save`
  00:53 → 39 pola, s/d 27 Okt. Kesimpulan TETAP: tak satu pun lolos biaya (liquid: edge terbaik +0,2–0,65% vs biaya ±1,3%).
- Catatan terbuka: edge berbasis RATA-RATA sensitif outlier (BROKER-ASING-DIST: rata2 5,2%, median 0,98%, maks +142%, saham tak
  likuid) → kandidat perbaikan: winsorize / median. Belum dikerjakan.
### 11 Nov 06:xx — winsorize (`01f218e`) + BUG K7 menghapus riwayat v2 (diperbaiki di kode, riwayat BELUM dipulihkan)
- Riset di-winsorize harian 1%/99% (matched + sesudah biaya; raw tidak). Snapshot 06:21 tersimpan. Kesimpulan tetap.
- BUG: `compute_day` DELETE semua tag probation ret_h5 NULL → K7 `--compute` (293 hari malam ini) menghapus riwayat v2
  in-sample (FOREIGN-INST2/DOM-RETAIL2/BROKER2-DOMISILI-KONFIRM 869 → 576 hari). Diperbaiki: sesi < V2_TAGS_SINCE tak menghapus V2_TAGS.
  SELESAI 07:15: vhdx dipadatkan user (skrip `compact_wsl.ps1`: fstrim → stop PG → shutdown → diskpart read-only; 34,4→28,3 GB),
  lalu backfill-tags-v2 → outcomes2 → research --save: v2 kembali 869 hari. Liquid: 15 pola nyata sebelum biaya, semua minus sesudah biaya.
  ⚠ Satu run riset membuat vhdx tumbuh lagi 28,3→34,8 GB (file temp Postgres). Riset Minggu di EOD = ±6 GB/minggu. Usul: work_mem
  lebih besar untuk query riset dan/atau pemadatan bulanan. → USER pilih opsi 1, SELESAI: `research.load_series` set
  `work_mem` 128 MB lokal transaksi (`VG_RESEARCH_WORK_MEM`). Diukur: 128 MB → temp 542 MB, 262 s, RSS PG puncak 1,58 GB;
  256 MB → temp 280 MB, 217 s, RSS 2,29 GB (terlalu mepet RAM WSL 3,9 GB). vhdx TETAP 34,82 GB setelah 2 run (dulu +6 GB/run).
  vhdx masih punya ±10 GB ruang kosong internal: pemadatan ulang opsional (C: 25,7 GB bebas).
- ⚠ C: 8,7 GB bebas. `ext4.vhdx` 34,4 GB padahal isi WSL 24 GB: file temp Postgres (query riset ≈ +4 GB per run) membuat vhdx
  membengkak dan tidak mengecil sendiri. JANGAN jalankan query berat (riset, backfill) sampai vhdx dipadatkan (butuh izin user +
  `wsl --shutdown`, sebaiknya sebelum 08:55 recorder / sesudah 16:15). Penjaga: illiquid berhenti < 10 GB, backup < 8 GB.
▶ SEMUA LANGKAH RENCANA 10 NOV SELESAI. DI-PUSH 10 Nov ±23:55 (`80d932f..a7967ed`, diff dipindai: tanpa rahasia); clone Windows di-ff.
- [x] K7 saham TIDAK likuid (pertanyaan user 23:3x): K7 hanya ambil likuid/sticky/radar → 533k saham-hari tanpa broker (2023: 0%
      saham tak likuid). KEPUTUSAN USER: ambil yang > Rp0,1 M/hari (±260.350 panggilan), format all_data → `broker_flows_full`.
      `vg broker-illiquid` (`brokerfull.backfill_illiquid`, hari terbaru dulu, hari utuh dalam budget, penjaga drive host < 10 GB)
      dipanggil `deep_backfill.sh` SESUDAH K7 dengan sisa budget malam itu (`VG_ILLIQUID=0` mematikan). Uji live CITA+MCAS 10 Nov:
      17/19 broker, beli = jual, arsip ±6 KB. Perkiraan: sisa K7 98.767 + 260k ≈ 9–10 malam @37,5k → selesai ±20 Nov.
      CEK tiap pagi: `~/deep_backfill.log` + ruang C: (`df -h /mnt/c`).


### ▶ Mulai dari sini — UJI PRA-REGISTRASI broker SEDANG DIKERJAKAN
K7 fase liquid LENGKAP (805/805 hari, ~161 saham/hari 2023-24); fase full sisa 628 hari (~86k call, ~2-3 malam).
- [x] a. `src/vg/broker_research.py` + tabel `broker_test_events` (sudah di DB via init-db) + `vg research-broker` + 6 tes +
      ARCHITECTURE.md. BELUM di-commit.
- [x] b. Run 10 Nov 11:16 (1m46s, RAM 389 MB, exit 0) → log `~/research-broker-20261110.log`.
      **HASIL: TIDAK ADA KANDIDAT** (liquid, 2023-01-02..2026-10-26, net biaya semua negatif, q=1,00, folds+ 0%):
      🏦 B-NETBUY n=27.815 netral +0,11 [-0,04,+0,25] net -1,02 · BPI-TOP netral -0,05 [-0,19,+0,10] ·
      BPI-BOTTOM (cermin) netral +0,25 [+0,09,+0,40] = LEBIH BAIK dari TOP (kebalikan cerita) · 🏦+BPI-TOP netral -0,01 ·
      BROKER-DOMISILI-KONFIRM netral +0,15 (nyata tapi < biaya) · ASING-AKUM/DIVERGEN ~0 · ASING-DIST n=22 (terlalu sedikit).
      Diagnostik: BPI kuintil atas sedikit condong ke saham RAMAI (L5 22,9% vs L1 17,2%), bukan sepi → kekhawatiran audit tidak
      terbukti. Kolom "brokers" = 20 di semua sel karena feed hanya simpan top-10 beli + top-10 jual (batas data).
      Keputusan pra-registrasi → badge tetap deskriptif, kuota arjum murah (opsi E). Tooltip 🏦 di `web/patterns.py` TESTED
      diperbarui; 1341 tes lolos. BELUM di-commit.
- [x] c. Commit `dd5ff63` (lokal WSL, BELUM push). Backup manual dijalankan 10 Nov → `~/backup-manual-20261110.log`.

### PR dari verifikasi audit eksternal (10 Nov) — urut prioritas, belum ada yang dikerjakan
P0 ketahanan data:
- [x] 1. DIAGNOSIS EOD 8 Nov (hanya baca): pohon proses EOD mati SEKALIGUS antara ±19:20:30 dan 19:22:24 WIB saat
      `backfill-outcomes` jalan (compute pass 2 selesai 19:19:55; backfill_outcomes tak pernah masuk run_log; `ps` sesi Claude
      19:22:24 tak menemukan proses EOD). BUKAN OOM (RAM WSL tersedia 2,7 GB pada 19:22; tidak ada baris "Killed" di eod.log
      padahal stderr ikut ke log), BUKAN batas 3 jam, BUKAN restart VM/distro (init + Postgres hidup sejak 6 Nov), tidak ada
      event logoff/reboot Windows. Relay WSL macet (PID 180832, sejak 7 Nov 17:16) = tidak terkait.
      Penyebab PALING MUNGKIN (tidak terbukti): Task `LogonType=Interactive`, `Hidden=False` → wsl.exe tampil sebagai jendela
      konsol; user kembali ke PC tepat 19:21 (pesan pertama ke Claude 19:21:06 setelah idle sejak 16:47) → jendela tertutup →
      EOD mati tanpa jejak. Semua 4 Task (EOD, DeepBackfill, Status, TradeRecorder) Interactive = risiko sama.
      Sumber yang tak bisa dibaca tanpa sudo/admin: journal sistem WSL, log Postgres (grup adm), riwayat Task Scheduler (nonaktif).
      Calon perbaikan (belum): jalankan Task tanpa jendela / tahan-tutup (mis. `setsid` di dalam WSL, atau launcher tersembunyi —
      ingat: membuat Task baru diblokir policy 8 Nov); + PR #5 (tidak ada "done" = FAILED, kirim Telegram dari status pagi).
- [x] 1b. PERBAIKAN PR #1 (10 Nov): `scripts/_detach.sh` di-source tepat sesudah `set -u` oleh 4 skrip Task → jalan ulang di
      sesi baru (`setsid -w`, HUP diabaikan, stdin /dev/null, exit code diteruskan). Tidak mengubah Task Scheduler / ~/vg-eod.sh.
      UJI 16:57: wsl.exe dibunuh 4 dtk setelah mulai → skrip biasa MATI di detak ke-4 tanpa jejak (= gejala 8 Nov, penyebab
      kini terreproduksi); dengan _detach jalan 12/12 + DONE. Jalur asli `~/vg-eod.sh` → eod.sh → kunci flock → "skip" ke eod.log OK.
      + `tests/test_task_scripts.py` (5 tes) + ARCHITECTURE.md. Sisa risiko: kalau Windows log off / reboot, VM WSL tetap mati.
- [ ] 2. Backup jangan cuma dari blok Minggu EOD (ikut mati kalau EOD mati) → Task terpisah / harian + alarm umur backup > 8 hari.
- [ ] 3. Enkripsi backup (repo PUBLIK; keputusan publik tetap milik user) + betulkan komentar "private repo" di backup.sh.
- [ ] 4. Uji restore berkala (pg_restore ke DB sementara + hitung baris).
P1 keandalan pipeline:
- [ ] 5. Status akhir EOD SUCCESS/DEGRADED/BLOCKED/FAILED (pakai run_log) di Telegram; "tidak ada baris done" = FAILED.
- [ ] 6. Sensitivitas biaya 0,8/1,2/1,7/2,5% di `research` (FEE/KAPPA sudah parameter).
- [ ] 7. README + PRINSIP-DATA diselaraskan dengan ARCHITECTURE.md (Tier 3 dipakai sebagai data sekunder, bukan dasar keputusan).
P2 kualitas data/riset:
- [ ] 8. Provenance `trade_flow_1m` / `trade_lots_daily` / `broker_flows_full` (source, source_tier, parser_version).
- [ ] 9. Docstring broker_bounds "top-20 net buyers" vs data (≈16% baris net negatif) — cek arti sebenarnya.
- [ ] 10. Mapping broker asing bertanggal (valid_from) — rendah, karena uji broker tidak menemukan edge.
- [ ] 11. Validasi bentuk respons IDX (bukan cuma HTTP 200) — cek dulu apa yang sudah dilakukan quality gate.
Tidak dikerjakan: TimescaleDB (tanpa masalah performa terukur).
VPS (10 Nov): kandidat 1 = Helipod VPS B Jakarta (2 vCPU / 4 GB / 60 GB, Rp95.120 promo, ±Rp118.900 bulanan), disewa user 10 Nov.
TES 19:48 WIB: **GAGAL**. IP 43.173.51.206 = AS132203 Tencent Cloud. IDX 403 (Cloudflare "you have been blocked"); curl_cffi
chrome/safari juga 403 challenge. arjum/GitHub/Telegram OK. Hasil dicatat di tabel `RENCANA-MIGRASI-VPS.md` §1. Tidak ada yang
dipasang di VPS (pemasangan SSH key ditolak pengaman; tes pakai password, hanya baca, file sementara di /tmp dihapus).
KEPUTUSAN USER 10 Nov: **SKEMA HIBRIDA** (sudah bayar 1 bulan). Rancangan: Task EOD rumah 19:15 → `ssh -R 1080 vps` → eod.sh di
VPS dengan `VG_IDX_PROXY=socks5h://127.0.0.1:1080` (hanya IDX lewat rumah; arjum/KSEI/Telegram langsung). Tanpa tunnel permanen.
- [x] Langkah 2: `VG_IDX_PROXY` (config.py + idx.py, kedua jalur fetch; hint di pesan error) + .env.example + 2 tes; 1348 lolos.
- [x] Key `~/.ssh/vg_helipod` (WSL) terpasang di VPS lewat konsol web Helipod (user login sendiri; panel tak punya menu SSH key).
      Login: `ssh -i ~/.ssh/vg_helipod -o IdentitiesOnly=yes ubuntu@43.173.51.206` (sudo tanpa password).
- [x] Langkah 1: TZ Asia/Jakarta, swap 4 GB, postgresql-16 aktif, python3.12-venv, repo di **/home/ubuntu/vektor-gauss**
      (user `ubuntu`, bukan `vg`), `.venv` + `pip install -e .[dev,web]`. Tes: 1340 lolos, 8 GAGAL (tes halaman web watchlist +
      pattern; versi paket & template identik dengan rumah → dugaan tes bergantung DB sungguhan) → cek ulang setelah restore DB.
- [x] UJI PROXY: `ssh -R 127.0.0.1:1080` → VPS lewat tunnel tampil sebagai AS55701 (IP rumah). curl_cffi **0.16.3 → 200**
      (halaman + API GetStockSummary, data 945 saham); **0.17.0 → 403** challenge (diulang 2×, IP sama). → `pyproject` dikunci
      `curl-cffi>=0.7,<0.17` (`473e71e`). SKEMA HIBRIDA TERBUKTI BISA.
- [x] Uji `vg` sungguhan via tunnel (10 Nov 21:0x): `vg collect-index` 46 baris + `vg collect-price` 945 saham (2026-11-10) dari
      VPS lewat `ssh -R`; TANPA tunnel → "Failed to connect ... over proxy 127.0.0.1" (proxy benar-benar dipakai).
- [x] Langkah 3 MIGRASI: rsync data/ 3,2 GB (45 mnt, upload rumah ±1,2 MB/s). EOD 10 Nov selesai 20:34:45 (`done`, 80 mnt, hari
      ramai free float; backfill-outcomes lolos = PR #1 terbukti di produksi). pg_dump 20:34→20:40 **965 MB** (`~/vg_migrate_2026-11-10.dump`
      di WSL = backup lokal valid pertama sejak 3 Nov, BELUM diunggah) → scp 15 mnt → pg_restore rc=0 20:57. Jumlah baris IDENTIK
      (39 tabel; price_bars 1.400.516, broker_levels 10.167.926, signal_log 2.077.281, ret2_daily 1.221.955...) = uji restore PR #4 lolos.
- [x] HTTPS: Caddy 2.6.2 (apt) + `deploy/vps/Caddyfile` + `deploy/vps/vg-web.service` (systemd, menolak start tanpa
      VG_WEB_PASSWORD ≥ 12). Firewall Helipod: TCP 443 dibuka (default hanya 22/80). Let's Encrypt s/d 8 Feb 2027 (auto-renew).
      https://vektorgauss.biz.id → 401 tanpa password, 200 dengan password (/, /today, /screener); http → 308 https; HSTS.
      Password acak 20 karakter di `.env` VPS (user `vg`).
- [x] Tes: 8 gagal tadi siang = DB VPS kosong (lolos setelah restore); 140 gagal karena tes membaca VG_WEB_PASSWORD dari .env →
      `tests/conftest.py` mengosongkannya sebelum import. 1348 lolos di rumah DAN VPS.
- [x] KEPUTUSAN USER 10 Nov malam: **PC = MASTER, VPS = SALINAN baca-saja** (user akan memodifikasi template di PC). Skema
      hibrida `ssh -R` TIDAK dipakai (terbukti bisa, disimpan untuk darurat). `scripts/sync_replica.sh`: kode working tree +
      data/ + DB (dump → restore ke `vektorgauss_new` → tukar nama → restart vg-web; gagal = salinan lama tetap). Dipanggil
      `eod.sh` SETELAH `done` bila `VG_REPLICA_SSH` diisi (sudah diisi di .env PC). `--code-only` = template ke VPS ±20 dtk.
      + 2 tes (`tests/test_task_scripts.py`), .env.example, ARCHITECTURE.md (baris jadwal + paragraf VPS).
- [x] Rancangan migrasi cepat: `RENCANA-MIGRASI-VPS.md` §0 (tahap A-G, ±1,5 jam kerja + 3-5 hari uji bayangan) +
      `scripts/vps_preflight.sh` (divalidasi: Helipod GAGAL, rumah LOLOS). BELUM dibuat: `provision_vps.sh`, mode bayangan +
      `compare_shadow.sh`, `deploy/vps/crontab` + checklist promosi.
- [x] Auto-renew VPS DIMATIKAN 10 Nov (permintaan user). Panel: VPS akan DIHAPUS (terminated) saat masa sewa habis (±8 Des,
      "28 days remaining" per 10 Nov) kecuali di-Renew manual. Sebelum itu: ambil data/backup kalau masih perlu.
- [x] Domain `vektorgauss.biz.id` (bonus VPS) aktif s/d 10 Nov 2027; DNS A @ → 43.173.51.206 (TTL 300), terverifikasi via 1.1.1.1.
      WHOIS privacy OFF + transfer Unlocked (keputusan user: abaikan dulu). Belum ada Caddy/HTTPS (setelah migrasi DB).
      STATUS VPS = UJI COBA: user tetap mencari VPS yang bisa akses IDX langsung (tanpa tunnel rumah).
- [x] VPS: `.env` dibuat (DB lokal, VG_IDX_PROXY, Telegram/healthcheck KOSONG selama paralel); DB `vektorgauss` + role `vg`
      (password di `~/.vg_dbpass` VPS); skrip sekali pakai `~/vg_migrate.sh` (WSL), log `~/vg_migrate.log`.
Riset lanjut (sudah disetujui 8 Nov): jumlah pemegang saham · skor keahlian broker · pembeli terbesar underwater.

Penyimpangan tercatat: entry = VWAP t+1 (outcome v2), BUKAN open t+1 — kolom `open` kosong 92-96% sebelum 2025 (keputusan 7 Nov).

## 2026-11-07 (Sabtu)

### ▶ Mulai dari sini
Badge (⚡ 📊 🏦), BPI 5 sesi, recorder iceberg-proxy, dan reminder Telegram SELESAI. Uji ke belakang ⚡+📊 SELESAI: tidak ada edge.
Audit `value` mentah SELESAI (catatan 🔀 crossing). Berikutnya (pilihan user): keputusan kuota arjum (≈ 6 Des) ·
`is_confirmed()` · Senin 9 Nov cek otomatis via Telegram.

### PRA-REGISTRASI uji broker (dikunci 8 Nov dini hari, SEBELUM hasil dilihat — keputusan user: "mari kita coba")
Jangan ubah apa pun di bawah ini sesudah hasil keluar; perubahan = uji BARU, dilaporkan terpisah dengan alasannya.
- Data: K7 fase liquid lengkap (2023-01-02..2026-06-02) + EOD sesudahnya; scope utama = `liquid` (≥ Rp5 M/hari).
- Sinyal 1 🏦: `is_persistent()` apa adanya — 1 broker net beli ≥ 4 dari 5 sesi, net ≥ 10% nilai transaksi, ≥ 4 sesi ber-data.
- Sinyal 2 BPI: rata-rata `bpi5` 5 sesi di kuintil TERATAS hari itu (dibanding saham liquid lain hari yang sama);
  cermin: kuintil TERBAWAH (harus lebih buruk kalau ceritanya benar). Kuintil dipilih agar tidak ada angka ambang yang di-tune.
- Sinyal 3: 🏦 DAN BPI kuintil atas bersamaan. Plus tag BROKER-* yang sudah ada di engine (apa adanya).
- Entry open t+1, return 5 hari, netral ukuran×likuiditas, biaya K13 (QTY Rp100 jt), block bootstrap 2000×, BH q-value.
- Lulus = `strength()` di research.py: net CI bawah > 0 DAN q_net < 0,10 DAN ≥ 70% fold setengah tahun positif (n ≥ 100, ≥ 40 hari).
- Keputusan: Kandidat → bekukan + forward-test + layak perpanjang arjum. Selain itu → badge tetap deskriptif, kuota murah (opsi E).
- DIAGNOSTIK (bukan kriteria lulus, ditambah 8 Nov dari verifikasi audit AI lain): di laporan hasil, tampilkan sebaran
  kuintil BPI per kelompok likuiditas — apakah "BPI tinggi" sekadar memilih saham yang lebih sepi (sedikit broker → CR tinggi).

### Verifikasi audit dari model AI lain (8 Nov) — rinci di `~/.claude/plans/verifikasi-temuan-ini-*.md` (Windows)
8 klaim: 1b, 2a, 3c, 3d KELIRU/USANG (broker kini 2023-05→sekarang; done-details sudah watchlist-only + time-box + `|| true`;
BPI = rasio bebas skala; nego sudah ditandai CROSSING-TINGGI/🔀 + laporan >5%). Benar tapi kecil: 1a (§NeoBDM RENCANA-FASE-1
belum bertanda revisi → SUDAH diberi `[revisi 3]`), 2b (`RETAIL_BROKERS` di kode), 3a (ambang WASH = tebakan, tapi probation
bobot 0), 3b (akumulasi dipecah ke banyak broker lolos dari BPI; sebagian tertutup net per kategori). Tidak ada aksi lain.

### Kandidat uji SESUDAH uji broker Senin (disetujui user 8 Nov) — masing-masing pra-registrasi sendiri sebelum data dibuka
1. **Jumlah pemegang saham** (jenis informasi BARU, bukan aliran broker). `ownership_monthly.holders_count` ada tapi KOSONG di
   semua 81.562 baris (file KSEI tidak memuatnya, lihat `sources/ksei.py`). Sumber: "Laporan Bulanan Registrasi Pemegang Efek"
   emiten di IDX via `GetAnnouncement` (jalur yang sama dengan `vg collect-disclosure`). Langkah: (a) cek format laporan +
   seberapa jauh ke belakang tersedia, (b) collector + backfill, (c) hipotesis: holder turun + harga datar → return 5/20 hari
   lebih baik dari saham sejenis. Sinyal bulanan/lambat → horizon 20 hari juga diuji. Gratis.
2. **Skor keahlian broker** dari riwayat K7: pilih broker yang belinya dulu mendahului kenaikan di periode A, uji di periode B
   SESUDAHNYA (out-of-sample, walk-forward) — versi jujur dari "Compatibility" NeoBDM. Tanpa biaya kuota.
3. **Pembeli terbesar sedang rugi ("underwater")** (disetujui user 8 Nov; ide dari kuadran Broker Transaction Stockbit):
   saham yang broker akumulator terbesarnya kini di BAWAH harga rata-rata belinya — apakah return 5/20 hari lebih baik dari
   saham sejenis karena broker "membela" posisi? Pakai harga rata-rata yang sudah ada di `brokermap`; tanpa data baru.
   Juga tercatat di ROADMAP.md "Next".
Tidak diprioritaskan: order book / running trade dengan kode broker / broker per sesi (butuh data berbayar; jenis data sama
dengan yang sedang diuji — kalau 🏦/BPI gagal, kecil kemungkinan menolong). Penyempurnaan kategori pelaku = opsional.

### TEMUAN 8 Nov dari Stockbit web (stockbit.com) — BELUM diperbaiki, tunggu keputusan user
- **BUG repo di tag insider:** `_disclosure_direction()` (`engine/__init__.py` ~280) menandai INSIDER-/SUBSTANTIAL-AKUM/DIST
  hanya dari `shares_after` vs `shares_before`, TANPA melihat tujuan. 208 dari 3.260 baris `disclosure_holdings` (6,4%) bertujuan
  "penempatan repo"/"pencairan repo"/"top up repo" = pembiayaan, bukan akumulasi/distribusi (contoh 6 Nov: Samuel Sekuritas di
  NSSS/FILM/BKSL/RLCO). Parser sudah membaca kolom repo (`disclosure_pdf.py` `repurchase_agreement`) tapi kolom itu TIDAK disimpan
  di tabel. Perbaikan: simpan flag repo + saring purpose ~ 'repo' (juga pertimbangkan "buyback program") sebelum memberi arah.
  Tag versi lama tetap utuh (v1 dibekukan) → perbaikan masuk sebagai v2, dibandingkan dulu.
- **HSC (High Shareholding Concentration):** Stockbit menampilkan 83 saham dengan konsentrasi kepemilikan 99%+ (MPRO, POLU, YUPI,
  DUTI, MKNT, …). Banyak "sinyal bandar/pump" di pasar menyala di saham ini. VG belum punya daftar HSC (grep: 0). Calon: ambil
  daftar resmi (IDX/KSEI) sebagai FILTER risiko/penanda, bukan sinyal; terkait bug FLOAT ≠ free float di audit data.
- **Grup saham (konglomerasi)** — diminta user masuk roadmap: saham per grup (Danantara, Salim, Thohir, Astra, Djarum, Bakrie,
  Prajogo, …) + nilai transaksi, jumlah naik/turun, aliran asing/broker per grup → baca rotasi antar grup. VG baru punya grup
  BROKER (`broker_affiliation_groups`), belum grup SAHAM. Tercatat di ROADMAP.md "Later". Butuh peta grup gratis yang terawat.

### K7 liquid-first (malam 7 Nov, SEDANG DIKERJAKAN)
Fakta: K7 sebenarnya 375/805 hari LENGKAP untuk saham likuid-hari-itu (2024-10-23..2026-06-02); `--plan` bilang 805 karena
commit `d5abaa1` (sticky universe 20 sesi) menambah ~220 nama/hari. Keputusan user: isi saham likuid dulu (≈ 67.8k call,
≈ 2 malam), sticky/radar belakangan → prioritas = uji 🏦/BPI sebelum keputusan kuota arjum ≈ 6 Des.
- [x] a. `--liquid-first` di `backfill_broker_deep` / `plan_broker_full(core_only)` / CLI / `scripts/deep_backfill.sh` /
      `status._deep_plan` + 3 tes baru; 1335 tes lolos. Plan liquid: 430 hari, 67.833 call. Setelah fase liquid habis,
      perintah yang sama otomatis pindah ke sticky/radar (`phase` = "full"). BELUM di-commit.
- [ ] b. Run manual 22:48 (budget 14.000, workers 8; `.env` menimpa VG_DEEP_BUDGET kalau lewat skrip → jalankan `vg` langsung)
      → log `~/deep_backfill.log` "MANUAL liquid-first chunk"
      HASIL: fetch selesai (430 → 342 hari, ≈ 13.97k call, ~35 menit), lalu proses DIHENTIKAN Claude Code karena RAM host
      menipis (saat fase `--compute`). Belum di-compute: ±88 hari yang baru terisi (≈ 2024-06..2024-10). Perlu
      `engine.compute_day` untuk hari-hari itu + `backfill_outcomes` (tanpa kuota) — tunggu perintah user.
- [x] c. Commit `e0d1b53` + `a67f6fb` (+x bit) — GitHub = WSL = Windows. Run 8 Nov 00:10: 40.355 call OK → sisa 88 hari
      (~13,5k call) → selesai run Senin 9 Nov 00:10.
- [x] d. SELESAI 04:09: 255 hari di-compute (1.490 dtk), outcomes 112.085 baris, cek ulang = 0 hari tertinggal.
      Compute hari yang punya broker_flows tapi belum ada bkr_* di signal_components: 255 hari (2024-08-16..2025-09-15).
      Jalan detached 03:44 `setsid nohup bash /home/vg/vg_compute_missing.sh run` → log `~/compute-missing-20261108.log`
      (~6 dtk/hari → ±04:20 + backfill_outcomes). Cek ulang: `bash ~/vg_compute_missing.sh` (tanpa `run` = hanya daftar; harus 0).
- [ ] e. Senin 9 Nov setelah K7 selesai: jalankan uji PRA-REGISTRASI di atas.

### Langkah
- [x] 1. `src/vg/web/patterns.py`: `compression()` (price_bars) + `persistent_net_buyer()` (broker_flows), pure + `load()` read-only
- [x] 2. Badge di `/` (di bawah ticker, warna netral, tooltip berisi angka bukti) + tes — commit di bawah.
      Data 6 Nov: ⚡ 1 dari 169 saham; 🏦 37 dari 173 (setelah syarat net ≥ 10% nilai transaksi 5 sesi; tanpa itu 121 = noise).
- [ ] 3. Ambang (konstanta `COMP_*`, `NET_MIN_*` di `patterns.py`, sementara/PROVISIONAL) → **keputusan user**
- [x] 4. Recorder: tabel `trade_lots_daily` (fill ≥ 50 lot per harga/ukuran/sisi per hari), tabel SUDAH dibuat (`vg init-db` 7 Nov),
      mulai terisi Senin 9 Nov 08:55. Badge 🧊 BELUM dibuat — tunggu beberapa minggu data.
- [x] 5. Dashboard :8787 di-restart & dicek dengan data asli; ARCHITECTURE.md diperbarui.
- [ ] 6. **Senin 9 Nov setelah 16:05**: cek `trade_lots_daily` terisi + ukurannya (baris/hari) dan ringkasan recorder di `run_log`
      (`size-count rows ...`). Kalau terlalu besar → naikkan `LOT_MIN` di `src/vg/tradeflow.py`.

### Badge 📊 "volume ramai dari biasanya" (selesai)
- [x] 7. `volume_surge()` di `src/vg/web/patterns.py`: nilai pasar REGULER hari ini ÷ median 20 sesi sebelumnya, ≥ 2× dan ≥ Rp1 M.
      Pakai rupiah (bukan lembar → kebal split) dan buang pasar negosiasi (NATO 6 Nov: 1.060× karena 1 crossing → 6,9× reguler).
      Catatan: kolom `value` IDX kadang termasuk negosiasi, kadang tidak (BYAN 7 Okt) → `regular_value()` menangani keduanya.

### Uji ke belakang badge ⚡ compression + 📊 volume ramai (#1) — SELESAI
HASIL (2020-01-02..2026-10-23, return 5 hari v2, log `/home/vg/research-patterns-20261107.log`): **tidak ada yang punya edge setelah biaya.**
P-SURGE 122k event: raw −0,45% vs pasar, netral ukuran×likuiditas +0,08% [−0,01;+0,16], net biaya −1,89%. Naik/turun sama saja.
P-COMPRESSION 30k: netral −0,02%, net −5,41% (kebanyakan saham tidak likuid). P-COMP+SURGE 3,4k: netral +0,42% [+0,19;+0,67]
= nyata tapi kecil, net −0,94%, positif hanya di 14% fold setengah tahun → tidak konsisten. Badge tetap DESKRIPTIF.
- [x] 8. Dipakai ulang: `ret2_daily` (return v2 tiap saham-hari sejak 2020) + mesin `research.py` (bootstrap, q-value, netral
      ukuran×likuiditas, fold setengah tahun, regime, biaya per sinyal). `research.py` kini menerima `source`.
- [x] 9. `src/vg/pattern_research.py` + `vg research-patterns` + tabel `pattern_events` — commit `1779041`. Run 2 menit, exit 0.
- [x] 10. Dilaporkan ke user.
- [x] 11. Hasil riset ditulis di tooltip tiap badge (`TESTED` di `patterns.py`; perbarui kalau riset diulang). 🏦: "belum diuji".
- [ ] 12. Uji 🏦 net buy + BPI 5 sesi setelah riwayat broker K7 cukup (cek `vg broker-deep --plan`).

### Audit `price_bars.value` mentah (pasar negosiasi) — SELESAI
- [x] 13. Dampak ke ambang liquid Rp5 M: hanya 1,29% saham-hari liquid (3.477/269.678 sejak 2020) yang liquid karena crossing → DIBIARKAN
      (mengubahnya menyentuh eval/sinyal v1; manfaatnya kecil).
- [x] 14. BPI `day_value` HARUS tetap total: ladder broker TERMASUK negosiasi (TLKM 2 Okt: beli broker Rp314,7 M ≈ value Rp327,6 M).
      Masalah sebenarnya: di hari crossing, BPI & net broker didominasi 1 transaksi blok (0,9% saham-hari, sering di saham besar).
- [x] 15. Solusi = UNGKAPKAN, bukan buang: catatan 🔀 "Crossing X% of value" (≥ 50% nilai = negosiasi) di baris saham, dan
      "· N crossing day" di sel BPI 5 sesi. Data 6 Nov: NATO 99%, SMGR 88%, 4 saham lain punya 1 hari crossing di jendela.

### Hitungan kuota arjum (7 Nov) — bahan keputusan sebelum ≈ 6 Des (kuota 41k → 1k/hari)
EOD per hari sekarang ≈ **1.750 call**: broker summary 367 + tabel broker lengkap 367 + done-details ≈ 1.000 (5 saham watchlist,
cap 200 halaman/saham) + inventory/price-history/status ≈ 15. Universe per lookback: 1 → 164, 5 → 238, 10 → 295, 20 → 367.
K7 backlog 194.575 call @ 37,5k/40,5k per malam → selesai ≈ 12–13 Nov (aman sebelum 6 Des). Sisa kuota 7 Nov siang: 15.185/41.000.
Opsi ≤ 1k/hari: (E) buang done-details, ganti dengan data recorder WebSocket (gratis, sudah merekam HAKA/HAKI 810 saham) ≈ 750 ·
(D) lookback 5 + tanpa done-details ≈ 490 · (C) tanpa tabel lengkap & done-details ≈ 375 · atau perpanjang paket.
Syarat E: verifikasi dulu bahwa field `c` recorder = sisi agresor, dibandingkan done-details beberapa hari (selagi kuota masih besar).
- [x] 16. Alat pembanding SIAP: `vg compare-flow` (`src/vg/flow_check.py`), read-only. Hanya saham-hari LENGKAP yang dinilai
      (≥ 95% volume reguler DAN ≥ 95% jumlah transaksi; done-details difilter board RG — ia juga memuat NG). Verdict otomatis
      ikut di Telegram checkpoint setiap malam mulai 9 Nov. Data 6 Nov belum bisa dinilai (recorder baru jalan sore).
- [x] 17. Selama verifikasi, eod.sh: `collect-done-details --watchlist-only --max-pages 400` (default 200; BBCA/BBRI/TLKM 214–326
      halaman/hari). +~500 call/hari. Target 10 saham-hari lengkap ≈ 2 hari bursa (≈ 10 Nov).
- [ ] 18. Setelah verdict: kalau "recorder can replace done-details" → matikan done-details di eod.sh (EOD ≈ 750 call, muat 1k/hari),
      ganti sumber Aggressor Ratio ke recorder. Kalau tidak → pilih opsi D/C/perpanjang paket. Kembalikan `--max-pages` ke default.

### Sedang dikerjakan: dashboard "keputusan 3 detik" — versi JUJUR (rencana disetujui user 7 Nov)
Rencana lengkap: `~/.claude/plans/http-localhost-8787-bisakah-diperkaya-ta-bubbly-castle.md` (Windows: C:\Users\NUC 11ATKC4\.claude\plans\).
User memilih: label deskriptif (BUKAN "High Conviction/Avoid"), chart SVG server (BUKAN TradingView CDN).
- [x] 19. `src/vg/web/evidence.py` (5 tanda akumulasi + 3 peringatan + TESTED_NOTE) + tes
- [x] 20. `/`: kolom Evidence, klaster "Most agreement" & "Warnings", view=agree/warn, sort=evidence. Data 6 Nov: 33 agree, 38 warning.
- [x] 21. `/stock`: `charts.bpi_bars` sejajar candles (BPI 90 sesi dari broker_levels via `bpi_window.daily_bpi`) + tes
- [x] 22. `/stock`: Executive summary = `narrative.broker_summary` (+ verdict riset dari snapshot + win rate H+5 mentah), lolos FORBIDDEN.
      `stock.broker_reading` membangun jendela 5 sesi, net buyer, HAKA, divergensi, wash, crossing dari baris yang sudah dimuat.
- [x] 23a. pytest 1325 lulus, curl /stock/BTPS·NATO·ASII·ABDA(tanpa broker) & / & /?view=agree → 200, ARCHITECTURE.md.
- [x] 23b. Cek visual di Chrome (desktop + lebar HP): klaster, chip, chart BPI sejajar candles (ASII: BPI merah Agu–Sep, hijau sejak Okt).
      Ditambah: kalau > 2 pola, baris riset digabung jadi 1 kalimat (ASII 5 pola → 1 baris). Pushed 9ddbe48.
- [x] 24. Laporan user: "?view=agree tidak terbuka" = tabel memang terfilter, tapi bagian atas sama → "see all" kini lompat ke
      `#stocks` (+ scroll-margin), kotak aktif diberi garis + "clear". Klaster jadi 4 kotak di grid KPI (4 kolom, 2 di ≤760px):
      + 📊 Volume surge (35) & 🏦 Broker net buy (86), view=surge/net. Dicek di Chrome. Belum push.

### Sedang dikerjakan: panel "Broker map" di /stock (permintaan user 7 Nov, poin dari /btw)
- [x] 25. `src/vg/web/brokermap.py`: % F/R/L beli & jual, top 5 net buyer/seller (+avg), clean buyer/seller (sisi lawan ≤ 5%),
      tektokan (dua sisi dalam 20%), semua butuh ≥ 1% nilai. HANYA `broker_flows_full` (lengkap); tanpa itu panel bilang terus terang.
- [x] 26. Panel "Broker map" di /stock setelah Executive summary; dicek Chrome (ASII: foreign 89% beli, retail 30% jual, clean buyer KZ).
      Data 6 Nov: clean buyer di 134/164 saham, clean seller 133, tektokan 137 (BBCA HD 18,68 M beli = 18,68 M jual). Pushed 33c5556.
- [x] 27. Sinkron 7 Nov: GitHub = WSL = clone Windows (33c5556). Clone Windows punya 1 commit lama yang tak pernah masuk GitHub
      (f0e9b34, 18 Okt: CLI exit codes, eod.sh failure summary, ruff sebagai gerbang CI) → disimpan di branch `windows-f0e9b34`
      (lokal + GitHub), main Windows disamakan. TODO nanti: tinjau isinya; gerbang ruff baru bisa setelah ~171 error lint lama dibereskan.

### Reminder Telegram
`vg remind-checkpoint` jalan otomatis di akhir setiap EOD (sekali per sesi): cek otomatis + langkah `- [ ]` dan bagian
"Menunggu keputusan user" dari hari TERBARU di file ini. Jadi: jaga dua bagian itu tetap benar. Kirim ulang manual: `vg remind-checkpoint --force`.

### Sudah selesai hari ini (commit)
- `2eb817c` eod.sh exec bit permanen di git (record_trades.sh juga dipulihkan) — **pushed**
- `d5abaa1` universe broker "sticky": liquid di salah satu dari 20 sesi terakhir (`VG_BROKER_LIQUID_LOOKBACK`), 173 → ~367 saham/hari — **pushed**
- `89b94a6` kolom **BPI 5 sessions** di `/` (`src/vg/web/bpi_window.py`)
- `3213199` CHECKPOINT.md ini
- `0999a36` badge ⚡ compression + 🏦 persistent net buyer (`src/vg/web/patterns.py`)
- `b2ffac1` recorder → `trade_lots_daily` (proxy iceberg, forward-only)
- Semua di atas **sudah di-push** (`d5abaa1..fab254e`, 7 Nov). Push berikutnya tetap hanya kalau user bilang.

### Sedang berjalan / setengah jadi
- (tidak ada) — isi lubang data broker 2026-10-12..11-06 SELESAI: 20/20 hari ok, 0 error, ~370 saham/hari;
  cakupan 5/5 sesi: 333 saham (sebelumnya 104). Log: `/home/vg/holefill-20261107.log`. Sengaja TANPA `vg compute` (B13).

### Menunggu keputusan user
- `is_confirmed()` di `src/vg/web/bpi_window.py` — aturan "akumulasi terkonfirmasi" (TODO user).
- Kuota arjum turun ke 1k/hari ≈ 6 Des 2026: perpanjang paket / turunkan `VG_BROKER_LIQUID_LOOKBACK` / matikan `collect-broker-full`.
- Senin 9 Nov: EOD pertama dengan universe baru + FREEZE_SINCE + tag v2 → cek hasilnya.
- Kandidat audit: angka lain yang memakai `price_bars.value` MENTAH (ambang liquid Rp5 M universe broker, `LIQUID_VALUE_IDR`
  di engine/eval, BPI `day_value`) ikut kena crossing pasar negosiasi → pertimbangkan pakai `regular_value()` juga. Belum dikerjakan.
