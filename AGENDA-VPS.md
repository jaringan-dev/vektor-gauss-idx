# AGENDA VPS — pekerjaan tertunda dan lanjutan setelah migrasi ke Helipod

Dibuat **12 Nov 2026** (setelah cutover PC → Helipod, `RENCANA-MIGRASI-VPS.md` rev 4); diperluas dengan sisa pekerjaan audit Fase 0–12
(`/home/vg/vg-audit/research/`, di luar repo). Urut dari paling mendesak ke paling rendah.
Label: **[sebelum]** tertunda sebelum migrasi · **[sesudah]** muncul akibat migrasi · **[audit]** dari audit independen (BL-xx = backlog Fase 11).
Pemilik: **Kamu** / **Claude** / **Otomatis**. Pengingat tenggat dikirim ke Telegram oleh cron VPS (`deploy/vps/crontab`, `scripts/remind.sh`).

## Tingkat 1 — Kritis (12 Nov)
- [x] 0. [sesudah] `VG_DIGEST_TRADE_CALLS` di `.env` VPS masih `true` (salinan 10 Nov) → `false` (12 Nov 07:46), sesuai keputusan audit D1a. *(Claude, selesai)*
- [x] 1. [sesudah] Status 08:00 + recorder 08:55 pertama dari VPS (langkah feed arjum pertama di VPS). *(Otomatis; cek Claude 09:13)* **Selesai 12 Nov:** status 08:00 terkirim (`status.log` 08:01); recorder 08:55-16:05 merekam 1.270.371 transaksi, 0 duplikat, 0 ditolak (`run_log` `trade_record` ok).
- [x] 2. [sesudah] Relay + EOD live 19:15: **PC harus menyala 19:00–22:30**. *(Kamu: PC menyala; Claude cek 21:37)* **Selesai 12 Nov:** relay `tunnel up` 19:00:02; EOD 19:15:01-19:41:37 (26 mnt 36 dtk), 0 error, `run_log` 373 ok + 1 `no_data` wajar (halts), 0 OOM, `vg-web` + `healthz` 200, digest Telegram terkirim (2 pesan), BL-01 tercatat di `signal_snapshot` 12 Nov (2.430 baris, `2026-11-12.1`).
- [x] 3. [sesudah] Commit + push `CHECKPOINT.md` dan agenda ini ±21:53. *(Claude)* **Selesai 12 Nov malam** (commit `ae0f945` dan commit agenda berikutnya, lihat `git log`).
- [ ] 4. [sebelum] K7 `broker-deep` (±0,7 malam tersisa) jalan di VPS 00:10 Jumat. *(Otomatis; cek Claude 00:41)* Per 12 Nov 21:48: 90%, 78 dari 805 hari tersisa, ~11.149 panggilan; cek 00:41 sudah dijadwalkan (sesi Claude).

## Tingkat 2 — Tinggi (sampai Senin 16 Nov)
- [ ] 5. [sebelum] **Simpan salinan `backup.key`** di luar PC dan VPS (audit D4b). Tanpa kunci, semua backup terenkripsi tidak terbuka. *(Kamu)*
- [ ] 6. [sesudah] **Putar key arjum** (sempat tertempel di chat; masih ada di `.env` VPS Biznet); lalu perbarui `.env` VPS dan PC. *(Kamu di dashboard arjum, Claude memperbarui `.env`)*
- [ ] 7. [sesudah] Beban berat pertama di VPS: Minggu 15 Nov (EOD + `risk-eval` + `research`) dan Senin 16 Nov (digest mingguan + backup jatuh tempo). Pantau OOM; siapkan `VG_RESEARCH_WORK_MEM=64MB`. *(Claude)*
- [ ] 8. [sesudah] Hapus DB `vektorgauss_shadow` (6,3 GB) setelah EOD live stabil; membebaskan ruang untuk uji restore (butuh ±22 GB). *(Claude)*
- [ ] 9. [sesudah] Uji restore backup pertama dari VPS (`scripts/restore_check.sh`) setelah backup 16 Nov. *(Claude)*
- [ ] 10. [sesudah] Sisa uji: hapus `vektorgauss.pem` dari `OneDrive\Desktop`; cabut key relay + key arjum dari VPS Biznet; pastikan Biznet **tidak diperpanjang otomatis** (habis 11 Des). *(Kamu, Claude bantu)*
- [ ] 11. [audit+sesudah] **Dashboard kini publik di internet**: kerjakan BL-33 (matikan `/docs` dan `/openapi.json`, CSP, wajibkan `Origin`, batasi throttle) dan BL-07 (samarkan token di teks galat Telegram; token bot sudah ada di `eod.log`, kini juga di VPS, D3b tidak diputar). BL-42: commit `93086be` dan `CHECKPOINT.md` memuat alamat IP server di repo PUBLIK, padahal audit meminta host/alamat disamarkan (D19a); putuskan menyamarkan atau menerima. *(Claude; butuh perintah untuk BL-33/07)*

## Tingkat 3 — Sedang (tenggat keras sebelum ±17 Des, dan pekerjaan audit M0–M1)
- [ ] 12. [sebelum] Tuntaskan K7: `broker-deep` lalu `broker_illiquid` (±260 rb panggilan, keputusan 10 Nov) sebelum kuota arjum turun ±17 Des. **Per 20 Nov: K7 selesai (log VPS: 0 hari tersisa, broker utama dan illiquid).** *(Otomatis + Claude memantau)*
- [ ] 13. [sebelum] Pastikan seluruh arsip mentah arjum sudah terbackup sebelum ±17 Des (tidak bisa diambil ulang). *(Claude)*
- [ ] 14. [sebelum] **Keputusan kuota arjum** setelah ±17 Des (koreksi 20 Nov: dasbor arjum 17 Nov menulis "Berakhir dalam 30 hari", jadi plan habis ±17 Des, bukan 6 Des) (1.000/hari vs EOD ±37 rb): upgrade atau kurangi cakupan (mis. done-details off ≈ 750/hari). Putuskan ≤ 10 Des. *(Kamu)* **TAMBAHAN 12 Nov (dokumen WebSocket arjum, tab `wsdocs`): WebSocket berstatus BETA dan hanya untuk PENGGUNA BERBAYAR; akun yang tidak berbayar ditutup dengan kode 4403, dan recorder kita berhenti permanen pada kode itu. Jadi bila paket arjum turun ke gratis (±17 Des), rekaman running trade BERHENTI, bukan hanya kuota REST yang mengecil. Spesifikasi (format pesan, kode penutupan, batas) "bisa berubah tanpa pemberitahuan". Aliran WebSocket tidak memotong kuota REST.** Pastikan akunmu tetap berbayar sebelum ±17 Des.
- [ ] 15. [sesudah] **Perpanjang Helipod sebelum 9 Des** (saldo dompet Rp 0; cek auto-renew). Backup bonus Helipod berakhir 12 Des: lanjut Rp19.900/bln atau cukup backup GitHub. *(Kamu)*
- [ ] 16. [sebelum] Daftar libur bursa 2027 di `src/vg/tradeflow.py` (atau `VG_EXTRA_NON_TRADING_DAYS`) sebelum Januari. *(Claude)*
- [ ] 17. [sebelum+audit] Bersihkan PC: C: ±13–15 GB bebas; hapus `actions-runner` (2,1 GB; = **BL-06**, audit D5a) + dump lama (±2,3 GB), padatkan vhdx WSL, hentikan Postgres WSL setelah VPS stabil. **Jangan hapus WSL sebelum menyalin `/home/vg/vg-audit/` (56 MB, tidak ikut backup, audit D17c).** *(Butuh izin Kamu)*
- [~] 18. [audit M0] **Pengaman cepat** (butuh perintah eksplisit; izin ada lewat D18c): BL-02 pulihkan CI (merah sejak 10 Nov 17:12, penyebab belum diketahui; cek apakah push `93086be` juga merah) → BL-03 bawaan `digest_trade_calls=False` di kode + hapus kata aksi → BL-23 `VG_FORWARD_SINCE` salah format = galat + lengkapi `.env.example` → BL-14 perbaiki ATR dan tolak rencana harga jarak stop > 25%. **BL-24 (`vg --help`, `%` di `__main__.py:73`) SUDAH SELESAI** di commit `93086be`. *(Claude)* **STATUS 12 Nov siang: SELESAI dan sudah DI-DEPLOY ke VPS.** PR #1 digabung (`b700003`) + dua perbaikan (`dab4e6d`: tes Telegram tidak boleh mengirim pesan nyata; `b7e5025`: koreksi alasan BL-14). CI di `main` hijau 3 kali berturut-turut (BL-02 tuntas). **Koreksi BL-14:** baris tanpa transaksi di data IDX tercatat high = low = 0, jadi ATR lama justru TERLALU TINGGI untuk saham jarang (DUTI 1.476 -> 129); dari 832 saham, 812 tidak berubah, 18 turun, 2 menjadi kosong (< 10 hari transaksi); hitung ulang independen cocok. BL-06 sebagian: layanan + folder runner di PC menunggu izin hapus.
- [~] 19. [audit M1] **Validitas keluaran**: BL-01 bekukan aturan sinyal + daftarkan uji forward (uji forward beku sudah berjalan sejak 9 Nov; **jangan ubah aturan sinyal di tengah**, evaluasi paling cepat ±Feb 2027) → BL-04 sembunyikan tag berukuran cacat → BL-05 gerbang promosi baru → BL-09 bersihkan klaim dan bahasa → BL-11 digest jujur soal kesegaran dan abstain. *(Claude, setelah perintah)* **STATUS 12 Nov malam: BL-01 DI-MERGE (PR #2 -> `main` `b8145f3`) dan SUDAH di-deploy ke VPS (12 Nov ±11:00) + TERVERIFIKASI di EOD live 19:15: `signal_snapshot` 12 Nov 2.430 baris `2026-11-12.1`, hash `e8eecae4fae9...`. [Catatan siang di bawah ini sudah usang: "BELUM di-deploy".]**  *(teks lama:)* **STATUS 12 Nov siang: BL-01 DI-MERGE (PR #2 -> `main` `b8145f3`, CI hijau 3.12) tetapi BELUM di-deploy ke VPS** (VPS belum punya `ruleset.py`; saat deploy, `vg init-db` menambah 2 kolom `signal_snapshot` dan `compute` mulai mencatat id aturan). Berisi `src/vg/ruleset.py` (versi `2026-11-12.1`, sidik jari), tes CI pembekuan, `FORWARD-REGISTER.md`. **[DRAF] panjang blok bootstrap di register perlu ditinjau user/reviewer kedua.** BL-04, BL-05, BL-09, BL-11 belum dimulai.
- [ ] 20. [audit] **Keputusan Kamu D20–D24**: model penjualan (D20), mulai konsultasi hukum dan permintaan lisensi IDX/KSEI/vendor sekarang atau tunda (D21, auditor menyarankan sekarang), reviewer kedua (D22), tinjau ulang risiko yang diterima D10b/D14b (D23, ya), urutan kerja M0→M3 (D24). *(Kamu)*
- [ ] 21. [audit+sesudah] **Perluas audit ke VPS**: audit mengecualikan VPS (D8) padahal kini host produksi; minta tinjauan Fase 7/8 untuk Helipod (SSH, ufw, token `gh`, kunci backup, kebocoran di log). *(Kamu memutuskan, Claude melaksanakan)*

## Tingkat 4 — Rendah (rapikan / jangka panjang)
- [ ] 22. [sesudah] Kurangi ketergantungan relay pada PC rumah (perangkat selalu menyala: Raspberry Pi / HP lama / proxy residensial). *(Kamu memutuskan)*
- [ ] 23. [sesudah] Reboot manual berkala saat kernel/libc diperbarui (unattended-upgrades tidak me-reboot), jendela 16:10–18:55 atau 22:30–00:05. *(Claude)*
- [ ] 24. [sesudah] Kecilkan izin token `gh` (kini `gist`, `read:org`, `repo`, `workflow`). *(Kamu/Claude)*
- [ ] 25. [sesudah] Hapus key lama `vg_helipod` dari VPS setelah 1–2 minggu stabil (jalur rollback). *(Claude)*
- [ ] 26. [sebelum+audit] EOD andal: status akhir SUCCESS/DEGRADED/FAILED di Telegram (butir 5 CHECKPOINT) + alarm bila relay mati = **BL-10** (state per langkah di `run_log`, ulang otomatis langkah gagal; juga menjawab T31: 10 run EOD yang tidak selesai) dan BL-41 (catat tingkat blokir IDX/kegagalan feed sebagai metrik). *(Claude)*
- [ ] 27. [sesudah] Dokumen usang: `PHONE-ACCESS.md`, bagian lama `RENCANA-MIGRASI-VPS.md`, `LAPORAN-UJI-VPS-20261112.md` (memuat IP, tidak di-commit). *(Claude)*
- [ ] 28. [audit M2] **Titik-waktu dan keandalan**: BL-12 (komponen beku saat tag ditangkap), BL-18 (tag rilis tiap deploy + prosedur rollback tertulis: relevan karena sekarang deploy ke VPS), BL-17 (cadangkan lalu hapus tabel yatim; `schema.sql` = DB hidup), BL-21 (paket serah-terima reviewer kedua). *(Claude)*
- [ ] 29. [audit M3] **Data dan struktur pasar**: BL-08 hukum dan lisensi data (XL, jalur terpanjang, paralel sejak awal, tergantung D20/D21), BL-13 ukuran broker yang benar, BL-16 aksi korporasi, BL-19 gerbang kualitas data, BL-15 universe yang bisa diperdagangkan, BL-25 sumber dan lisensi per baris, BL-26 struktur pasar, BL-20 peringkat dan tag tidak menyesatkan, BL-27 satu simulator biaya, BL-22 laporan forward (bermakna setelah ±Feb 2027). *(Claude, setelah M2)*
- [ ] 30. [audit M4] **P2/P3** (BL-28…BL-44): observabilitas, performa `compute` (hapus N+1), lockfile + `pip-audit` di CI (belum pernah dijalankan), satu kunci bersama untuk penulis tabel sinyal (K7/EOD), lint jadi gerbang CI, pecah `main`/`collect.py`, tes integrasi, index tak terpakai, `SECURITY.md`, data dictionary + runbook pemulihan, dokumen peta pasar. *(Claude, setelah M3)*
- [ ] 31. [audit] **Pertanyaan teknis terbuka** (`OPEN_QUESTIONS.md`, 18 butir): T30 (penyebab CI merah), T31 (10 run EOD tidak selesai), T27 (apakah halaman menampilkan `BROKER-ASING-DIST` sebagai PASS), T16, T20 (jadwal berkas KSEI), T28 (definisi resmi kolom asing IDX), T8, T21. Belum diperiksa: isi pesan digest yang benar-benar terkirim (apakah kata aksi sudah hilang), `pip-audit`; hipotesis `BANDAR-CANDIDATE` mungkin milik saham HSC. *(Claude)*

- [x] 32. [sesudah] **`/stalker` ±200 detik saat cache dingin** (12 Nov: 1.738 dtk sebelum ANALYZE, 4,6 dtk saat cache hangat, ±200 dtk setelah reboot; hit rate Postgres 24%; `broker_levels` 3,4 GB lebih besar dari cache VPS 4 GB; panggilan berikutnya 0,01 dtk dari cache aplikasi). Selidiki query/indeks halaman itu, pemanasan cache, atau naik RAM (VPS D 8 GB). *(Claude)* **SELESAI 12 Nov ±11:00: perbaikan satu-agregat (`bde0b4a`) di-deploy ke Helipod atas izin eksplisit user; `/stalker` panggilan pertama 11,8 dtk (sebelumnya >200 dtk), 99 broker identik; cadangan `~/vg-src-before-m0/stalker.py.before-fix`.**

## Status audit (fase)
Fase 0–12 **selesai**, disetujui (Fase 7 dalam lingkup terbatas; Fase 12 menunggu reviewer kedua dan D20–D24). 115 temuan; **tidak ada perbaikan kode dari audit yang diterapkan** kecuali `VG_DIGEST_TRADE_CALLS=false` (D1a), penghapusan tiga rilis backup lama + satu tag (D2a), dan BL-24 (lewat migrasi ini).
Risiko yang sudah diterima kamu (tidak diangkat lagi kecuali untuk due diligence penjualan): D3b token bot tidak diputar, D10b password DB `vg` dan izin 644, D14b uji restore ditunda, D17c folder audit tidak dibackup, D8 VPS di luar lingkup, D15 disk ditangani kamu.
Butir backup lama di `CHECKPOINT.md` (backup harian, enkripsi, uji restore berkala) sudah dikerjakan 10 Nov; hanya centangnya yang usang.

## Pengingat Telegram (cron VPS, `deploy/vps/crontab`)
| Tanggal | Isi |
|---|---|
| 14 Nov 09:00 | backup.key, putar key arjum, hapus `vektorgauss.pem` (butir 5, 6, 10) |
| 16 Nov 08:05 | backup mingguan jatuh tempo + uji restore (butir 7, 9) |
| 20 Nov 09:00 | kemajuan K7 dan arsip, bersih-bersih C: PC, keputusan D20–D24 (butir 12, 13, 17, 20) |
| 10 Des 09:00 | putuskan kuota arjum (butir 14) |
| 5 Des 09:00 | perpanjang Helipod, top up dompet (butir 15) |
| 17 Des 09:00 | plan arjum berakhir, kuota turun ke 1.000/hari; pastikan K7 dan arsip selesai |
| 9 Des 09:00 | Biznet habis 11 Des (cegah auto-renew); backup bonus Helipod 12 Des |
| 20 Des 09:00 | tambah libur bursa 2027 (butir 16) |

Cron berulang tiap tahun pada tanggal yang sama (pesan tahun depan aman diabaikan); hapus barisnya dari crontab setelah lewat.
