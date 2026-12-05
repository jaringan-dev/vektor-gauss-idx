# Mode observasi: aturan operasional sampai evaluasi forward pertama

Berlaku sejak 21 Nov 2026 sampai evaluasi forward PERTAMA (`FORWARD-REGISTER.md` §5: paling awal 15 Februari 2027; untuk 9 tag yang jam
forward-nya mulai ulang di amandemen A1, paling awal 1 Maret 2027). Ruleset yang berlaku: `2026-11-21.1`, sidik
`cc77e07df648af68ca3a2353f5ac85049282317d41182250299370318cb2921c` (`src/vg/ruleset.py`). Tujuannya satu: catatan forward
(`signal_snapshot` sejak `FREEZE_SINCE` = 2026-11-09) harus bisa dinilai apa adanya pada Februari, tanpa aturan yang bergeser di bawahnya.

Dokumen ini melengkapi `AGENTS.md` (cara kerja di repo), `FORWARD-REGISTER.md` (apa yang diuji dan kapan) dan `deploy/hermes/AGENTS.md`
(bot Telegram). Bila bertentangan, `FORWARD-REGISTER.md` menang.

## 1. Larangan selama observasi

Tidak boleh, kecuali lewat protokol darurat di bagian 4:

- Mengubah kode atau konstanta yang menentukan tag: `engine._classify`, `engine._components`, `engine.is_wash`, seluruh `vg.engine.scoring`,
  `vg.disclosure_rules`, `vg.sources.vektorgauss.foreign_bound_cohort` dan konstanta yang ikut di sidik (`ruleset.constants()`).
  `tests/test_ruleset_frozen.py` gagal bila ada yang berubah; jangan menempel sidik baru.
- Mengubah `src/vg/ruleset.py` (versi, riwayat, `FORWARD_RESTARTS`, `VERDICT_RETIRED`).
- Mengubah `src/vg/outcomes2.py` (cara return forward dihitung: entri VWAP t+1, penyesuaian harga acuan IDX, dividen) atau `engine.EVAL_SOURCE`.
- Membekukan praregistrasi sinyal EOD BARU, atau menambah tag baru ke engine. Ide baru ditulis sebagai draf `PRAREGISTRASI-*-DRAF.md`
  berlabel **Not tested** dan menunggu sesudah evaluasi pertama. Riset dingin di atas data yang sudah tersimpan (in-sample, sebelum
  2026-11-09) tetap boleh, asal tidak menyentuh baris `signal_snapshot` sejak 2026-11-09.
- Menulis, menghapus, atau "memperbaiki" baris `signal_snapshot` (tabelnya insert-only) atau menjalankan `vg compute` untuk sesi sejak
  2026-11-09 di luar EOD rutin.
- Membaca hasil forward per tag untuk memilih apa pun (tag mana dipertahankan, horizon, ambang). Halaman Track record boleh dibuka, tapi
  angka forward sebelum evaluasi pertama bukan dasar keputusan.

Yang tetap boleh: perbaikan pengumpulan data dan operasi (collector, backup, status, web, Telegram) selama tidak menyentuh daftar di atas;
setiap perubahan tetap lewat repo, test, commit, deploy (`AGENTS.md` §1-2).

## 2. Pemeriksaan otomatis

Semua dari `vg status` (Telegram pagi 08:00 WIB lewat `scripts/status.sh`, dan sesudah EOD) dan halaman `/health`. Yang dicek setiap pagi:

| Butir | Nama di laporan status | Hijau bila | Sumber |
|---|---|---|---|
| EOD semalam jalan | `Collectors` | semua koleksi harian untuk sesi terakhir punya run baik (`watch.DAILY`, termasuk `compute`, `backfill_outcomes`, `backfill_outcomes2`, `flag_signals`) | `run_log` |
| Riwayat broker (K7, deep backfill 00:10) | `Broker history (K7)` | run terakhir < 30 jam, status ok | `run_log` phase `broker_deep` |
| Edge inference semalam | `Edge inference (nightly)` | snapshot `edge_inference_v1` umurnya ≤ 4 hari | `analysis_snapshot` |
| Gerbang kualitas | `Quality gate` | tidak memblokir compute dalam 24 jam | `run_log` |
| Kesegaran data | strip `EOD` / `Prices` / `Broker` / `KSEI` | hijau | `freshness.py` |
| Disk | `Disk` | > 15% kosong | `df /` |
| Folder app | `App folder` | sama dengan git | `git status` |

Mingguan (Minggu 18:50 WIB, `scripts/weekly.sh`; dicek di laporan Senin pagi):

| Butir | Nama di laporan | Hijau bila |
|---|---|---|
| Backup terenkripsi | `Backup` | umur rilis `backup-*` ≤ 8 hari |
| Uji restore | `Collector: backup restore check` | tidak muncul (lolos ≤ 8 hari lalu). `skipped` (disk kurang) = WARN, `error` = BAD, `deferred` (backup hari kerja menunggu Minggu) diam |
| Snapshot riset | `Stop/target test`, `Edge analysis` | umur ≤ 10 hari |

Bulanan (setelah file KSEI bulan lalu tersimpan, biasanya tanggal 3-7):

| Butir | Nama di laporan | Hijau bila |
|---|---|---|
| Lag unduhan KSEI | `KSEI lag` | bulan terbaru tersimpan ≤ 7 hari setelah akhir bulan (`engine.KSEI_PUBLISH_LAG_DAYS`). Lebih dari itu: KSEI2 bisa membaca file sebelum terbit; catat di FORWARD-REGISTER sebagai temuan, jangan ubah aturannya |

Yang dilakukan pemilik bila ada butir merah atau kuning: baca pesan di laporan, lihat `/health`, lalu ikuti bagian 3 atau 4. Tidak ada
yang dibiarkan "nanti saja" lebih dari satu sesi bursa.

## 3. Gangguan biasa (data atau operasi)

- Collector gagal, relay rumah mati, kuota feed: perbaiki pengumpulannya, jalankan ulang koleksi untuk hari itu (rolling window EOD
  5 hari menyembuhkan sendiri). `compute` untuk sesi yang datanya datang terlambat menulis ke `signal_log`, tidak mengubah `signal_snapshot`
  yang sudah ada; tag yang baru muncul sesudah 08:00 WIB hari berikutnya memang tidak dihitung forward (`EVAL_SOURCE`). Itu benar, bukan
  kerusakan.
- Backup atau uji restore gagal: perbaiki dalam minggu yang sama; selama belum lolos, jangan menghapus dump atau backup lain.
- Disk menyempit: bersihkan `~/vg-scratch/` dan dump lama dulu; jangan menurunkan margin uji restore di bawah 5 GB.

## 4. Protokol darurat (perubahan yang menyentuh daftar di bagian 1)

Hanya bila sebuah bug membuat tag forward SALAH (bukan sekadar lemah), dan hanya dengan izin tertulis pemilik:

1. Tulis dulu buktinya (query, baris contoh, dampak per tag) di `FORWARD-REGISTER.md` sebagai amandemen bertanggal, sebelum kode diubah.
2. Pilih bentuknya: tag baru dengan tanggal mulai sendiri (aturan normal §1), atau amandemen di tempat dengan `ruleset.FORWARD_RESTARTS`
   (seperti A1). Jangan pernah mengubah aturan diam-diam.
3. Naikkan `RULESET_VERSION`, tambah baris `RULESET_HISTORY` dengan sidik baru, sebut versi dan sidik di `FORWARD-REGISTER.md`.
   `pytest` harus hijau, termasuk `tests/test_ruleset_frozen.py` dan `tests/test_ruleset_amendment_batch3.py`.
4. Integritas `signal_snapshot`: catat `count(*)` dan md5 baris sebelum dan sesudah deploy (seperti rerun 21 Nov 2026); keduanya harus
   sama. Hitung ulang sesi pra-freeze boleh (`vg compute --backfill ... 2026-11-06`), sesi sejak 2026-11-09 tidak.
5. Deploy di luar jendela EOD (18:45-21:30 WIB hari bursa), dengan backup folder app dan dump tabel sinyal di `~/vg-scratch/`.

## 5. Sesudah evaluasi pertama

Evaluasi dijalankan sekali menurut `FORWARD-REGISTER.md` §5-6 dan hasilnya ditulis apa adanya. Baru sesudah itu draf praregistrasi
(`PRAREGISTRASI-INTRADAY-FLOW-DRAF.md`, `PRAREGISTRASI-EVENT-KSEI-DRAF.md`, dan lain-lain) boleh dibekukan dan dokumen ini ditutup.
