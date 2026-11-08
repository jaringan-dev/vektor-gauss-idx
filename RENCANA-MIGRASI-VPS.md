# Rencana Migrasi — WSL2 (PC rumah) → VPS ISP Indonesia

**Status: jembatan disiapkan, eksekusi ditunda sampai Anda sewa VPS-nya.** Tidak menunggu gate forward-test (ini infra,
bukan metodologi/produk). Boleh dieksekusi kapan saja Anda siap.

**Revisi 2 (8 Nov 2026):** angka ukuran, spesifikasi VPS (§2), alamat repo, jumlah tugas terjadwal, dan jumlah tes diperbarui
dari pengukuran langsung di WSL. Revisi 1 ditulis 5 Sep 2026 saat DB masih 815 MB dan hanya ada satu tugas (EOD).

Baca bersama memory sesi `vektor-gauss-vps` (bukti blokir cloud) dan `INFRA-GITHUB-ACTIONS.md` (kenapa runner WSL2 tidak
stabil — VPS asli justru menyelesaikan masalah itu, lihat §7).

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

1. **Kandidat VPS mana yang mau dites duluan?** Biznet Gio / IDCloudHost / Dewaweb / Niagahoster, atau yang lain?
2. **Minimum atau disarankan?** Bisa ditunda sampai hasil uji broker (9 Nov) — kalau broker tak punya edge, minimum cukup.
3. **Target waktu** — sekadar disiapkan, atau ada tenggat (mis. sebelum paket arjum berakhir ≈ 6 Des)?

---

*Revisi 2 ditulis 8 Nov 2026 dari pengukuran langsung di WSL (DB, disk, RAM, task Windows). Angka akan membesar — cek ulang
sebelum eksekusi.*
