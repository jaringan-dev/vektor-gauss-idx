# Arsitektur Vektor Gauss

Dokumen ini adalah peta sistem: dari mana data datang, siapa yang mengumpulkan, di tabel mana disimpan, siapa yang mengolah, dan
halaman atau laporan mana yang menampilkannya. Diagram memakai Mermaid, jadi tampil langsung di GitHub dan di sebagian besar editor.

> **Dijaga oleh tes.** `tests/test_architecture_doc.py` gagal bila ada perintah `vg`, tabel database, atau halaman web yang belum
> disebut di sini. Menambah salah satunya berarti menambah barisnya di dokumen ini (lihat "Cara memperbarui" di bawah).

Dokumen lain yang lebih dalam: [README.md](README.md) (cara pakai), [ARSITEKTUR-DATA-v1.md](ARSITEKTUR-DATA-v1.md) (prinsip data),
[PRINSIP-DATA.md](PRINSIP-DATA.md), [HANDOFF.md](HANDOFF.md) (riwayat sesi), [ROADMAP.md](ROADMAP.md), [INVENTARIS-DATA-DB.md](INVENTARIS-DATA-DB.md).

## 1. Gambaran besar

```mermaid
flowchart TB
  subgraph SRC["Sumber data"]
    IDX["IDX<br/>harga, indeks, pengumuman<br/>(Tier 0, curl_cffi, IP residensial)"]
    KSEI["KSEI<br/>kepemilikan bulanan, jadwal CA"]
    FEED["Feed arjum (Tier 3)<br/>REST + WebSocket"]
  end
  subgraph COL["Kolektor (Python, perintah vg)"]
    EOD["EOD harian<br/>scripts/eod.sh"]
    BRK["Broker feed<br/>ringkasan, tabel penuh, K7 deep"]
    REC["Recorder trade<br/>WebSocket per menit"]
    DISC["Filing dan PDF<br/>parse formulir KSEI"]
  end
  subgraph DB["PostgreSQL 16"]
    MKT["Pasar<br/>price_bars, index_bars"]
    OWN["Kepemilikan<br/>ownership_monthly, filing, CA"]
    BRKT["Broker<br/>broker_flows (top-20)<br/>broker_flows_full (semua)"]
    SIG["Sinyal<br/>signal_components, signal_log"]
  end
  subgraph PROC["Pengolah"]
    GATE["Quality gate"]
    ENG["Engine compute<br/>komponen, tag, skor"]
    EVAL["Evaluasi<br/>outcome, edge, forward-test"]
    RES["Riset<br/>CI, stop/target, paper"]
  end
  subgraph OUT["Keluaran"]
    WEB["Dashboard web<br/>FastAPI :8787"]
    TG["Telegram<br/>digest dan status"]
    BAK["Backup mingguan<br/>pg_dump ke GitHub release"]
  end
  subgraph OPS["Operasi dan pemantauan"]
    SCH["cron di VPS Helipod"]
    MON["vg.watch + vg.status"]
    HC["Healthcheck, CI"]
  end
  IDX --> EOD
  KSEI --> EOD
  KSEI --> DISC
  FEED --> BRK
  FEED --> REC
  EOD --> MKT
  EOD --> OWN
  DISC --> OWN
  BRK --> BRKT
  REC --> MKT
  MKT --> GATE --> ENG
  OWN --> ENG
  BRKT --> ENG
  ENG --> SIG
  SIG --> EVAL --> RES
  SIG --> WEB
  MKT --> WEB
  BRKT --> WEB
  OWN --> WEB
  EVAL --> TG
  SIG --> TG
  DB --> BAK
  SCH -. menjalankan .-> EOD
  SCH -. menjalankan .-> BRK
  SCH -. menjalankan .-> REC
  MON -. mengawasi .-> COL
  MON --> TG
```

Prinsip yang membentuk bentuk ini:

- **Aturan, bukan model AI.** Semua tag dan skor dihitung dengan aturan yang bisa dibaca dan diulang; tidak ada LLM di dalam sistem.
- **Forward-test.** Sinyal sebelum `VG_FORWARD_SINCE` adalah in-sample; yang sesudahnya dinilai terpisah. Kode yang menyentuh data
  sebelum tanggal itu menolak menyentuh sesudahnya (contoh: `vg backfill-wash`).
- **Idempotent.** Semua kolektor memakai upsert dan melewati data yang sudah ada, jadi menjalankan ulang aman dan tidak memakai kuota ulang.
- **Sumber bertingkat.** Tier 0 = IDX langsung, Tier 3 = feed pihak ketiga. Feed hanya melengkapi atau menjadi cadangan, tidak menimpa Tier 0.
- **VPS master, IDX lewat IP rumah.** Semua kolektor berjalan di VPS Helipod (cron). IDX memblokir IP cloud, jadi lima request IDX harian keluar lewat relay `ssh -R` dari PC rumah (IP residensial). Sejak cutover 12 Nov 2026 PC hanya relay dan standby.

## 2. Jadwal dan urutan kerja

```mermaid
flowchart LR
  subgraph EODJ["EOD 18:45 WIB (scripts/eod.sh, satu kunci flock)"]
    A["1 Harga dan indeks<br/>IDX + cadangan feed"] --> B["2 Filing dan halts<br/>KSEI, aksi korporasi"]
    B --> C["3 Gate + skor tahap 1<br/>compute 5 hari"]
    C --> D["4 Broker<br/>ringkasan + tabel penuh<br/>+ done details"]
    D --> E["5 Skor tahap 2<br/>tag BROKER-* masuk"]
    E --> F["6 Laporan<br/>outcome, paper, digest, status"]
  end
```

| Pekerjaan | Kapan | Perintah / skrip | Catatan |
|---|---|---|---|
| EOD | 18:45 WIB, cron tiap hari tetapi hanya berjalan di hari bursa | `scripts/eod.sh` | cron VPS (`deploy/vps/crontab`); akhir pekan dan hari libur bursa dilewati oleh `scripts/_trading_day_guard.sh` → `vg is-trading-day` (daftar libur di `tradeflow.py`, tambahan lewat `VG_EXTRA_NON_TRADING_DAYS`; `VG_EOD_FORCE=1` memaksa jalan; ping healthcheck tetap dikirim); menunggu relay rumah sampai 30 menit; kunci `flock` mencegah tumpang tindih; sebelum baris `----- done` ada satu baris `-- EOD summary:` yang menyebut langkah INTI yang gagal (`run_or_alert`, gerbang kualitas; langkah `|| true` tidak dihitung), dan skrip keluar dengan kode 1 bila ada (setelah sinkron replika; cron mengabaikannya) |
| Peringatan relay | 18:35 WIB, Sen-Jum | `scripts/relay_check.sh` | cron VPS; Telegram bila port relay belum terbuka (diam di hari libur); tanpa permintaan IDX atau feed |
| EOD ulang otomatis | cron tiap 10 menit; mulai (rerun) hanya 19:00-22:59 atau 00:30-06:59; 07:00-18:29 hanya melapor sekali (Telegram + `eod_retry.log`) bila relay tersambung tetapi sesi kemarin belum punya harga IDX, tanpa menjalankan EOD (sinyal beku harus sebelum 08:00); selama relay mati dan harga belum ada, satu baris log per jam | `scripts/eod_retry.sh` → `vg idx-price-stored` → `scripts/eod.sh` | cron VPS; hanya bila sesi terakhir tidak punya harga IDX (Tier 0), relay tersambung, EOD dan job collect lain tidak berjalan; maks 2 kali per sesi (`~/.cache/vg/eod-retry-<tanggal>`); `VG_EOD_RERUN_FOR`: tanpa digest mingguan, dan setelah tengah malam tanpa market cap/peringkat/screener (tersimpan bertanggal hari ini). Jam di luar itu tidak dimulai (backfill 00:10; sinyal harus tercatat sebelum 08:00). Relay PC hanya Sen-Jum 18:30-21:00 kecuali jendelanya diperlebar |
| Pekerjaan mingguan | 18:50 WIB, Minggu | `scripts/weekly.sh` | backup bila jatuh tempo, `risk-eval`, `research` (dulu menumpang EOD hari Minggu); hanya database, tanpa IDX dan tanpa kuota feed |
| Kepemilikan KSEI | tiap hari, sampai file bulan lalu masuk | `vg collect-ownership --pending` (di dalam EOD) | tidak mengunduh apa pun setelah file bulan lalu tersimpan |
| Free float (LBRE) | tiap hari | `vg collect-free-float --recent 10` (di dalam EOD) | pengumuman yang sudah tersimpan dilewati; ramai hari ke-5 s/d 12 tiap bulan |
| Backfill broker dalam (K7) | 00:10 tiap malam | `scripts/deep_backfill.sh` → `vg broker-deep` | cron VPS; terbatas budget panggilan harian (`VG_DEEP_BUDGET`) dan berjalan paralel (`VG_DEEP_WORKERS`) |
| Recorder trade | 08:55, Sen-Jum | `scripts/record_trades.sh` → `vg record-trades` | cron VPS; melewati hari libur bursa |
| Status pagi | 08:00 harian | `scripts/status.sh` → `vg status` | cron VPS; bisa memberi tahu bila EOD tidak jalan |
| Backup | tiap pagi bila jatuh tempo (6 hari), lewat `status.sh`; juga Minggu di EOD | `scripts/backup.sh --if-due` | `pg_dump` + artefak mentah BARU (inkremental), dienkripsi gpg AES256, ke GitHub release (`backup-*` 8 terakhir; `artifacts-*` tidak pernah dihapus). Kunci `~/.config/vg/backup.key` (simpan salinan di luar VPS dan PC). Cek ruang disk dulu |
| Uji restore | SETIAP backup (sejak 21 Nov 2026; dulu backup pertama tiap bulan); tidak pernah DIMULAI Senin-Jumat 07:00-16:45 WIB (exit 4, `run_log` 'deferred') dan bila disk kurang (exit 3, 'skipped'): dump diparkir di `~/.local/state/vg/`, dicek `weekly.sh` hari Minggu (`--pending`, margin disk `VG_RESTORE_MIN_FREE_GB=5`) | `scripts/restore_check.sh` | restore ke DB `vg_restore_check` (~5 menit untuk DB 9,9 GB); jumlah baris dinilai terhadap hitungan SAAT DUMP (`<dump>.counts`), tanpa file itu kedua sisi dipotong di tanggal dump; sampel sha256 arsip; output juga ke `~/restore_check.log`; password lewat `PGPASSWORD`, tidak di argumen. Status (`watch.PERIODIC`): 'error' = BAD, 'skipped' = WARN, 'deferred' diam; tanpa lolos > 8 hari = WARN, > 15 hari = BAD |
| Dashboard | selalu hidup | `vg-web.service` → `vg serve` di VPS | Port 8787 di belakang Caddy (`https://vektorgauss.biz.id`); kata sandi wajib (`VG_WEB_PASSWORD`) untuk login superadmin di `/login`; pengunjung lain melihat situs publik; `/healthz` untuk cek |
| Salinan ke VPS (tidak dipakai lagi) | dulu setelah EOD `done` | `scripts/sync_replica.sh` | Hanya bila `VG_REPLICA_SSH` diisi; di VPS-master tidak diisi, jadi tidak jalan. Dipertahankan untuk rollback |
| Relay IDX rumah (satu-satunya Task PC yang tersisa) | Sen–Jum 18:30–21:00 (Task dipicu 18:30; jendela dari `start`/`end` di `relay.conf` di PC, dicek 4 Des 2026) | Task Windows `VektorGauss-Relay` → `C:\Users\NUC 11ATKC4\vg-relay\relay.ps1` (`ssh -R 127.0.0.1:1080` ke VPS) | VPS memakai `VG_IDX_PROXY=socks5h://127.0.0.1:1080` untuk 5 request IDX/hari (EOD 18:45); tunnel dibuka ulang bila putus; di luar jendela port 1080 mati; key khusus dibatasi `permitlisten` 127.0.0.1:1080 (port lain, mis. relay 1081 untuk backfill LBRE, memakai key login) |
| EOD bayangan (VPS, uji coba sebelum cutover) | 19:25 Sen–Jum | `deploy/vps/crontab.shadow` → `VG_EOD_MODE=shadow scripts/eod.sh` ke DB `vektorgauss_shadow` | Tanpa kuota feed, Telegram, backup, replica; dibandingkan pagi hari dengan `scripts/compare_shadow.sh` |
| Setup server | sekali / idempoten | `scripts/provision_vps.sh user@host [--cron prod\|shadow] [--harden]` | TZ, swap, paket, tuning Postgres, ufw, fail2ban, logrotate, unit systemd/Caddy |

GitHub Actions hanya tinggal `.github/workflows/ci.yml` (tes dan lint). Workflow `eod.yml` dan runner self-hosted dihapus 12 Nov 2026
(audit BL-06; runner tidak pernah stabil di WSL2 dan terdaftar ke akun yang sudah ditangguhkan). Penjadwal EOD adalah cron di VPS
(`deploy/vps/crontab`), bukan Windows Task Scheduler.

Keempat skrip yang dijalankan cron (`eod.sh`, `deep_backfill.sh`, `record_trades.sh`, `status.sh`) memuat `scripts/_detach.sh`
sebagai langkah pertama: pekerjaan dijalankan ulang di sesi baru (`setsid -w`, SIGHUP diabaikan), jadi tidak mati bila sesi SSH
ditutup. (Pada masa PC master, penyebab EOD 8 Nov mati adalah jendela konsol wsl.exe yang ditutup.)

**VPS Helipod = MASTER (cutover 12 Nov 2026, `RENCANA-MIGRASI-VPS.md` revisi 4).** VPS menjalankan semua: kolektor feed dan KSEI,
compute, Telegram, backup, dan dashboard publik `https://vektorgauss.biz.id` (Caddy `deploy/vps/Caddyfile` → `vg serve`,
`deploy/vps/vg-web.service`, wajib `VG_WEB_PASSWORD`). Jadwalnya `deploy/vps/crontab`; app di `~/vektor-gauss` (user `ubuntu`),
log EOD di `/home/ubuntu/eod.log`. Database `vektorgauss`; `vektorgauss_shadow` hanya sisa uji coba EOD bayangan.

**PC rumah = relay IDX + standby.** Hanya Task `VektorGauss-Relay` yang aktif (IDX memblokir IP datacenter, jadi lima request IDX
harian keluar lewat `ssh -R` dari IP rumah; baris "Relay IDX rumah" di atas). Empat Task lama (EOD, Status, DeepBackfill,
TradeRecorder) harus tetap nonaktif: feed hanya mengizinkan satu koneksi WebSocket dan satu kuota harian per akun. Rollback:
`Enable-ScheduledTask` untuk keempat Task di PC dan `crontab -r` di VPS (`deploy/vps/README.md`).

## 3. Sumber data dan kolektor

| Sumber | Modul | Perintah `vg` | Menulis ke |
|---|---|---|---|
| IDX Stock Summary | `sources/idx.py` | `collect-price` | `price_bars`, `trading_calendar` |
| IDX Index Summary | `sources/idx.py` | `collect-index` | `index_bars` |
| IDX pengumuman (halts, filing) | `sources/trading_halt.py`, `sources/disclosure.py` | `collect-halts`, `collect-disclosure` (berhenti pada penolakan IDX pertama, HTTP 403/429 pada daftar atau PDF, atau 5 unduhan PDF gagal berturut-turut: hari itu tercatat `blocked`, hari berikutnya tidak diminta, kode keluar 2; baris laporan hari itu tetap disimpan dan PDF yang kurang diambil pada run berikutnya) | `trading_halts`, `disclosure_filings` |
| PDF formulir KSEI | `sources/disclosure_pdf.py` | `parse-disclosure` | `disclosure_holdings` |
| KSEI kepemilikan bulanan | `sources/ksei.py` | `collect-ownership` (`--pending` tiap hari), `ownership` | `ownership_monthly` |
| Free float riil (LBRE bulanan emiten) | `freefloat.py` (pengumuman BEI "Registrasi Pemegang Efek", PDF templat BEI) | `collect-free-float` (`--recent` tiap hari, `--backfill`) | `free_float_monthly` (dipakai `FLOAT2-ASING-PADAT`). Jumlah pemegang: `holders_sid` (pemilik SID bulan ini, templat baru) dan `holders`, `holders_prev`, `holders_basis` (dua bulan dari laporan yang SAMA; basis `pemilik_sid` atau `jumlah_pemegang_saham` untuk templat lama, yang berganti antara Jan dan Jun 2026; jangan membandingkan level lintas basis) |
| KSEI jadwal aksi korporasi | `sources/ksei.py` | `collect-corpactions`, `detect-ca` | `corp_actions` |
| Data perusahaan dari feed arjum (Tier 3; 26 Nov 2026): market cap + saham beredar seluruh pasar, laporan keuangan, transaksi insider, peringkat harian, daftar screener feed | `sources/arjum_company.py` (file sendiri: `sources/vektorgauss.py` masuk sidik ruleset), `arjum_collect.py` | `collect-market-cap` (±20 permintaan/hari, 50 saham per halaman), `collect-movers` (4, sesudah penutupan), `collect-screener` (1); backfill: `collect-financials` (1 permintaan per saham dan jenis laporan, sampai 40 periode), `reparse-insiders` (membaca ulang halaman insider dari arsip mentah dengan parser sekarang dan menambah baris yang belum ada; tanpa permintaan ke feed; hanya menghitung tanpa `--apply`), `collect-insiders` (`--mode first/rest/updates`, 15 baris per halaman; baris tanpa nama dari feed disimpan sebagai `(no name given)`, hanya baris tanpa tanggal yang tidak dipakai; `rest` membaca satu saham halaman demi halaman dalam satu kunjungan sampai lengkap atau anggaran habis, dan halaman yang dijawab tanpa baris terbaca dilewati dan dicatat, tidak diminta ulang selamanya) Backfill: satu per waktu (`runlock`), tidak 18:45-21:30 WIB, batas harian dari `feed_call_log` (1.000 sampai 17 Des 2026, lalu 100; `VG_COMPANY_DAILY_CAP`), berhenti pada jawaban diblokir pertama; `--plan` tidak memanggil | `market_cap_daily`, `financial_statements` (akun apa adanya, `quarter` 0 = tahunan) + `financial_no_data` (jawaban kosong feed diingat 90 hari supaya tidak diminta ulang tiap run), `insider_trades` + `insider_fetch_state`, `feed_movers_daily`, `feed_screener_daily` (hanya kode dan nama; ringkasan/"potensi" feed disimpan di arsip mentah saja). Dibaca halaman web saja; tidak dibaca engine/ruleset/outcomes2 |
| Daftar resmi HSC (kepemilikan terkonsentrasi tinggi, BEI + KSEI, sejak 2 Apr 2026) | `sources/hsc.py` (halaman BEI, state Nuxt dibaca tanpa menjalankan JS), `hsc.py` | `collect-hsc` (tiap EOD; seluruh riwayat dalam 1 panggilan) | `hsc_events` (ADD/REMOVE per pengumuman → daftar di tanggal mana pun). HANYA penanda risiko: badge `HSC` di setiap tautan ticker (`_macros.html` `ticker`/`hsc_badge`, global Jinja `hsc_info`, cache 10 menit), dropdown cari, kartu movers, judul halaman saham. Tidak ada tag/sinyal/forward-test yang membacanya. 10 Nov: 89 baris → 83 saham (= angka resmi; GetAnnouncement melewatkan TCPI) |
| Pengumuman aksi korporasi dari BEI (buyback, public expose, stock split/reverse split, RUPS, penambahan modal; hanya judul, tanggal, tautan PDF; isi PDF tidak dibaca) | `sources/idx_events.py` (kata kunci + `classify`), `corpevents.py` | `collect-corpevents` (tiap EOD `--days 5` lewat relay, best-effort; `--backfill START END` dipotong per 31 hari) | `corp_events` (no_pengumuman, ticker, tanggal, jenis, judul, URL PDF, node mentah). Panel "Corporate actions and announcements" di `/stock` dan sel serta daftar bulanan di `/calendar` (tanggal = hari pengumuman, bukan hari rapat). Tidak dibaca engine/sinyal |
| Pemegang saham di atas 1% (data KSEI, diterbitkan BEI bulanan sejak 3 Mar 2026; halaman "Data Kepemilikan Saham", state Nuxt sama dengan halaman HSC) | `sources/holders1pct.py` (daftar file + pembaca XLSX dengan `zipfile`/XML, tanpa pustaka spreadsheet), `holders1pct.py` | `collect-holders1pct` (tiap EOD setelah `collect-hsc`, lewat relay; 1 baca halaman per hari, workbook hanya untuk bulan baru; `--refetch` mengganti semua) | `holders_1pct` (satu baris per baris workbook: investor, klasifikasi, pengendali/afiliasi (kolom ada sejak Nov 2026, dari LBRE bulan sebelumnya), lokal/asing, scrip, scripless, total lembar, persen, URL + sha256 workbook). Hanya panel "Shareholders above 1%" + "Changes since" + baris "Largest holder" di `/stock` (`stock.holders1pct_view`, `stock.holders_changes`, dicocokkan per nama). Tidak dibaca engine/sinyal. 22 Nov 2026: 9 file 27 Feb s/d 30 Okt 2026, ±7.150 baris/961 saham per bulan |
| Feed: riwayat harga (cadangan) | `sources/vektorgauss.py` | `collect-price-history` | `price_bars` (tidak menimpa IDX) |
| Feed: broker summary (top-20 net beli) | `sources/vektorgauss.py`, `collect.py` | `collect-broker-summary`, `broker-deep` | `broker_flows`, `broker_levels` |
| Feed: broker summary lengkap (`all_data=true`) | `brokerfull.py` | `collect-broker-full` (`--sessions N --budget C`; `--liquid-first` = hanya watchlist, holdings, dan saham likuid hari itu, untuk backfill riwayat sebelum nama sticky/radar; `--plan` baca-saja) | `broker_flows_full` |
| Riwayat `broker_flows_full` | sejak 2 Jan 2026 lengkap untuk seluruh universe (backfill 3 Des 2026, 66.327 panggilan, 0 gagal); setelah backfill, restart `vg-web` agar cache halaman terbaca ulang | `collect-broker-full --liquid-first` lalu tanpa flag | - |
| Feed: riwayat broker saham TIDAK likuid (yang tak pernah diambil K7; > Rp0,1 M per hari, sejak 2023) | `brokerfull.py` (`plan_illiquid`, `backfill_illiquid`) | `broker-illiquid` (dijalankan `deep_backfill.sh` dengan sisa budget K7; berhenti sendiri bila drive host < 10 GB) | `broker_flows_full` (tabel lengkap + arsip mentah). Keputusan user 10 Nov sebelum kuota feed turun ≈ 6 Des: ±260k panggilan. Tidak dibaca engine/sinyal |
| Feed: inventori broker | `collect.py` | `collect-broker-inventory` | `broker_inventory` |
| Feed: done details (HAKA/HAKI) | `collect.py` | `collect-done-details` | `done_by_price` |
| Penghitung panggilan feed | `feedcalls.py` (semua permintaan REST ke feed lewat `feedcalls.get`; percobaan ulang ikut dihitung) | `feed-calls [--days N]` | `feed_call_log` (per hari WIB, perintah, endpoint). Setiap perintah `vg` mencetak satu baris `feed calls: N (M failed) - ...` di akhir (masuk log EOD) dan menambah barisnya. Mulai terhitung sejak deploy; WebSocket recorder dan server web tidak dihitung |
| Feed: running trade (WebSocket) | `tradeflow.py` | `record-trades` | `trade_flow_1m`, `trade_lots_daily` (hitungan fill ≥ 50 lot per harga/ukuran/sisi untuk proxy iceberg; forward-only sejak 2026-11-07), `trade_tape` (tiap transaksi: ring 60 menit + yang ≥ Rp 500 jt permanen; ditulis tiap 2 dtk, terpisah dari baris menit, kegagalannya tidak menyentuh baris menit) |
| Recorder vs done-details | `flow_check.py` | `compare-flow` | baca `trade_flow_1m` + `done_by_price`; hanya saham-hari lengkap (≥ 95% volume reguler) yang dinilai; hasilnya juga di Telegram checkpoint |
| Koreksi harga | `repair.py`, `adjust.py` | `repair-prices`, `compute-adj`, `adj-report` | `adj_factor`, `price_adj` |

Dua tabel broker sengaja terpisah. `broker_flows` hanya memuat 20 broker dengan net beli terbesar per saham per hari (bawaan feed, tanpa
net seller) dan memberi makan sinyal `BROKER-*` yang sedang diuji forward, jadi isinya tidak boleh berubah. `broker_flows_full` memuat
semua broker (beli sama dengan jual) dengan harga kuota yang sama. Halaman yang membacanya (dicek 6 Des 2026): Broker stalker, Broker
inventory, Transaction chart, Retail flow, Broker map dan grafik di /stock, serta panel broker /ranking; juga uji riset (retail, group,
uptrend) dan pemeriksaan kualitas. Sebuah
stock-day disimpan di sana hanya bila lengkap (beli dan jual cocok dalam 1%).

## 4. Pengolahan

| Tahap | Modul | Perintah | Hasil |
|---|---|---|---|
| Quality gate | `quality.py` | `quality-gate` | memblokir `compute` bila input hari itu rusak; `--broker` = cek pasca-koleksi (tersimpan vs universe malam itu, dan sejak 20 Nov 2026 ladder vs tabel lengkap per rung; WARN saja; di `eod.sh` dijalankan setelah `collect-broker-full`) |
| Komponen, tag, skor | `engine/__init__.py`, `engine/scoring.py`, `broker_bounds.py` | `compute`, `backfill-wash`, `backfill-tags-v2` | `signal_components`, `signal_log`, `signal_snapshot` (tag saat PERTAMA dihitung, tidak pernah ditimpa; evaluasi forward sejak `FREEZE_SINCE` hanya menghitung tag yang tercatat sebelum 08:00 WIB hari berikutnya, lewat `engine.EVAL_SOURCE`). Tag v2 (`V2_TAGS`: KSEI2-*, FOREIGN-INST2, DOM-RETAIL2, BROKER2-DOMISILI-*, FLOAT2, INSIDER2-*/SUBSTANTIAL2-* — yang terakhir melewati baris filing bukan transaksi pasar: repo, eksekusi gadai, hibah, transfer dalam grup, opsi; aturan bersama di `disclosure_rules.py`, juga dipakai tabel filing di `/stock`) jam baru: `compute` hanya memancarkannya untuk sesi ≥ `V2_TAGS_SINCE`; riwayat in-sample sebelum `VG_FORWARD_SINCE` hanya lewat `backfill-tags-v2` (INSERT saja, tidak pernah update); rentang di antaranya sengaja kosong. Sejak 20 Nov 2026 (`engine._write_tags`): recompute sesi sebelum `FREEZE_SINCE` MENGGANTI semua tag probation non-v2 hari itu (juga yang sudah resolved; outcome diisi ulang EOD berikutnya) dan TIDAK menulis ke `signal_snapshot`; hanya sesi `>= FREEZE_SINCE` yang menulis snapshot |
| Outcome forward | `engine/__init__.py` | `backfill-outcomes` | return 1/3/5/10 hari, `market_breadth` |
| Outcome v2 | `outcomes2.py` | `backfill-outcomes2`, `eval-compare` | masuk di VWAP t+1, total return dari harga acuan `prev` IDX (split/bonus/rights, hanya bar tier 0) + dividen; `signal_log.ret2_*`, `ret2_daily` (setiap saham-hari yang tertransaksi; dipakai `market_breadth2` dan riset "Is the edge real?"), `market_breadth2` (rumus sama). v1 tidak disentuh. Sejak 20 Nov 2026: tidak ada entri bila t+1 terkunci naik satu harga (`high = low`, `close >= prev × 1,05`, `outcomes2.LOCK_UP`; antrean ARA tidak terisi); `vg backfill-outcomes2 --lock-report` membandingkan 5% dan 18% tanpa menulis apa pun; `ret2_daily.x5_traded` = apakah hari exit 5 sesi bertransaksi; `ret2_at` baru diisi bila r10 ada atau tidak ada entri |
| Penanda data rusak | `flags.py` | `flag-signals` (EOD) | `signal_flags`: sinyal yang input-nya diketahui rusak SAAT ITU (lompatan scripless KSEI, bulan KSEI belum terbit, jendela aksi korporasi, salinan tabel broker, bar fallback, dan sejak 20 Nov 2026 `broker_snapshot_mismatch`: ladder `broker_levels` beda > 1% dari `broker_flows_full` di rung mana pun, aturan sama dengan `quality-gate --broker` lewat `quality.snapshot_mismatch_sql`). Track record menampilkan edge dengan dan tanpa baris ini |
| Evaluasi per tag | `engine/__init__.py`, `web/edge.py` | `eval` | edge terhadap universe, hit rate |
| Paper trading | `paper.py` | `paper-update`, `paper-report` | `paper_trades` |
| Uji stop/target | `risk.py`, `risk_eval.py` | `risk-eval [--cost flat\|model] [--reps N]` | `analysis_snapshot` (`risk_eval_v1`). Sejak audit tahap 2 (13 Nov 2026): MAE/MFE per alasan keluar (R), batas atas/bawah bar ambigu (stop-first vs target-first), `path` (harga dibiarkan tanpa exit), net dalam R, biaya per sinyal opsional (`research.round_trip_cost`), dan inferensi vs ALL STOCKS (excess SEBELUM biaya, CI block-bootstrap, q BH atas semua tes; bukan size/likuiditas-matched). Grid sensitivitas (`grid_run`: stop 1/1,5/2/3 ATR x tahan 5/10/20 x target 1/2/3R pada SEMUA saham, tiap sesi ke-10; sinyal dimuat sekali dgn horizon terpanjang lalu diiris; `--grid`, tersirat oleh `--save` kecuali `--no-grid`) dan portofolio risk-parity Rupiah (`risk_parity_portfolios`: bobot 1/jarak stop, slot 10 sesi, modal Rp100 jt, pembanding bobot sama, porsi trade saham < Rp5 M), keduanya di snapshot `risk_eval_v1` (`grid`, `portfolio`, `capital_idr`) dan panel `#grid`, `#rp-portfolio` di `/risk-test`. Data dimuat per kelompok 80 saham (`iter_inputs`, `evaluate(into=...)`): versi yang memuat seluruh riwayat butuh >2 GB dan dihentikan di VPS 3,6 GB |
| Kalibrasi zona harga | `zones.py`, `zones_check.py` | `zones-check [--horizon 5 10] [--max-tickers N] [--reps N]` | Hanya baca (tanpa feed). Memeriksa apakah level "tersentuh di q% jendela" di panel Price zones halaman saham benar-benar tersentuh sekitar q% pada jendela yang MENGIKUTI (walk-forward, level hanya dari data sebelum hari uji; hit dijumlah per hari dan di-bootstrap per blok hari). Menguji aritmetika zona, bukan apakah trading di zona itu untung. |
| Uji pra-registrasi zona harga (apakah pita biaya memisahkan hasil, apakah trade-nya untung) | `zones_research.py` (aturan beku: `PRAREGISTRASI-UJI-ZONA-DRAF.md`) | `research-zones [--reps N] [--sensitivity] [--save]` | `analysis_snapshot` (`zones_edge_research_v1`). Hanya baca tabel tersimpan (tanpa feed); bootstrap blok berpasangan per hari memakai `smc_research.diff_report`; pengembangan 2023-2025, di luar sampel 2026. Retrospektif; label panel tetap **Not tested** kecuali syarat "layak" terpenuhi. |
| Uji pra-registrasi tanda akumulasi di antara saham uptrend (UP-ACC vs UP-NONE) | `uptrend_research.py` (aturan beku: `PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md`, `1a5d8a8`) | `research-uptrend [--counts] [--no-rebuild] [--reps N] [--sensitivity] [--save]` | `uptrend_events` (dibangun ulang tiap run), `analysis_snapshot` (`uptrend_edge_research_v1`). Tanda dihitung dengan fungsi screener yang sama (`bpi_window`, `patterns`, `evidence`); hanya tabel tersimpan, tanpa feed; dua hipotesis (horizon 5 dan 20) dengan koreksi Holm. Retrospektif. |
| Uji pra-registrasi area masuk per kelompok broker (asing, retail, lokal: harga terhadap biaya modal pembeli utama) | `group_research.py` (aturan beku: `PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md`) | `research-groups [--reps N] [--sensitivity] [--save]` | `analysis_snapshot` (`group_edge_research_v1`). Hanya baca tabel tersimpan (tangga `broker_levels` top 25; tanpa feed); tiga hipotesis (satu per kelompok) dengan koreksi Holm; tag lewat SQL seperti `smc_research.py`; area di grafik hanya bila snapshot menyatakan lolos. Retrospektif. |
| Uji ke depan area masuk asing, 20 sesi (hari sinyal sejak 2026-11-20) | `foreign20_research.py` (aturan beku: `PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md`) | `research-foreign20 [--reps N] [--save]` | `analysis_snapshot` (`foreign20_forward_v1`). Definisi sama dengan `group_research.py` untuk kelompok asing; hanya hari sesudah pembekuan; keputusan hanya saat 30 blok efektif (sekitar 600 sesi), sebelum itu laporan antara tanpa aturan berhenti. Hanya baca tabel tersimpan. |
| Apakah edge nyata | `research.py` | `research` | CI sadar-ketergantungan, FDR (q untuk edge matched DAN sesudah biaya), pembanding leave-out (saham sebucket TANPA tag yang sama, sejak 11 Nov 2026), biaya per sinyal (komisi+pajak 0,4%, tick, impact), tanda pola berbasis harga (`PRICE_CONDITIONED`: momentum belum dinetralkan), return 5 hari di-winsorize harian 1%/99% (matched & sesudah biaya). Audit tahap 3 (13 Nov 2026): verdict dua lapis (`layers`: Signal = ada sinyal sebelum biaya setelah koreksi q; Pays = lolos biaya, `HURDLE_NET` 0,5%/trade, q_net, folds >= 70%), `q_neut` yang hilang = gagal (bukan lolos), uji sisi negatif (`p_neg`, `q_neg`, `avoid_signal`: matched hi < 0, q_neg < 0,10, folds negatif >= 70%, sebelum biaya), label Exploratory. Langkah 2: edge terkoreksi sektor + momentum (`edge_fac`, `q_fac`, `folds_pos_fac`): benchmark leave-out aditif = bucket size x likuiditas + selisih rata-rata sektor (`tickers.sector`), tercile `price_chg_5d` dan tercile `rs_ihsg_20d` terhadap rata-rata hari itu (bukan regresi bersama); verdict baru \"Fades after sector and momentum controls\"; avoid-signal dan Candidate juga harus lolos kontrol ini. Query riset kini rangkaian tabel sementara berindeks (`research._statements`; versi satu-statement berjalan 28 mnt+ dan tak selesai, versi ini ±4,5 mnt). Cluster dua arah saham x blok 5 hari (`research.two_way`, Cameron-Gelbach-Miller, agregat di SQL: `r_cell`/`r_e`; hanya jendela penuh) dan matched TANPA potong (`edge_unc`, `q_unc`, verdict "Depends on clipping extreme returns"); `matched_ok`/`factor_ok`/`pays`/`avoid_signal` juga harus lolos interval cluster; lantai 30 blok independen (`MIN_EFF_BLOCKS`, 150 hari sinyal). `vg research --data-since` = irisan diagnostik (ditolak bersama `--save`). `vg research --sensitivity` (20 Nov 2026, hanya baca, ±4 run penuh): tanpa exit 5 sesi yang tidak bertransaksi (`x5_traded`), tanpa sinyal `broker_snapshot_mismatch`, dan blok bootstrap/cluster 2 × horizon; mencetak verdict yang berubah. Sektor kosong (`NULL` atau `''`) masuk grup `NA` tanpa koreksi sektor. Belum: median/worst matched, kalibrasi impact, beta Query-nya memakai `work_mem` 128 MB khusus transaksinya (`VG_RESEARCH_WORK_MEM`): dengan 4 MB bawaan, file temp membuat disk WSL di C: tumbuh ±6 GB per run |
| Jumlah pemegang saham: apakah penurunannya mendahului return lebih baik? (uji pra-registrasi) | `holders_research.py` (sinyal dari `free_float_monthly`: `chg = holders / holders_prev - 1` dalam SATU laporan; batas kuintil dari laporan emiten likuid yang SUDAH terbit sebelum hari bendera, bukan dari bulan yang sama; tag `HOLD-DOWN`, `HOLD-DOWN-FLAT`, `HOLD-UP`) | `research-holders [--coverage] [--reps N] [--save]` | `analysis_snapshot` (`holders_research_v1`). Pengukuran lewat `research.py` pada horizon 5 dan 20 sesi (`research.run(horizon=)`, kolom `ret2_daily.r20`); lulus bila `strength` Kandidat dan `q_net` < 0,05. `--coverage` hanya menghitung laporan dan bendera (tanpa return) dan boleh kapan saja; pengukurannya menolak berjalan sampai `PREREGISTRATION_FROZEN` diisi oleh commit pembekuan aturan di `CHECKPOINT.md`. Tanpa panggilan feed |
| Apakah aliran asing menambah informasi di atas pola harga gaya SMC? (uji pra-registrasi) | `smc_features.py` (aturan mekanis P1 FVG, P2 sweep, P3 BOS dan cermin bearish, bucket aliran asing; fungsi murni) + `smc_research.py` (tag lewat SQL dari konstanta `smc_features`, baca `price_bars`, `price_adj`, `corp_actions`, `ret2_daily`) | `research-smc [--reps N] [--sensitivity] [--save]` | `analysis_snapshot` (`smc_flow_research_v1`). Aturan dibekukan di `PRAREGISTRASI-UJI-SMC-DRAF.md` (commit `4ee08ba`), hasil ke `ANALISIS-SMC-FLOW.md`. Pengukuran lewat `research.py` (entri VWAP t+1, kontrol sektor + momentum, biaya, horizon 5 dan 20); selisih D antara kejadian F+ dan bukan-F+ memakai bootstrap blok berpasangan per hari; satu hipotesis primer, tujuh uji sekunder dengan q BH. Retrospektif, bukan dasar sinyal; label situs tetap **Not tested** sampai ada hasil yang mendukung |
| Apakah konsentrasi pembeli (BPI) menambah informasi pada hari RSI 14 ≤ 30? (uji pra-registrasi, in-sample) | `technical.py` (RSI Wilder, Bollinger; fungsi murni) + `ta_flow_research.py` (keadaan teknikal dihitung di Python lalu dikirim sebagai VALUES; populasi, tersil BPI/asing, pengecualian rights dan batas 6 Nov lewat SQL; baca `price_bars`, `price_adj`, `signal_components`, `corp_actions`, `ret2_daily`) | `research-ta-flow [--reps N] [--sensitivity] [--save]` | `analysis_snapshot` (`ta_flow_research_v1`). Aturan dibekukan di `PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md` (commit `9b3a9d4`), hasil ke `ANALISIS-TEKNIKAL-FLOW.md`. Pengukuran dan putusan beku sama dengan uji SMC (`research.py`, `smc_research.diff_report`/`primary_verdict`); satu hipotesis primer, lima sekunder dengan q BH. Mode observasi: jendela return selesai ≤ 2026-11-06, tidak membaca `signal_snapshot`. Retrospektif, bukan tag; label situs tetap **Not tested** |
| Apakah konsentrasi pembeli (BPI) membedakan breakout bervolume yang berlanjut dari yang gagal? (uji pra-registrasi, in-sample) | `technical.py` (`swing`, `volume_ratio`) + `breakout_flow_research.py` (hari breakout dihitung di Python lalu dikirim sebagai VALUES; populasi, tersil BPI/asing, pengecualian rights dan batas 6 Nov memakai SQL `ta_flow_research` apa adanya) | `research-breakout-flow [--reps N] [--sensitivity] [--save]` | `analysis_snapshot` (`breakout_flow_research_v1`). Aturan dibekukan di `PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md` (commit `4291406`), hasil ke `ANALISIS-BREAKOUT-FLOW.md`. Breakout pertama: close > high 20 sesi sebelumnya, volume ≥ 1,5×, tanpa breakout 5 sesi sebelumnya; primer D = edge(B+) − edge(bukan-B+) horizon 5, putusan `smc_research.primary_verdict`; lima sekunder dengan q BH. Mode observasi: jendela return selesai ≤ 2026-11-06. Retrospektif, bukan tag; label situs tetap **Not tested** |
| Edge per horizon (H+1/3/5/10) lebih dari kebetulan? | `edge_inference.py` (+ `web/edge.py`: `load_stats`, `episodes_source`) | `edge-inference` | `analysis_snapshot` (`edge_inference_v1`). Excess return terhadap pasar, HANYA episode (flag pertama dari rangkaian hari beruntun), CI block-bootstrap, q BH atas SEMUA tes (pola × horizon); masih gross biaya dan in-sample. Dijalankan tiap EOD (`eod.sh`, setelah digest/status, `nice`+`timeout 1200`+`|| true`, ±2 mnt; cache halaman ikut stempel snapshot). Hanya data in-sample (sebelum `FREEZE_SINCE`); slice beku ditampilkan terpisah. Portofolio bergulir (`edge_portfolio.py`: equity curve, max drawdown, hari di bawah puncak, pasar sebagai pembanding; H5/H10). Panel distribusi, inferensi dan portofolio di `/track-record` (median, p5, worst, payoff, profit factor) |
| Uji badge dashboard | `pattern_research.py` (+ `web/patterns.py`, `research.py`) | `research-patterns` | `pattern_events` (riset saja, dibangun ulang tiap run) |
| Uji broker pra-registrasi (🏦, BPI 5 sesi, BROKER-*) | `broker_research.py` (+ `web/patterns.py`, `research.py`) | `research-broker` | `broker_test_events` (riset saja, dibangun ulang tiap run) |
| Baca ulang PDF LBRE yang jumlah pemegangnya 0 | `freefloat.reparse_holders` | `reparse-holders` (menulis ulang hanya empat kolom pemegang dari PDF yang sudah diarsipkan; tanpa permintaan ke IDX; hitung saja tanpa `--apply`; bila satu pengumuman punya beberapa PDF, yang blok pemegangnya valid dipakai asal semuanya laporan yang sama dan hitungan bulan sebelumnya cocok dengan baris tersimpan, selain itu dilewati dan didaftar) | `free_float_monthly` (kolom pemegang saja) |
| Simpan pengumuman LBRE yang belum ada di tabel, dari arsip | `freefloat.reparse_archive` | `reparse-free-float START END` (membaca daftar harian `idx_lbre` dan PDF `idx_lbre_pdf` yang sudah diarsipkan dengan parser hari ini; aturan bulan dan penyimpanan sama dengan `collect-free-float`; tanpa permintaan ke IDX; tanpa `--apply` dijalankan dalam transaksi yang dibatalkan; hanya laporan yang terbit lebih lambat dari baris tersimpan yang menggantinya (yang terbit pada jam yang sama tidak); `pdf_url` NULL bila jumlah file arsip tidak sama dengan jumlah lampiran) | `free_float_monthly` |
| Perbaiki baris free float yang tampak terbit sebelum laporannya | `freefloat.fix_dates` | `fix-free-float-dates` (first_announced_at pada/sebelum akhir bulan, sedangkan laporan baris itu sendiri terbit sesudahnya, menjadi pengumuman arsip paling awal emiten itu sesudah akhir bulan yang menurut aturan sekarang laporan bulan itu, atau announced_at baris itu bila tidak ada; tidak pernah pada/sebelum akhir bulan; `--recheck FILE` (baris `TICKER YYYY-MM-DD`) hanya mencari laporan arsip paling awal itu untuk baris yang sudah diperbaiki dan memundurkan first_announced_at bila laporan itu lebih awal; dilaporkan terpisah: dipinjam dari bulan lain emiten yang sama vs tidak cocok dengan baris tersimpan mana pun; baris yang diumumkan pada/sebelum akhir bulannya dibaca ulang dari PDF arsip dengan `report_period` dan dipindah ke bulan yang benar, baris di bulan salah dihapus; tanpa IDX; tanpa `--apply` dibatalkan) | `free_float_monthly` |
| Baca ulang arsip mentah | `reparse.py` | `reparse` | laporan cocok/beda/hilang/rusak per sumber (hanya baca) |
| Musiman | `season.py` | `season` | statistik hari dan bulan |
| Kalkulator posisi | `calc.py` | `calc` | ukuran lot, stop, target |

## 5. Database (PostgreSQL 16)

Skema ada di `db/schema.sql` (idempoten; `vg init-db` dijalankan di awal EOD). Tabel dan pembacanya:

```mermaid
flowchart LR
  T1["price_bars, index_bars"] --> P1["Screener, Movers, Rotation, Seasonality"]
  T2["ownership_monthly"] --> P2["Balance position, halaman saham"]
  T3["broker_flows (top-20)"] --> P3["Sinyal BROKER-*, halaman saham"]
  T4["broker_flows_full (semua)"] --> P4["Broker stalker, Broker inventory"]
  T5["signal_components, signal_log"] --> P5["Screener, Track record, Market, halaman pola"]
  T6["run_log, analysis_snapshot"] --> P6["System health, Coverage, status Telegram"]
  T7["user_watchlist"] --> P7["Watchlist di halaman Market"]
```

| Kelompok | Tabel |
|---|---|
| Kalender dan daftar | `trading_calendar`, `tickers`, `ticker_profile_history` (profil emiten bertanggal: sektor dst.; DDL masuk repo 20 Nov 2026, pemuatnya BELUM ada di repo; dua observasi Sep/Okt 2026, jadi kontrol sektor `research.py` bukan point-in-time) |
| Pasar | `price_bars`, `index_bars`, `adj_factor`, `price_adj`, `market_breadth`, `market_breadth2`, `ret2_daily` |
| Kepemilikan dan filing | `ownership_monthly`, `free_float_monthly`, `holders_1pct`, `corp_actions`, `corp_events`, `disclosure_filings`, `disclosure_holdings`, `trading_halts`, `hsc_events` |
| Broker | `broker_flows`, `broker_levels`, `broker_flows_full`, `broker_inventory`, `done_by_price`, `broker_affiliation_groups` |
| Aliran trade | `trade_flow_1m`, `trade_lots_daily`, `trade_tape` |
| Sinyal | `signal_components`, `signal_log`, `signal_snapshot`, `signal_flags`, `paper_trades` |
| Data perusahaan (feed arjum) | `market_cap_daily`, `financial_statements`, `financial_no_data`, `insider_trades`, `insider_fetch_state`, `feed_movers_daily`, `feed_screener_daily` |
| Operasional | `run_log`, `raw_artifacts`, `analysis_snapshot`, `user_watchlist`, `feed_call_log` |

`raw_artifacts` mencatat sha256 setiap respons mentah yang diarsipkan di `data/artifacts`, supaya baris yang salah parse bisa diparse ulang.
**Aturan (arahan user 10 Nov 2026): setiap kolektor menyimpan byte mentahnya** (`artifacts.store(..., immutable=True)`; tes
`test_raw_archive_rule.py` memaksa ini). Sejak 10 Nov juga: respons `all_data` (`vektorgauss_full/`, kolom `broker_flows_full.raw_sha`),
semua halaman done-details (`vektorgauss_done/*.jsonl.gz`), daftar trading halt, daftar + PDF LBRE (`idx_lbre/`, `idx_lbre_pdf/`), dan
setiap frame WebSocket recorder (`ws_trades/<tgl>/*.jsonl.gz`). `vg reparse` membaca arsip balik (sha256 + parser hari ini) dan
membandingkannya dengan baris DB yang berasal dari byte itu (`raw_sha`) — hanya baca, 0 panggilan feed (10 Nov: 5.982 respons 2023–2026 cocok).

## 6. Keluaran

### Dashboard web (FastAPI + Jinja2, `src/vg/web/`)

Aset front-end (15 Nov 2026): CSS, JS, dan font tidak lagi inline di template. `src/vg/web/static/{css,js,fonts}/` dilayani di `/static` (`StaticFiles` + `Cache-Control`), template memakai `{{ static_url('css/base.css') }}` yang menambah `?v=<hash isi file>`: alamat berhash dan semua font di-cache 1 tahun (`private, immutable`), alamat tanpa hash divalidasi ulang (ETag). Font DM Sans dan Space Grotesk (latin, variabel) di-host sendiri; tidak ada permintaan ke Google dan CSP tidak lagi membuka `fonts.googleapis.com`/`fonts.gstatic.com`. Middleware auth tidak menimpa `Cache-Control` yang sudah diisi respons (halaman tetap `no-store`). Tetap inline hanya dua skrip kecil di `<head>` (tema/sidebar sebelum cat pertama) dan JSON glosarium. Tes yang membaca CSS/JS halaman memakai `tests/_assets.py::inline_assets` (menempelkan kembali isi file statis ke HTML). Lapisan tipografi/perataan ada di bagian akhir `static/css/base.css`; `base.js` menandai kolom teks (`t-left`) agar rata kiri.

| Halaman | Rute | Modul / tabel utama |
|---|---|---|
| Screener | `/`, `/screener` | `home.py` (sejak 22 Nov 2026 berbentuk hub ala chartloom.com/c: kotak cari besar `#q-hero` + "Popular" = watchlist lalu nilai transaksi terbesar (`home.popular`), Market summary `today.market_cells` + status EOD (grid "Explore tools" dari `_NAV` diambil 5 Des 2026: hanya mengulang sidebar; `desc` per item tetap ada di `_NAV`); sejak 5 Des 2026 juga "Sector rotation" ringkas (`rotation.mini`: 3 sektor RS-Ratio tertinggi dan 3 terendah, angka sama dengan tampilan default /rotation lewat `rotation._items`, cache `_ROTATION_CACHE` kunci `("rotation-home",)` dengan `_data_version()`) dan "Forward test" (`home.forward_status`: sesi bursa sejak `engine.FREEZE_SINCE` dan sejak tiap amandemen `ruleset.FORWARD_RESTARTS` tanpa tag `VERDICT_RETIRED`, dihitung dengan `tradeflow.is_trading_day`; evaluasi paling awal = sesi ke-65 = 15 Feb 2027 untuk jam utama, 1 Mar 2027 untuk 15 tag amandemen 21 Nov), dan tetap tanpa empat kartu KPI: lalu tabel "In several lists" = `home.overlap`: saham likuid (rata-rata ≥ Rp1 M/sesi) yang muncul di ≥ 3 dari delapan daftar (≥ 2 memberi 138 saham pada 20 Nov; beberapa daftar bergerak bersama, mis. asing jual - ritel beli, jadi jumlahnya bukan bukti independen), dihitung dari daftar LENGKAP, chip per daftar, baris watchlist; setiap saham yang tampil di atas tabel (tabel gabungan, watchlist, kartu delapan kotak) diberi label kuadran tersimpan `signal_components.quadrant` lewat `home.quadrant_map` (sumber: baris `foreignflow.load`, lalu baris screener), tautan ke glosarium; label Not tested; delapan kotak di bawahnya 5 kartu), `listing.py`, `live_scores.py`, `bpi_window.py` (BPI 5 sesi dari ladder `broker_levels` yang dijumlahkan, read-only, bukan tag), `patterns.py` (badge), `evidence.py` (kolom Evidence + klaster "Accumulation signs agree" (dulu "Most agreement", diganti 20 Nov 2026)/"Warnings": tanda akumulasi yang sepakat + peringatan, deskriptif, bukan sinyal), `uptrend.py` (filter "Uptrend with accumulation signs" = lengan UP-ACC uji `uptrend_research.py` pada sesi layar; diuji 20 Nov 2026, tidak didukung, tooltip menyebutnya); sinyal dan harga |
| Top movers | `/movers` | `movers.py`; `price_bars`. Juga di halaman depan `/`: pita berjalan + 5 kartu top-3 (`movers.tape()`; gainer/loser hanya likuid, value/volume/freq hanya pasar reguler; EOD, bisa dijeda, diam untuk reduced-motion; cache sama dengan `/movers`, gagal = hanya pita yang hilang) Blok "From the data feed" (26 Nov 2026, `movers.load_feed_block`, koneksi dan cache sendiri `_MOVERS_FEED_CACHE` supaya `load()` tetap): peringkat harian feed, 20 saham terbesar menurut market cap feed, dan daftar kode screener feed (hanya kode + nama, label Not tested); `feed_movers_daily`, `market_cap_daily`, `feed_screener_daily`; tabel yang belum ada hanya menyembunyikan bloknya, galat dibaca ditampilkan sebagai catatan |
| Top rankings | `/ranking` | `app._ranking_view`: dua panel asing IDX dari `engine.rank_components` (`signal_components.nff_d0`, atau `nff_w1` = 5 sesi SEBELUM sesi itu); dua panel broker dari `web/ranking.py` = `broker_flows_full` (semua broker, beli dan jual) dengan `FOREIGN_BROKERS`/`RETAIL_BROKERS`, pada hari yang SAMA dengan panel asing, hanya saham dengan tabel lengkap di semua hari jendela (audit 6 Des 2026: kolom lama `bkr_foreign_net_*`/`bkr_dom_retail_net` berasal dari `broker_flows` top-20 net buyer dan tidak bisa melihat penjualan; 4 Des BBCA +1,5 T vs +18,7 M dari tabel lengkap) |
| Sector rotation | `/rotation` | `rotation.py` |
| Market | `/market` (juga `/today`: halaman Today digabung ke sini 5 Des 2026, keputusan pemilik), `/watchlist/add`, `/watchlist/remove` | `market.py` (memakai `movers.py` dan `today.py`: sel sesi `today.market_cells` sama dengan Market summary di `/`, saham watchlist + holdings, daftar asing likuid diurut net asing SESI ITU `nff_d0` lewat `today.session_lists`, bukan `nff_w1` yang 5 sesi sebelumnya), `watchlist.py`; `index_bars`, `price_bars`, `signal_components`, `user_watchlist`, `disclosure_filings`, `trading_halts`, `corp_actions`, `hsc_events` (peristiwa bertanggal sesi dipisah dari "Other recent"); panel BROKER2-ASING tidak ikut (tetap di Screener); IPO/listing baru belum ada feed |
| Business groups | `/groups` | `groups.py` (daftar grup DIKURASI MANUAL di kode, 8 grup, dibaca dari peta konglomerat Sectors.app 2026-11-12 — bukan data resmi, bukan hasil hitung); `price_bars`, `tickers` |
| Indices | `/indices` | `indices.py`; `index_bars` (1d/1w/1m/YTD dihitung dari close sendiri; indeks yang berhenti dipisah; konstituen indeks TIDAK ada di data) |
| Exchange calendar | `/calendar` | `tradingcal.py` (holiday dates from `tradeflow.NON_TRADING_DAYS`, sessions from `trading_calendar`) |
| Track record | `/track-record`, `/eval` | `edge.py`, `web/status.py` (sampel minimum = `FORWARD-REGISTER.md` §5: ≥300 sinyal, ≥60 hari bersinyal; `engine.eval_tags` `n_days`); `engine.EVAL_SOURCE` (`signal_log` sebelum `FREEZE_SINCE` 9 Nov 2026, `signal_snapshot` sesudahnya) |
| Stop dan target | `/risk-test` (`?scope=all\|liquid&r=1\|2\|3`) | `risk_eval.py`, `web/riskview.py` (panel alasan keluar + MAE/MFE, bar ambigu, harga dibiarkan tanpa exit, signifikansi vs pasar; label status **Exploratory**; snapshot lama tanpa blok baru tetap tampil dan diberi petunjuk `vg risk-eval --save`) |
| Apakah edge nyata | `/research` | `research.py`; bagian "Combined tests" (`#combined`) membaca snapshot uji pra-registrasi teknikal × transaksi (`smc_flow_research_v1`, `ta_flow_research_v1`, `breakout_flow_research_v1`) lewat `web/combined_tests.py`; panel teknikal `/stock` menautkannya (hanya untuk login) |
| Halaman pola | `/pattern/{tag}` | `pattern.py` |
| Cari saat mengetik (kotak cari atas) | `/api/suggest` (JSON) | `suggest.py`: saham (kode persis → awalan kode → awal kata nama, harga + %chg terakhir), lalu pola dan istilah; daftar saham di-cache 10 menit (`tickers` + `price_bars`); JS combobox di `base.html` |
| Halaman saham | `/stock/{ticker}`, `/search` | `stock.py` (sejak 22 Nov 2026 Overview di atas ala chartloom.com: kartu judul dengan tombol ★ watchlist (POST `/watchlist/add|remove`, `next=/stock/KODE` diizinkan `watchlist.safe_next` dengan pola ketat), bar tab, grid dua kolom: kartu harga + rentang 52 minggu `stock.range52` (250 sesi, disesuaikan split) + Next steps | Quadrant + 3 kartu angka + Profile label-nilai; lalu "Same sector" `stock.peers_view`), `charts.py` (+ `bpi_bars`: BPI harian sejajar candlestick), `narrative.py` (`broker_summary` = Executive summary, membaca verdict `research` snapshot), `brokermap.py` (Broker map: % F/R/L, top 5 net, clean buyer/seller, tektokan — dari `broker_flows_full` yang lengkap) Data perusahaan (26 Nov 2026, `web/company.py`): baris Profile diperluas (klasifikasi dari `ticker_profile_history`, market cap/saham beredar/turnover dari `market_cap_daily`), panel `#financials` (laporan keuangan kuartalan dari `financial_statements`: tabel pendek hanya untuk akun yang namanya cocok persis, laporan penuh terbaru per jenis) dan `#insider-feed` (`insider_trades`, label Not tested); setiap tabel dibaca dalam SAVEPOINT sendiri sehingga tabel yang belum ada hanya menyembunyikan panelnya. Panel `#technical` "Technical × transactions" (13 Des 2026, `web/techflow.py` + `vg.technical`): SMA 20/50/200, RSI 14, MACD, Bollinger, ATR, volume, swing 20 dari `price_bars` + `price_adj` (340 sesi bertransaksi, disesuaikan split) di samping foreign flow IDX, net broker asing, BPI, net ritel, dan harga rata-rata pembeli terbesar; label Not tested, bukan tag, tidak masuk ruleset |
| Balance position | `/balance` | `balance.py`; `ownership_monthly` |
| Seasonality | `/seasonality` | `seasonal.py`, `season.py` |
| Broker stalker | `/stalker` | `stalker.py`; `broker_flows_full` |
| Satu broker > 50% (beli atau jual > 50% nilai transaksi sesi) | `/dominant-broker` | `dominant.py`; `broker_flows_full` (hanya tabel lengkap), `price_bars` (perubahan harga, crossing) |
| Running trade per menit | `/running-trade` | `runtrade.py`; `trade_flow_1m` (hanya BACA: halaman TIDAK pernah membuka koneksi ke feed, karena feed hanya mengizinkan satu koneksi per akun dan recorder yang memegangnya). Tape pasar 30 menit, papan saham per jendela (5/15/30/60 mnt atau sesi penuh), satu saham per menit, replay 8 sesi terakhir; cache 10 dtk; segarkan otomatis (`?refresh=`) hanya saat sesi live. Label "beli/jual" = sisi yang ditempel feed (belum diverifikasi sebagai agresor). Bahasa deskriptif, bukan saran |
| Daftar transaksi hidup | `/running-trade` (panel "Latest trades") + JSON `/api/running-trade/tape` | `tape.py`; `trade_tape` (hanya BACA, tidak pernah membuka feed). Recorder menulis tiap transaksi ±2 dtk; halaman polling "id > N" ±2 dtk lewat JS kecil (hanya `textContent`), filter nilai (≥100 jt/≥500 jt), sisi, saham; Jeda; sesi lampau tidak di-polling; panel "Big trades" = transaksi ≥ Rp 500 jt permanen per sesi. Urutan = urutan kedatangan (transaksi dari snapshot setelah putus bisa terlambat). Gagal baca → panel menit tetap tampil, JSON menjawab `error` bukan 500 |
| Broker inventory | `/inventory` | `inventory.py`; `broker_flows_full` |
| Transaction chart | `/transaction-chart` (+ panel `#txchart` di `/stock/<ticker>`, 6 bulan) | `txchart.py`, `charts.category_chart`; `broker_flows_full`, `price_bars`. Net kumulatif per kelompok broker (Foreign = `FOREIGN_BROKERS`, Retail = `RETAIL_BROKERS`, Zombi = `txchart.PROPRIETARY_BROKERS`, Institution = sisanya; saling lepas, jumlahnya sekitar nol) plus overlay **Sultan** (3 broker dengan akumulasi terbesar di saham itu, dipilih setelah fakta). Hanya hari dengan tabel lengkap (selisih beli-jual ≤ 1%, seperti `/inventory`); hari lain jadi celah di garis, bukan dibuang. `PROPRIETARY_BROKERS` sengaja kosong sampai pemilik menyetujui daftar, garis Zombi tidak digambar selama kosong. Daftar broker NeoBDM tidak dipublikasikan (rumus "rahasia dapur"), tidak ada data NeoBDM yang disalin. Garis di atas candle pada chart `/stock` dan `/transaction-chart` (satu panel, skala harga kiri sendiri, label nilai terakhir di sumbu kiri; kind `txchart`): server mengirim net HARIAN per kelompok + `sultan_pool` (8 akumulator terbesar seluruh data), JS menjumlahkan dari hari pertama rentang yang tampil (baseline ikut tombol 1M-All), hari tanpa tabel lengkap = celah, Sultan = 3 teratas di rentang tampil; chart garis di panel `#txchart` tetap tampil. `/transaction-chart` juga memasang **BPI versi VG** (top 3 pembeli minus top 3 penjual, kind `bpi`, API dan angka yang sama dengan batang BPI di `/stock`) sebagai garis DI ATAS candle, bukan pane: berwarna hijau limau (`BPI_COLOR`, `#84cc16` di panel gelap; di panel terang `BPI_COLOR_LIGHT` `#4d7c0f` dan teks label putih, dipilih `bpiColors(p)` dari luminans `--panel`, supaya kontras garis >= 3:1 dan teks label >= 4.5:1; satu garis: rata-rata 5 sesi; nilai harian hanya di legenda karena sebagai garis terlalu noise) pada skala `bpi` yang disembunyikan di bagian bawah chart, garis putus-putus 0 dan titik-titik ±10, dengan label `BPI <nilai>` (elemen `.lwc-tag`) di ujung kanan garis tebal pada hari terakhir yang tampil; hanya halaman yang memberi atribut `data-bpi-over` (parameter `bpi_over` macro `chart_lwc`), `/stock` tetap memakai pane BPI di bawah candle. Catatan `data-lwc-note="bpi"` menyebut ini bukan BPI NeoBDM. Deskriptif, **Not tested** |
| Technical × transactions | `/technical?ticker=` (+ panel `#technical` di `/stock/<ticker>`) | `techchart.py`, `techflow.py` (`view`, `coverage`), `technical.py`; `chartapi` kind `ta` (SMA 20/50/200, Bollinger 20/2, RSI 14 per sesi BERTRANSAKSI, harga disesuaikan split seperti panel). Halaman memakai baris `stock.load` (cache `_STOCK_CACHE` yang sama dengan /stock) dan `stock.technical_view`, jadi angkanya sama dengan panel; tambah grafik besar (candle + garis + pane RSI + flow + BPI), tabel 20 sesi terakhir, dan ringkasan cakupan seluruh bursa (`techchart.load_market`, satu query baca-saja, di-cache per versi data). **Cakupan per saham** (`techflow.coverage`): Full data / Partial data / Thin trading / No recent trades dengan kalimat per kekurangan: riwayat < 20/50/200 sesi bertransaksi; tidak ada transaksi dalam >= 10 sesi harga terakhir (`IDLE_SESSIONS`, suspensi atau tidak diperdagangkan; contoh ADHI sejak 21 Agu 2026), selain itu bertransaksi < 60% dari 120 sesi terakhir (`FREQ_WINDOW`, `THIN_SHARE`); tanpa BPI pada sesi harga terakhir (tanggal tabel broker terakhir disebut; universe broker: `engine.LIQUID_VALUE_IDR` pada salah satu dari `CONFIG.broker_liquid_lookback` sesi). Ringkasan bursa di /technical memakai definisi yang sama. Di `chart.js` hanya chart harga PERTAMA di halaman (`ctx.primary`) yang menyembunyikan/menampilkan SVG dan catatan (`parts`), supaya chart kedua di panel #technical tidak membatalkan keputusan chart atas. Deskriptif, **Not tested** |
| SMC-style drawings | grafik `/technical` saja (tombol SMC) | `smc_view.py` (murni), `chartapi` kind `smc`, primitive kanvas di `chart.js` (`smcPrimitive`, `attachPrimitive` lightweight-charts). Pita Premium (5% atas) / Equilibrium (tengah ± 2,5%) / Discount (5% bawah) dari high tertinggi ke low terendah sejak swing terkonfirmasi yang lebih lama dari pasangan swing high/low terakhir; order block (candle terakhir berlawanan arah sebelum break, berakhir saat termitigasi); garis BOS/CHoCH (penutupan melewati swing terkonfirmasi yang belum ditembus; CHoCH bila arah break berbalik); FVG = aturan beku P1/P1' `smc_features` (tidak diubah), berakhir saat tertutup. Swing 50 sesi bertransaksi (`SWING_N`, pilihan pemilik 14 Des 2026, seperti contoh TradingView ISAT), baru diketahui 50 sesi kemudian. Definisi ditulis sendiri, bukan salinan indikator LuxAlgo. Deskriptif, **Not tested**: P/D dan OB belum pernah diuji; BOS dan FVG sudah diuji 19 Nov 2026 dan tidak didukung (`ANALISIS-SMC-FLOW.md`), disebut di halaman |
| Foreign flow (dua kotak di `/`) | `/` | `foreignflow.py`; `signal_components.nff_w1` (net asing IDX 5 sesi, Rupiah) dibanding `price_bars.value` 5 sesi; aturan tampil sama dengan Retail flow (≥ 5% nilai atau ≥ Rp50B, ≥ Rp1B/sesi), terbesar dulu; see all → `/screener?sort=foreign_1w` |
| Retail flow | `/retail-flow` (+ dua kotak di `/`) | `retailflow.py`; `broker_flows_full`, broker ritel = `RETAIL_BROKERS`. Per saham, 15 sesi bursa terakhir: net ritel (beli − jual) sebagai bagian dari nilai transaksi (jumlah `buy_val` semua broker = `price_bars.value`). Tampil bila \|net\| ≥ 5% nilai **atau** ≥ Rp50B (agar bank besar tetap tampil, ditandai "Rp rule"), rata-rata ≥ Rp1B/sesi, data ≥ 10 dari 15 sesi; urut per rupiah (bawaan) atau per % (`?sort=share`). Deskriptif. Bacaan kontrarian diuji 17 Nov 2026 dengan `research.py` (aturan yang sama, 2023 sampai Nov 2026): tidak terbukti setelah kontrol sektor + momentum, jauh di bawah biaya; teksnya di `retailflow.TESTED`. Kolom harga: harga acuan sebelum jendela → penutupan terakhir, perubahan dirantai harian (`close/prev`, aman dari split/rights), harga rata-rata ritel beli/jual (nilai/volume), dan harga sekarang dibanding rata-rata sisi itu. Di `/` judulnya "Non-retail flow" (ritel net jual) dan "Retail flow" (ritel net beli), dengan keterangan cara membaca. Versi teks: `vg retail-flow` (dipakai `scripts/trading_watchlist.sh`). Uji mingguan: `vg research-retail --save` (`retail_research.py`, Minggu lewat `scripts/weekly.sh`): aturan yang sama dari konstanta `retailflow.py` lewat `research.py` (termasuk jendela forward); hasilnya di snapshot `retail_flow_research_v1`, tampil sebagai panel "Weekly test" di `/retail-flow` dan label di kotak `/`. Dibuat 16 Nov 2026 lewat agen Hermes, dibangun ulang 17 Nov 2026 |
| Insider filings | `/insider` | `insider.py`; `disclosure_holdings` JOIN `disclosure_filings` (formulir POJK 4/2024 dari pengumuman IDX, dikoleksi tiap malam), tanpa feed. Semua saham, default 30 hari menurut tanggal lapor; filter saham, nama (persis), aksi, pelapor (direksi/komisaris, 5%+, pengendali), urutan (tanggal/nilai/perubahan). Baris bukan transaksi pasar (`disclosure_rules.non_market_reason`: repo, gadai, hibah, grup, opsi) disembunyikan secara default, dihitung, dan tidak pernah diurutkan di atas baris pasar. Est. value = lembar × harga formulir, atau × close hari itu (ditandai est.), atau kosong. `insider_trades` (arjum) tidak dipakai: cakupan dan kesegaran lebih rendah (cek VPS 5 Des 2026). Pengumpulan lengkap sejak Jul 2026 (`FULL_SINCE`). Deskriptif. Rencana: `RENCANA-INSIDER.md`. Dibuat 5 Des 2026 |
| System health | `/health`, `/system` | `status.py`, `watch.py`, `runlog.py` |
| Coverage | `/coverage`, `/coverage/missing` (privat, `_PRIVATE_PATHS`) | `coverage.py` |
| Panduan | `/guide` | `glossary.py` |
| Login superadmin | `/login`, `/logout` | `auth.py` (1 Des 2026): situs publik; kata sandi `.env` (`VG_WEB_USER`/`VG_WEB_PASSWORD`) membuka cookie sesi `vg_session` (HMAC-SHA256, 12 jam, kunci `VG_WEB_SECRET` atau kata sandi). Tanpa sesi: halaman privat (`/health /system /research /coverage`) 404, holdings dan watchlist pribadi tersembunyi, POST ubah data 403. `app._is_public()` menentukan per permintaan; `VG_WEB_PUBLIC=1` memaksa publik untuk semua (login mati). Throttle login = throttle Basic |
| Cek hidup | `/healthz` | untuk `vg.status` dan penjadwal |

Grafik adalah SVG dari server (`charts.py`) dan tetap dirender sebagai cadangan. Sejak 18 Nov 2026 grafik bertahap menjadi interaktif dengan TradingView Lightweight Charts v5.3.0 yang di-host sendiri (`static/js/lightweight-charts.standalone.production.js`, lisensi/NOTICE/hash di `static/vendor/lightweight-charts/`, tanpa CDN): `chartapi.py` (`/api/chart/{candles|bpi|flow|retail|txchart|patterns|phase|ta|smc}/{ticker}`, JSON, tidak pernah 500; `phase` = pita kuadran di belakang candle, hanya di `/transaction-chart` (`/stock` sudah padat dan punya kartu Quadrant dalam kata, jadi tidak memakainya): `web/phase.py` hanya membaca kata `signal_components.quadrant` yang sudah disimpan engine (aturan beku `ruleset.py`, tidak dihitung ulang) dan menggambar kuadran yang bertahan >= 3 sesi berturut-turut; hari lain tanpa warna, tidak diisi dari tetangga; deskriptif dan berlabel Not tested, bukan fase Wyckoff; tombol Quadrants mematikannya) + `static/js/chart.js` (hanya menyembunyikan SVG setelah grafik berhasil digambar; tema dari variabel CSS). Fase 0-1: di `/stock` satu chart dengan pane (candle + volume, BPI, net foreign + total berjalan, pola per hari; crosshair satu; interval 1D/1W, rentang 1M-Semua; SVG BPI/flow disembunyikan hanya selama pane-nya tergambar); 15M/1H dari `trade_flow_1m` (kolom `px_open/open_tn/px_close/close_tn`, diisi perekam mulai 19 Nov 2026 menurut nomor urut bursa `tn`, bukan urutan kedatangan; baris lama NULL dan tidak ditebak; tombolnya hanya aktif bila jawaban harian bilang ada hari intraday); Fase 3: `/pattern/{tag}` (batang pola per sesi), `/indices?code=` (garis indeks; rentang dan ringkasan berganti di browser) dan `/inventory` (10 garis broker + harga penutupan) memakai data yang disematkan view-nya sendiri (`<script type="application/json" class="lwc-data">`) dan tetap menggambar SVG sebagai cadangan; ownership stack, RRG, gauge, sparkline, dan pita rentang tetap SVG (rencana di `~/.claude/plans`, ringkasan di CHECKPOINT.md). Autentikasi HTTP Basic aktif bila server Gambar pertama chart candle dibangun dua kali (supaya legenda punya teks pertama); gambar kedua TIDAK boleh mewarisi rentang yang dilaporkan chart yang baru dibuat (itu tampilan default library: 107 sesi di 640 px, 267 di 1600 px), jadi `build(ctx, true)` menerapkan ulang rentang yang dipilih (6M). Tanpa itu jumlah sesi yang tampil, dan broker/Sultan yang dihitung dari tepi kiri, mengikuti lebar jendela (3 Des 2026).
dibuka ke jaringan (`auth.py`). Pengerasan BL-33 (13 Nov 2026): `/docs`, `/redoc`, `/openapi.json` mati; Content-Security-Policy (hanya `self`; font dan pustaka grafik di-host sendiri), Permissions-Policy, COOP/CORP; POST DITOLAK tanpa `Origin` (fallback hanya `Sec-Fetch-Site: same-origin` atau `Referer` host sendiri) sebagai pertahanan CSRF; tabel throttle dibatasi `MAX_TRACKED` klien dan ada batas GLOBAL (`GLOBAL_MAX_FAILURES` kegagalan dari semua alamat per jendela -> 429 tanpa mengevaluasi tebakan; kata sandi benar tetap lolos); `uvicorn server_header=False`; `deploy/vps/Caddyfile` membuang header `Server` (diterapkan manual di server). Token bot Telegram tak pernah masuk teks galat (`telegram.TelegramError`, BL-07).

### Telegram dan pemantauan

- `digest.py` dan `telegram.py`: ringkasan EOD harian dan evaluasi mingguan; bagian WATCHLIST mengikuti daftar yang Anda isi di halaman Market.
- `status.py` dan `watch.py`: pemeriksaan "apakah sistem benar-benar berjalan": kesegaran data, kegagalan koleksi, tiap koleksi harian
  sudah jalan, recorder per sesi, kuota feed, K7, backup, disk. Dikirim ke Telegram dan tampil di System health.
- `reminder.py` (`vg remind-verify`): pengingat verifikasi satu kali setelah compute pertama yang sehat.
- `checkpoint_reminder.py` (`vg remind-checkpoint`): Telegram harian di akhir EOD, sekali per sesi — cek otomatis (cakupan broker, `trade_lots_daily`, `signal_snapshot`, tag v2) + item terbuka dari `CHECKPOINT.md`.
- `runlock.py` (17 Nov 2026): kunci `flock` tanpa tunggu; `vg broker-deep` dan `vg broker-illiquid` (bukan `--plan`) memakai satu kunci bersama, run kedua ditolak dengan exit 3 (dua backfill bersamaan menghabiskan kuota feed dua kali lebih cepat). `status.py` juga memeriksa "App folder": perubahan di folder app yang tidak ada di git menjadi peringatan di `/health` dan Telegram. Aturan untuk agen yang bekerja di repo: `AGENTS.md` (root).
- `opsmcp.py` (`vg ops-mcp`, 15 Nov 2026): server MCP (stdio) untuk agen percakapan Hermes di Telegram (`deploy/hermes/`). Agen
  berjalan sebagai user Linux `hermes` di VPS, memakai bot yang sama dengan digest (hanya Hermes yang menerima pesan; pengirim lama
  tetap kirim-saja), dan TIDAK punya shell: ia hanya bisa memanggil fungsi di berkas ini lewat `scripts/ops_mcp.sh` (satu baris
  sudoers). Tool baca memakai data tersimpan saja (0 kuota feed): status, pratinjau digest, `eval`, `paper-report`, `season`,
  `ownership`, `calc`, gerbang kualitas, `audit-data`, hasil riset di `analysis_snapshot`, ekor log, `run_log`, dan SQL lewat role
  `vg_ro` (SELECT saja, `VG_OPS_RO_DATABASE_URL`). Tujuh aksi yang mengubah sesuatu (kirim digest/status, restart `vg-web`, ulang EOD,
  isi harga satu saham, tambah/hapus watchlist) butuh kode sekali pakai 5 menit yang dikirim server langsung ke chat pemilik, jadi
  model tidak bisa menyetujui dirinya sendiri. Semua keluaran disamarkan (token, kunci, kata sandi). Agen berada di LUAR sistem
  sinyal: prinsip "tanpa LLM di dalam sistem" tetap berlaku. MCP feed arjum dipasang di sisi Hermes dengan daftar tool murah saja.
- `ruleset.py` (audit BL-01, 12 Nov 2026): id aturan sinyal. `RULESET_VERSION` + sidik jari sha256 dari semua ambang/jendela (konstanta `engine`,
  `engine.scoring`, `disclosure_rules`, himpunan broker) dan teks fungsi penentu tag (`_components`, `_classify`, `is_wash`, `scoring`,
  `disclosure_rules`; komentar dibuang). `compute` menulis versi + hash ke setiap baris BARU `signal_snapshot` (`ruleset_version`,
  `ruleset_hash`; insert-only). `tests/test_ruleset_frozen.py` membuat CI merah bila aturan berubah tanpa versi baru: aturan baru = TAG baru.
  Register hipotesis forward bertanggal: `FORWARD-REGISTER.md` (jam forward 2026-11-09, evaluasi paling awal 15 Feb 2027).
  Evaluasinya: `src/vg/forward_eval.py` / `vg forward-eval [--until] [--out DIR]` (5 Des 2026): §2-§6 register persis (universe P, pembanding B2/B1/B3, biaya A/B/C, bootstrap blok atas hari, BH atas 17 tag, kelas §6), hanya SELECT. Sebelum tanggal evaluasi pertama hanya mencetak ukuran sampel. r5 dihitung dengan SQL `outcomes2` sendiri tetapi begitu sesi t+5 ada (outcomes2 menunggu t+10), jadi verdict mungkin dari sesi ke-65 (15 Feb 2027; tag A1 1 Mar 2027); outcomes2.py tidak diubah.
  Batch 4 (21 Nov 2026, tanpa perubahan ruleset): `risk_eval` hanya membaca sinyal sebelum `FREEZE_SINCE` (seperti research dan
  edge-inference); `edge.load_cur` hanya in-sample (seperti `load_stats`); riwayat pola di halaman saham memakai `ret2_h5` dan menandai
  sampel tiap hari. `sql_baca` (opsmcp) dibatasi 201 baris di sisi server; `db/vg_ro_hardening.sql` (temp_file_limit, tanpa TEMP untuk
  PUBLIC); index CONCURRENTLY di `db/indexes_concurrent.sql` (dibangun `vg init-db` di luar transaksi).
  Amandemen di tempat (A1, 21 Nov 2026, versi 2026-11-21.1): `FORWARD_RESTARTS` = tag yang aturannya berubah; di bagian forward
  `engine.EVAL_SOURCE` hanya menghitung baris snapshot dengan versi itu atau sesudahnya. `VERDICT_RETIRED` (KSEI-* v1) = tag yang
  tetap dihitung tetapi tidak dinilai di mana pun (`EVAL_SOURCE`, `risk_eval`). Return `price_chg_5d`/`rs_ihsg_*` disesuaikan dengan
  reset harga acuan IDX (`_components.ref_factor`, sama dengan `outcomes2.day_factor`); bounds asing memakai
  `sources.vektorgauss.foreign_bound_cohort(hari, kode terlihat)` yang membuang broker dorman (`FOREIGN_DORMANT_FROM`).
- `audit.py` (`vg audit-data`): audit integritas data (read-only, dari audit 2026-11-07): hari aksi korporasi yang belum disesuaikan
  (dideteksi dari harga acuan `prev` IDX), "split" yang tidak dihargai BEI, kolom free float, lompatan basis scripless KSEI, salinan tabel
  broker, kesegaran `adj_factor`, return 5 hari ekstrem, kewajaran bar harga, ukuran broker sepihak. Exit 1 bila ada temuan BAD.

## 6b. Konfigurasi

`config.py` (pydantic-settings) membaca `.env` dengan awalan `VG_*`; contohnya ada di `.env.example`. Kunci yang paling menentukan:
`VG_DATABASE_URL`, `VG_FEED_BASE_URL` / `VG_FEED_API_KEY`, `VG_FORWARD_SINCE`, `VG_WATCHLIST` (daftar untuk koleksi, bukan watchlist
dashboard), `VG_WEB_PASSWORD`, `VG_DEEP_BUDGET`, `VG_DEEP_WORKERS` (panggilan feed paralel untuk K7, maks 8), `VG_FEED_DELAY_SECONDS`.

## 7. Cara memperbarui dokumen ini

Perbarui bagian yang bersangkutan dalam commit yang sama dengan perubahannya:

| Bila Anda menambah... | Ubah bagian |
|---|---|
| perintah `vg` baru | 3 atau 4, dan 2 bila terjadwal |
| tabel atau migrasi skema | 5 (kelompok tabel dan diagram bila ada pembaca baru) |
| halaman atau rute web | 6 |
| sumber data atau kolektor | 1 (diagram), 3 |
| pekerjaan terjadwal | 2 |

`pytest tests/test_architecture_doc.py` memeriksa bahwa setiap perintah, tabel, dan rute tersebut disebut di dokumen ini.
