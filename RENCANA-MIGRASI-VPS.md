# Rencana Migrasi — WSL2 (PC rumah) → VPS ISP Indonesia

**Status: jembatan disiapkan, eksekusi ditunda sampai Anda sewa VPS-nya.** Tidak menunggu gate forward-test (ini infra,
bukan metodologi/produk). Boleh dieksekusi kapan saja Anda siap.

**Revisi 2 (8 Nov 2026):** angka ukuran, spesifikasi VPS (§2), alamat repo, jumlah tugas terjadwal, dan jumlah tes diperbarui
dari pengukuran langsung di WSL. Revisi 1 ditulis 5 Sep 2026 saat DB masih 815 MB dan hanya ada satu tugas (EOD).

**10 Nov 2026:** Helipod VPS B Jakarta dicatat sebagai kandidat pertama, berikut protokol tesnya (§1 "Kandidat 1"). Pertanyaan
terbuka 1–3 terjawab.

**Revisi 3 (10 Nov 2026 malam):** Helipod gagal IDX → dipakai sebagai SALINAN baca-saja (PC = master, `scripts/sync_replica.sh`).
§0 baru: rancangan migrasi cepat ke VPS lokal yang lolos IDX + `scripts/vps_preflight.sh`.

**Revisi 4 (12 Nov 2026) — HYBRID PERMANEN, Helipod jadi master.** Dua VPS diuji (Helipod/Tencent dan Biznet Gio): IDX memblokir
SEMUA IP datacenter (ASN, bukan lokasi; curl biasa maupun curl_cffi), jadi tidak ada "VPS lokal yang lolos IDX" yang perlu dicari.
Model akhir: **Helipod VPS B Jakarta menjalankan semuanya; lima request IDX per hari (price, index, disclosure, halts, HSC)
keluar lewat IP rumah** lewat `ssh -R 127.0.0.1:1080` dari Task Windows `VektorGauss-Relay` (`C:\Users\NUC 11ATKC4\vg-relay\`,
Sen–Jum 19:00–22:30; VPS: `VG_IDX_PROXY=socks5h://127.0.0.1:1080`). Terbukti 12 Nov: data IDX di VPS identik dengan DB PC
(945 baris harga, jumlah close/volume/value/nonreg/bid_volume/listed sama, IHSG sama, HSC 89 event). Perubahan terhadap §0:
- **Uji bayangan tidak lagi "tanpa tunnel"** — lewat relay, ke DB `vektorgauss_shadow` (salinan lokal via `createdb -T`), dengan
  `VG_EOD_MODE=shadow` (melewati semua langkah feed arjum; `.env.shadow` mengosongkan `VG_FEED_API_KEY` sehingga kuota tak bisa
  terpakai) dan `VG_ENV_FILE=.env.shadow`. Cron: `deploy/vps/crontab.shadow` (19:25 Sen–Jum). Bandingkan dengan `scripts/compare_shadow.sh`.
- Skrip baru: `scripts/provision_vps.sh` (idempoten; `--cron prod|shadow`, `--harden`), `scripts/compare_shadow.sh`,
  `deploy/vps/{crontab,crontab.shadow,README.md}`; `sync_replica.sh --db NAME`; `eod.sh` menunggu relay (`VG_RELAY_WAIT_MINUTES`, 30 mnt)
  lalu memberi peringatan Telegram bila PC mati.
- Pengerasan Helipod: SSH key-only tanpa root (`/etc/ssh/sshd_config.d/00-vg-hardening.conf`, file `00-` agar menang atas `50-cloud-init.conf`),
  ufw 22/80/443, fail2ban, update keamanan otomatis, swap 4 GB, Postgres 512 MB shared_buffers. Backup Helipod: paket 30 GB bonus
  gratis s/d 12 Des (perpanjangan mati). `.env` VPS: `VG_HOST_DRIVE=/` agar guard disk backup/restore/K7 berlaku di `/`.
- Hasil putaran shadow pertama (12 Nov 02:40, data nyata): 7 mnt 36 dtk, 0 error, 0 OOM, memori ±1,2 GB dari 3,6 GB, quality gate lolos.
  Satu-satunya selisih vs master = 1 filing yang terbit 20:55 (setelah EOD master 19:15) + 1 baris sinyal INSIDER turunannya.
- Cutover: lihat `CHECKPOINT.md` (12 Nov). Rollback = `Enable-ScheduledTask` ×4 di PC (EOD, Status, DeepBackfill, TradeRecorder), `crontab -r` di VPS.

Baca bersama memory sesi `vektor-gauss-vps` (bukti blokir cloud) dan `INFRA-GITHUB-ACTIONS.md` (kenapa runner WSL2 tidak
stabil — VPS asli justru menyelesaikan masalah itu, lihat §7).

---

## 0. Rancangan migrasi cepat (rev 3, 10 Nov 2026) — untuk VPS lokal yang bisa akses IDX langsung

**Tujuan:** begitu ketemu VPS yang lolos IDX, pindah dalam **±1,5 jam kerja** (+ 3–5 hari bursa uji bayangan), tanpa "big bang"
dan dengan jalan mundur yang murah.

**Prinsip**
1. **PC tetap master sampai detik terakhir.** VPS baru selalu masuk dulu sebagai *salinan* (pola `scripts/sync_replica.sh` yang
   sudah jalan sejak 10 Nov), jadi datanya sudah ada di sana sebelum perpindahan.
2. **Pindah = memindah peran master, bukan memindah data.** Saat promosi, VPS sudah berisi salinan semalam; yang dipindah hanya
   jadwal (Task Scheduler → cron), Telegram, dan backup.
3. **Semua yang khusus mesin ada di `.env`, semua yang khusus server ada di `deploy/vps/`.** Tidak ada langkah yang hanya ada di
   kepala; langkah manual 10 Nov (Helipod) tercatat di CHECKPOINT dan akan dijadikan skrip.
4. **Mundur itu murah:** EOD mengisi ulang jendela 5 hari terakhir (`VG_EOD_WINDOW_DAYS`), jadi kembali ke PC dalam ≤ 5 hari
   bursa tidak kehilangan data harga/indeks.

**Tahapan**

| Tahap | Apa yang terjadi | Waktu kerja | Alat |
|---|---|---|---|
| A. Pre-flight | Di VPS kandidat: `curl -fsSL https://raw.githubusercontent.com/jaringan-dev/vektor-gauss-idx/main/scripts/vps_preflight.sh \| bash`. Ulangi 2–3 hari, jam berbeda. Wajib LOLOS (IDX via curl_cffi: halaman 200 + API JSON 200) | 2 menit/kali | **ADA** `scripts/vps_preflight.sh` (divalidasi 10 Nov: Helipod GAGAL, rumah LOLOS) |
| B. Siapkan server | Dari PC: zona waktu, swap 4 GB, Postgres 16, venv, Caddy, `vg-web.service`, `.env` mode salinan (Telegram/healthcheck kosong) | ±20 menit tanpa ditunggui | **BELUM** — `scripts/provision_vps.sh user@ip` (meniru langkah Helipod 10 Nov) |
| C. Isi salinan | Di `.env` PC: `VG_REPLICA_SSH=user@ip-baru`, lalu `bash scripts/sync_replica.sh` | ±25 menit (upload ±1 GB) | **ADA** |
| D. Domain | Ganti record A `vektorgauss.biz.id` → IP baru di panel Helipod (TTL 300). Caddy mengambil sertifikat sendiri | 5 menit | manual (domain milik Anda s/d Nov 2027, tidak terikat VPS Helipod) |
| E. Uji bayangan 3–5 hari bursa | VPS menjalankan `eod.sh` sendiri jam 19:15 **tanpa tunnel**, ke database terpisah `vektorgauss_shadow` (salinan semalam), Telegram mati. Paginya dibandingkan dengan PC: jumlah baris per tabel per hari, `run_log` tanpa `blocked`, baris `done` | 5 menit/hari | **BELUM** — mode bayangan di `sync_replica.sh` + `scripts/compare_shadow.sh` |
| F. Promosi | Setelah EOD PC: sinkron terakhir → di VPS pasang `deploy/vps/crontab` (EOD 19:15, status 08:00, recorder 08:50, K7 bila masih ada) + isi Telegram/healthcheck/`gh` → di PC `Disable-ScheduledTask` ×4 dan kosongkan `VG_REPLICA_SSH` | ±15 menit | **BELUM** — `deploy/vps/crontab` + checklist promosi |
| G. Mundur (kalau perlu) | `Enable-ScheduledTask` ×4 di PC; EOD malam itu mengisi ulang hari yang terlewat | 5 menit | — |

**Jebakan yang sudah diketahui**
- **Recorder WebSocket hanya boleh satu koneksi per akun** (close 4408): promosi dilakukan sore/malam, task recorder PC dimatikan
  sebelum cron 08:50 VPS pertama.
- **Kuota arjum dihitung per hari, bukan per mesin.** Uji bayangan memakai kuota lagi (±1–2 ribu call/EOD). Setelah ±6 Des paket
  turun ke 1.000/hari → uji bayangan harus melewati pengambilan broker di VPS, atau dilakukan sebelum 6 Des.
- **`curl-cffi` dikunci `<0.17`** (0.17.0 ditolak IDX). VPS baru otomatis ikut lewat `pyproject.toml`; pre-flight memakai versi yang sama.
- **Backup** (`scripts/backup.sh` → GitHub Releases, repo PUBLIK) pindah ke VPS saat promosi: butuh `gh auth login` sebagai
  `jaringan-dev`. Sebaiknya PR #2/#3 (backup terpisah + enkripsi) selesai sebelum itu.
- **VPS Helipod berakhir ±8 Des** (auto-renew dimatikan 10 Nov). Kalau VPS lokal ketemu sebelum itu, Helipod dibiarkan habis;
  tidak ada yang perlu dipindah darinya (semua bersumber dari PC).

---

## ⚠️ 1. SEBELUM bayar apa pun — tes akses IDX dari VPS kandidat dulu

**Ini bagian terpenting dokumen ini.** "VPS Indonesia" **bukan jaminan** lolos dari blokir Cloudflare IDX. Sudah dibuktikan
gagal meski *secara geografis* di Indonesia:

| Yang dicoba | Lokasi fisik | Hasil |
|---|---|---|
| AWS `ap-southeast-3` (Jakarta) | Jakarta, ID | **403 Cloudflare 1020** — diblokir lebih keras dari Singapore |
| Oracle Cloud (Singapore) | Singapura | 403 Cloudflare 1020 |
| AWS `ap-southeast-1` (Singapore) | Singapura | 403 "Just a moment" (challenge JS; Playwright headless pun gagal) |

Polanya jelas: **yang diblokir adalah ASN datacenter/cloud, bukan lokasi geografis.** **Belum ada satupun VPS ISP Indonesia
(Biznet Gio, IDCloudHost, Dewaweb, Niagahoster, dll.) yang benar-benar dites** — semua masih kandidat di atas kertas.

### Protokol tes wajib sebelum komit ke paket bulanan/tahunan

**Sejak 10 Nov cukup jalankan `scripts/vps_preflight.sh` (§0 tahap A).** Skrip itu mencakup langkah 2–3 di bawah dengan cara yang
benar (curl_cffi; `curl` biasa dan `scripts/check_idx_access.sh` juga ditolak IDX dari rumah, jadi hasilnya tidak berarti).

1. Sewa **paket termurah/tercepat batal** dulu (harian/jam kalau ada, atau bulanan dengan masa refund).
2. SSH masuk, jalankan tes yang sama persis seperti waktu AWS/Oracle dites:
   ```bash
   curl -s -o /dev/null -w "%{http_code}\n" https://www.idx.co.id/en
   curl -s ipinfo.io            # catat ASN/org
   # kalau 403 → coba scripts/check_idx_access.sh dari repo (curl_cffi impersonation)
   ```
3. **Kalau 403 (apalagi "Cloudflare 1020")** → batalkan, coba provider lain.
4. **Kalau 200** → ulangi tes beberapa kali dalam 2–3 hari (blokir bisa datang belakangan), baru lanjut ke §5. Simpan hasil
   tes (provider, region, ASN) ke dokumen ini.

**Petunjuk memilih kandidat**: cari provider yang benar-benar "ISP" (blok IP milik sendiri terdaftar sebagai ISP/telco), bukan
reseller cloud di atas datacenter asing. Dugaan dari pola blokir per-ASN, **bukan jaminan** — tetap wajib dites.

**Kalau tidak ada VPS yang lolos — skema hibrida:** VPS di mana saja (boleh cloud) menjalankan "otak" (Postgres, dashboard,
compute, K7, recorder), dan **PC rumah hanya jadi jalur keluar untuk IDX** (SSH tunnel / proxy kecil). Hanya kolektor IDX yang
butuh IP rumahan; KSEI, feed broker (arjum), WebSocket recorder, Telegram, dan GitHub jalan dari IP mana pun (KSEI terbukti dari
AWS/Oracle; feed & recorder memakai API key, belum pernah dites dari cloud — tes juga saat pre-flight).

### Kandidat 1: Helipod — VPS B Jakarta (dicatat 10 Nov 2026, BELUM dites)

Data dari helipod.io, `/vps-murah`, dan `/pricing` per 10 Nov 2026. Ini harga promo ("berakhir minggu ini"), jadi cek ulang sebelum bayar.

| | VPS S (untuk tes §1) | **VPS B (target)** | VPS D (kalau RAM kurang) |
|---|---|---|---|
| vCPU / RAM | 2 / 2 GB | **2 / 4 GB** | 2 / 8 GB |
| Disk | 40 GB SSD | **60 GB SSD** (tidak disebut NVMe) | 80 GB SSD |
| Bandwidth / port | 0,5 TB / 20 Mbps | **1,5 TB / 30 Mbps** | 2,5 TB / 30 Mbps |
| Harga promo/bln | Rp63.920 | **Rp95.120** | Rp155.120 |
| Harga coret (dugaan: bayar bulanan) | Rp79.900 | **Rp118.900** | Rp193.900 |

- **Perusahaan:** PT Samudra Inovasi Terpadu, DKI Jakarta. Situsnya menyebut berdiri 2025 (belum dicek ke registri resmi).
- **Region:** Jakarta, Singapore, Johor Bahru, Bangkok, Tokyo, Seoul, Germany.
- **Jaringan:** penyedia jaringan dan **ASN tidak disebutkan**. Perusahaan semuda ini kemungkinan besar menyewa rak di datacenter
  pihak lain, jadi **risiko kena Cloudflare 1020 tinggi**. Satu-satunya cara memastikan adalah tes §1.
- **Akses:** root penuh, Linux/Windows; demo di situs memakai Ubuntu 24.04. Klaim SLA 99,9%.
- **Virtualisasi:** **KVM tidak disebutkan**. Situs hanya menulis "teknologi virtualisasi, resource terisolasi". Saat tes, pastikan
  systemd dan swap file berjalan (lihat syarat virtualisasi di §2).
- **Kesesuaian dengan §2:** VPS B = paket **minimum** (4 GB + swap 4 GB wajib; disk 60 GB cukup untuk 2–3 tahun; bandwidth jauh
  lebih dari cukup). Ini memadai karena uji broker 10 Nov tidak menemukan edge (lihat catatan di bawah tabel §2). Kalau saat masa
  paralel `compute`/`research` sampai di-kill karena RAM habis, upgrade ke VPS D. Upgrade dihitung pro-rata.
- **Bayar:** bulanan atau tahunan, dibayar di muka. Tidak ada biaya setup. **Kebijakan refund/uang kembali tidak ditemukan**, jadi
  bulan pertama anggap biaya tes. PPN untuk VPS belum jelas (untuk domain: "belum termasuk PPN 11%").
- **Telat bayar:** VPS disuspend, ada jeda 3 hari, lalu **data dihapus permanen**. Backup harus tetap jalan (§4) dan perpanjangan
  otomatis butuh saldo cukup.
- **Bonus:**
  - "Free Managed PostgreSQL" **tidak bisa dipakai** untuk VG: ukurannya tidak disebut, sedangkan paket gratis Postgres mereka
    1 GiB dan DB VG 5,4 GB. Postgres tetap dipasang sendiri di VPS.
  - "Free Backup VPS 1 Bulan" hanya bonus, bukan masa uji coba, dan bukan pengganti backup sendiri.
  - Email API dan domain .my.id tidak diperlukan.

**Protokol tes Helipod.** Ini protokol §1 di atas, ditambah langkah khusus untuk kandidat ini:
1. Sewa **VPS S bulanan** (±Rp79.900) di region **Jakarta**. Kemungkinan besar jaringannya sama dengan VPS B, dan kalau lolos cukup
   upgrade pro-rata. Setelah upgrade, cek ulang apakah IP berubah.
2. Catat jaringannya: `curl -s ipinfo.io` (org/ASN) dan `whois <ip> | grep -i -E "netname|org|descr"`. Simpan di tabel hasil di bawah.
3. Tes IDX:
   - `curl -s -o /dev/null -w "%{http_code}\n" https://www.idx.co.id/en`
   - lalu `scripts/check_idx_access.sh` (curl_cffi impersonation) dari clone repo
   - lalu satu kolektor sungguhan, mis. `vg collect` untuk 1 hari dengan DB sementara
   - Ulangi pagi, siang, dan malam selama **2–3 hari**, karena blokir bisa datang belakangan.
4. Tes sumber lain dari IP yang sama:
   - KSEI (unduh 1 file bulanan).
   - Feed broker arjum: beberapa panggilan saja, karena kuota harian ikut terpakai.
   - Telegram (`vg status --telegram`).
   - `gh auth status`.
   - Recorder WebSocket **hanya di luar jam bursa**. Feed hanya menerima satu koneksi per akun, jadi koneksi kedua akan merebut
     koneksi recorder rumah (close 4408).
5. Cek mesin: `systemd-detect-virt` (harapannya `kvm`), `nproc`, `free -h`, `df -h`, swap file 4 GB bisa dibuat dan aktif.
6. **Keputusan:**
   - **403 / Cloudflare 1020 / challenge "Just a moment"** → berhenti, jangan diperpanjang. Lanjut ke skema hibrida (paragraf
     di atas) atau coba kandidat berikutnya.
   - **200 konsisten selama 2–3 hari** → upgrade ke VPS B, lalu jalankan checklist §5 dengan masa paralel 3–5 hari bursa.

| Tanggal | Provider / region | IP / ASN / org | IDX `curl` | `check_idx_access.sh` | Catatan |
|---|---|---|---|---|---|
| 10 Nov 19:48 WIB | Helipod / Jakarta (2 vCPU, 3,6 GiB, 59 GB, KVM, Ubuntu 24.04.4; zona waktu bawaan CST) | 43.173.51.206 / **AS132203 Tencent Cloud** (Helipod = reseller Tencent) | **403** "Sorry, you have been blocked" (Cloudflare WAF) | **403** curl_cffi chrome/chrome124/safari, halaman + API GetStockSummary ("Just a moment" challenge) | **GAGAL** — pola sama dengan AWS/Oracle. Sumber lain: arjum 200, GitHub API 200, Telegram 302 (bisa dijangkau), web.ksei.co.id 500 (halaman depan; belum dites unduhan file) |
| 10 Nov 20:00 WIB | Helipod / Jakarta, **lewat tunnel `ssh -R 1080` dari PC rumah** (skema hibrida) | keluar sebagai AS55701 (IP rumah) | — | **200** dengan curl_cffi 0.16.3 (halaman + API). **403** dengan 0.17.0 — versi dikunci `<0.17` | **LOLOS (hibrida)** — dipakai |

**Jadwal yang diusulkan (10 Nov):**
1. Minggu ini: tes §1 di VPS S.
2. Sambil menunggu, di PC rumah:
   - K7 fase full selesai (±2–3 malam).
   - Backup valid dibuat (yang terakhir 3 Nov).
   - Uji restore dijalankan (PR #4 di CHECKPOINT), sekaligus gladi resik §5 langkah 4.
3. Kalau lolos, migrasi sekitar **16–20 Nov**. Uji coba sebulan berlangsung ±pertengahan Nov s/d pertengahan Des. Kuota arjum
   turun ≈6 Des, jadi VPS ikut dinilai pada beban hariannya nanti.

Ukuran keberhasilan uji sebulan:
- EOD selesai dengan baris `done` setiap hari bursa.
- Tidak ada proses yang di-kill karena RAM habis.
- IDX tetap 200.
- Backup Minggu masuk ke GitHub Releases.

---

## 2. Spesifikasi VPS yang dibutuhkan (diukur 8 Nov 2026)

### Beban saat ini

| Komponen | Ukuran / beban |
|---|---|
| Database PostgreSQL 16 | **5,4 GB** — terbesar: `broker_levels` 2,1 GB, `broker_flows` 0,9 GB, `signal_log` 0,6 GB, `price_bars` 0,6 GB, `signal_components` 0,5 GB |
| Arsip mentah `data/` (`raw_artifacts`) | **2,9 GB**, 194 ribu file |
| Backup lokal | 0,2 GB (backup utama ada di GitHub Releases, lihat §4) |
| RAM terpakai normal | ±1,2 GB (dashboard ±130 MB, Postgres ±100 MB). **Puncak lebih tinggi** saat `compute`/`vg research` (memuat ~1,16 juta baris return) — di WSL (3,9 GB) dua proses sempat dimatikan karena memori host habis |
| Pertumbuhan | ±3–5 GB/tahun (broker harian penuh ±400 saham + arsip mentah); sisa K7 (nama sticky/radar + 2023) menambah sekali lagi ±1–2 GB |
| Jaringan | Recorder WebSocket tersambung sepanjang jam bursa (08:50–16:05); K7 6–8 koneksi paralel tengah malam; total lalu lintas hanya beberapa GB/bulan |

### Spesifikasi

| | Minimum | **Disarankan** |
|---|---|---|
| CPU | 2 vCPU | **4 vCPU** (K7 paralel, compute/riset) |
| RAM | 4 GB + swap 4 GB | **8 GB** (+ swap 2–4 GB) |
| Disk | 40 GB SSD | **80 GB NVMe** (±9 GB data + ruang 2× untuk dump/restore + pertumbuhan 2–3 tahun) |
| OS | Ubuntu 24.04 LTS, akses root, systemd | sama; zona waktu **Asia/Jakarta** |
| Virtualisasi | KVM / VPS penuh — **bukan shared hosting**, bukan container yang membatasi systemd | sama |
| Jaringan | koneksi stabil sepanjang jam bursa; IP lolos tes §1 | kuota ≥ 1 TB/bln atau unmetered; IPv4 publik |

Catatan: kalau uji broker (pra-registrasi di `CHECKPOINT.md`) menyimpulkan data broker tak punya edge, sebagian besar tabel
broker bisa diarsipkan dan paket **minimum** sudah cukup.

---

## 3. Yang sudah portable (kabar baik)

- **PostgreSQL native**, `pg_dump`/`pg_restore` standar.
- **Konfigurasi lewat `.env`** (pydantic `Settings`, `VG_*`), tidak ada path/host di-hardcode.
- **Kode Python + bash biasa**, tak ada dependensi Windows/WSL di `src/vg/*` atau `scripts/*.sh`. `curl_cffi` jalan di Linux mana pun.
- **Satu-satunya bagian Windows-spesifik**: Task Scheduler sebagai pemicu (4 task, §5 langkah 8). Di VPS jadi `cron` + satu
  service systemd — lebih sederhana, tanpa drama siklus hidup VM WSL2 (§7).

## 4. Yang TIDAK portable / perlu perhatian khusus

- **`.env` berisi secret** (API key feed, token Telegram, kredensial DB, password dashboard) — jangan pernah lewat git;
  salin manual (`scp`).
- **Repo**: `https://github.com/jaringan-dev/vektor-gauss-idx.git` (akun lama `jaringan-bot` disuspend). Repo ini **PUBLIK**
  (keputusan Anda 7 Nov 2026) dan `scripts/backup.sh` mengunggah dump DB ke **GitHub Releases** repo yang sama — VPS butuh `gh`
  yang login sebagai `jaringan-dev` agar backup mingguan tetap jalan.
- **Zona waktu**: set `Asia/Jakarta`; semua jadwal di bawah dalam WIB.
- **Dashboard** saat ini hanya di `127.0.0.1:8787` (+ akses HP lewat `PHONE-ACCESS.md`). Di VPS **jangan buka port publik
  mentah**: pakai Tailscale/SSH tunnel, atau reverse proxy HTTPS di depan gerbang password yang sudah ada.
- **Daftar hari libur bursa** di recorder (`VektorGauss-TradeRecorder`) perlu diperpanjang untuk 2027 — di VPS sama saja.

## 5. Checklist migrasi (jalankan setelah pre-flight §1 lolos)

1. **Pre-flight IDX** (§1) lolos; catat provider/region/ASN.
2. **Setup dasar**: `apt install python3.12 python3.12-venv postgresql-16 git gh`; `timedatectl set-timezone Asia/Jakarta`;
   buat user `vg`; swap file sesuai §2.
3. **Kode**: `git clone https://github.com/jaringan-dev/vektor-gauss-idx.git ~/vektor-gauss`; `gh auth login` sebagai
   `jaringan-dev` (scope `repo`, `workflow`).
4. **Database** (cek ukuran aktual dulu — ±5,4 GB per 8 Nov; dump terkompres jauh lebih kecil):
   ```bash
   # di WSL (sumber) — saat tidak ada EOD/K7 yang jalan
   pg_dump -Fc vektorgauss > vg_$(date +%F).dump
   scp vg_*.dump vg@vps-baru:/tmp/
   # di VPS (tujuan)
   createdb vektorgauss && pg_restore -j 4 -d vektorgauss /tmp/vg_*.dump
   ```
   Alternatif: pulihkan dari backup mingguan terbaru di GitHub Releases (`scripts/backup.sh` menjelaskan formatnya).
5. **Arsip mentah**: `rsync -avz ~/vektor-gauss/data/ vg@vps-baru:~/vektor-gauss/data/` (±2,9 GB).
6. **`.env`**: salin manual; ganti `VG_DATABASE_URL` ke Postgres lokal VPS; isi lain tetap.
7. **Venv**: `python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev,web]"`; `pytest -q` → harus hijau
   (**1.335 tes** per 8 Nov) sebelum lanjut. `vg status` → semua centang.
8. **Jadwal** — pengganti 4 task Windows (`VektorGauss-EOD`, `-DeepBackfill`, `-Status`, `-TradeRecorder`):
   ```cron
   CRON_TZ=Asia/Jakarta
   15 19 * * *    cd ~/vektor-gauss && bash scripts/eod.sh >> eod.log 2>&1           # EOD harian; Senin eval, Minggu backup + risk-eval
   10 0  * * *    cd ~/vektor-gauss && bash scripts/deep_backfill.sh                  # K7 — hapus baris ini saat `vg broker-deep --plan` = 0
   0  8  * * *    cd ~/vektor-gauss && bash scripts/status.sh morning                 # laporan pagi Telegram
   50 8  * * 1-5  cd ~/vektor-gauss && bash scripts/record_trades.sh                  # recorder running trade (lewati hari libur)
   ```
   Dashboard sebagai service systemd (`ExecStart=/home/vg/vektor-gauss/scripts/serve.sh`, `Restart=always`), bukan cron.
9. **Masa paralel wajib, 3–5 hari bursa**: KEDUA sisi jalan bersamaan, tapi **hanya satu yang mengirim Telegram dan hanya satu
   yang memakai kuota feed broker** (kuota arjum per hari dibagi dua kalau keduanya menarik — matikan K7/broker di salah satu
   sisi). Bandingkan baris hasil EOD (`price_bars`, `broker_flows`, `signal_log`) per hari. **Jangan matikan PC rumah** sebelum
   VPS terbukti stabil.
10. **Cutover**: setelah paralel identik ≥ 3–5 hari bursa, nonaktifkan keempat task Windows (`Disable-ScheduledTask`) dan
    keep-alive WSL; VPS jadi satu-satunya sumber. Perbarui memory `vektor-gauss-vps` dan `ARCHITECTURE.md`.

## 6. Perkiraan biaya & waktu

- Biaya (riset lama, **belum divalidasi lolos-tidaknya**, §1): Rp50.000–150.000/bulan untuk entry-level lokal; paket 4 vCPU /
  8 GB / 80 GB NVMe di provider lokal umumnya lebih tinggi — cek harga saat memilih.
- Transfer data: ±8–9 GB mentah (dump terkompres lebih kecil) — puluhan menit di koneksi rumah biasa.
- Kerja migrasi murni (§5 tanpa masa paralel): ±setengah hari, asal pre-flight §1 lolos.

## 7. Bonus: VPS asli membuka kembali opsi GitHub Actions

Runner self-hosted `vg-wsl-bogor` gagal **khusus** karena VM WSL2 mati sendiri di antara sesi (`INFRA-GITHUB-ACTIONS.md`).
Di VPS Linux yang selalu menyala, runner yang sama kemungkinan besar berhasil — opsional, cron polos di §5.8 sudah cukup.

---

## Pertanyaan terbuka (perlu keputusan Anda)

1. ~~Kandidat VPS mana yang mau dites duluan?~~ **Helipod VPS B Jakarta** (pilihan Anda 10 Nov; §1 "Kandidat 1"). Cadangan kalau
   gagal: Biznet Gio / IDCloudHost / Dewaweb / Niagahoster.
2. ~~Minimum atau disarankan?~~ **Minimum.** Uji broker 10 Nov tidak menemukan edge, jadi 4 GB + swap 4 GB cukup. Kalau saat masa
   paralel RAM terbukti kurang, upgrade ke 8 GB.
3. **Target waktu:** uji coba sebulan, migrasi ±16–20 Nov kalau tes §1 lolos (lihat jadwal di §1).

---

*Revisi 2 ditulis 8 Nov 2026 dari pengukuran langsung di WSL (DB, disk, RAM, task Windows). Angka akan membesar — cek ulang
sebelum eksekusi.*
