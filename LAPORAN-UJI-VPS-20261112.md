# Laporan uji VektorGauss di VPS Biznet Gio (12 Nov 2026)

Target: VPS uji Biznet Gio, alamat IP sengaja tidak dicantumkan (Ubuntu 26.04, Python 3.14.4, Postgres 18.6, 2 vCPU, 3.8 GB RAM, disk 58 GB).
Akses: SSH key, user non-root dengan sudo.
Repo: clone `jaringan-dev/vektor-gauss-idx` @ `e70a0ab`. Data: **sintetis** (`source='synthetic-test'`), bukan data asli.

## Ringkasan

| # | Temuan | Tingkat |
|---|--------|---------|
| 1 | Semua perintah `vg` crash di Python 3.14 (`%` tak di-escape di `help=`, `__main__.py:73`) | **Bug, mudah diperbaiki** |
| 2 | IDX memblokir IP VPS ini, baik `curl` biasa maupun `curl_cffi` (HTTP 403 "Just a moment") | **Batasan deployment** |
| 3 | Dashboard, password gate, dan engine berfungsi penuh di VPS | Lulus |
| 4 | 1415 tes lulus (dengan patch #1); 26 gagal tanpa patch | Info |
| 5 | Catatan keamanan kecil (HTTP polos, tanpa CSP, lockout) | Rendah |

## 1. Bug: CLI crash di Python 3.14

- Gejala: `vg --help` (dan setiap subperintah) berhenti dengan `ValueError: badly formed help string`.
- Penyebab: Python 3.14 memvalidasi string `help=` argparse saat parser dibangun. `src/vg/__main__.py:73` berisi `(>5% + insider)` dengan `%` tunggal. Baris 220-221 sudah benar (`%%`).
- Perbaikan (1 baris): `(>5%% + insider)`.
- Status: saat laporan ini ditulis, patch hanya ada di salinan VPS uji. **Pembaruan 12 Nov (malam): repo utama sudah memakai `%%` di baris 73**, jadi bug ini sudah tertutup. CI di Python 3.14 belum dipastikan.
- Bukti: tanpa patch, `pytest` menghasilkan 26 gagal (`test_reminder`, `test_tradeflow`, `test_web_app_wiring`, dll.); dengan patch 1415 lulus. Jadi suite tes sudah menangkapnya, tapi belum pernah dijalankan di Python 3.14.
- Dampak: Ubuntu 26.04 memakai Python 3.14 secara default. Siapa pun yang deploy di Ubuntu terbaru akan terkena ini.

## 2. IDX memblokir VPS ini

- IP ini terdaftar di AS133800 PT Biznet Gio Nusantara (Bogor, ID), yaitu ASN cloud/hosting.
- `curl` biasa: halaman "Sorry, you have been blocked" (Cloudflare).
- `curl_cffi` impersonate Chrome (transport yang dipakai proyek): HTTP 403 "Just a moment...".
- Kesimpulan: Cloudflare memblokir berdasarkan jenis jaringan (ASN), bukan lokasi. Lokasi Indonesia tidak membantu. Ini sesuai catatan di `RENCANA-MIGRASI-VPS.md` dan `scripts/vps_preflight.sh`.
- Dampak: collector IDX (`collect-price`, `collect-index`, `collect-halts`, dll.) tidak bisa berjalan langsung di VPS ini.
- Pilihan: (a) VPS hanya sebagai replika dashboard (`sync_replica.sh`), (b) mode hybrid `VG_IDX_PROXY` lewat tunnel dari PC rumah, (c) coba penyedia lain dengan ASN residensial.
- Belum diuji: feed arjum (`VG_FEED_*`), karena tidak ada API key. Itu sumber "Cloudflare-free" dan kemungkinan tetap jalan dari VPS.

## 3. Yang berfungsi

- Instalasi: `pip install -e ".[web]"` sukses di Python 3.14 (curl_cffi 0.16.3, psycopg 3.3.8, fastapi 0.162.4, pydantic 2.14.3).
- `vg init-db`: 38 tabel dibuat di Postgres 18.
- Data sintetis: 40 saham × 90 hari, 21.600 baris broker, 240 baris kepemilikan, 90 baris indeks.
- `vg compute --backfill 2026-10-01 2026-11-11`: 30 hari bursa, 3.953 sinyal.
- Dashboard (`scripts/serve.sh`, loopback 127.0.0.1:8787):
  - 28 rute diuji: semua 200, kecuali `/coverage/missing` 400 (butuh parameter) dan 404 yang diharapkan.
  - Waktu respons 0,001-0,27 detik. Tidak ada traceback atau error Jinja di halaman.
  - Tampilan di browser (Screener, detail saham BBRI): rapi, 0 error konsol.
- Password gate:
  - Tanpa kredensial: 401 di semua rute kecuali `/healthz`. `/docs` dan `/openapi.json` juga 401.
  - 8 kegagalan berturut-turut: 429 selama 10 menit (sesuai `auth.py`).
  - Path traversal dan SQL injection di `/stock/...`: 404, tidak bocor.
- Server menolak start di host non-loopback tanpa `VG_WEB_PASSWORD` (sesuai desain; tidak saya uji ulang).

## 4. Catatan keamanan dan UX (rendah)

1. Basic auth lewat HTTP polos mengirim password tanpa enkripsi. Aman bila hanya lewat tunnel (SSH/Tailscale). Untuk akses publik perlu HTTPS di depannya (reverse proxy).
2. Tidak ada header `Content-Security-Policy` dan `Strict-Transport-Security`. Header lain sudah baik (`X-Frame-Options: DENY`, `nosniff`, `no-store`, `Referrer-Policy`).
3. Lockout 429 berlaku per alamat klien dan juga memblokir kredensial yang benar dari alamat yang sama. Di belakang reverse proxy semua pengguna bisa tampak satu alamat, sehingga satu penyerang bisa mengunci semua orang.
4. `vg status` memberi peringatan `FileNotFoundError: 'gh'` (GitHub CLI tidak terpasang). Pesannya kurang jelas; sebaiknya "gh tidak terpasang".
5. `/track-record` dan `/eval` memiliki ukuran respons identik, begitu juga `/system` dan `/health` (kemungkinan alias). Perlu konfirmasi bila itu disengaja.
6. Dengan data sintetis, layar menampilkan "BPI has not been computed" karena `done_by_price` kosong. Itu perilaku yang diharapkan, bukan bug.

## 5. Kondisi VPS sekarang

- Berjalan: dashboard di 127.0.0.1:8787 dengan password gate (hanya loopback, tidak terbuka ke internet). Port yang terbuka dari luar tetap hanya 22. `ufw` nonaktif.
- Berubah di VPS: paket (python3-venv, build-essential, libpq-dev, postgresql), `~/vektor-gauss`, `.venv`, `.env` (chmod 600), database `vektorgauss` dan `vg_pytest`, role Postgres `vg`.
- Dikembalikan: instance tanpa password di port 8788 sudah dihentikan; tunnel SSH lokal sudah ditutup.
- Belum dibersihkan: `/tmp/seed.py`, `/tmp/vg-serve*.log` di VPS.

## 6. Tindak lanjut yang disarankan

1. ~~Perbaiki baris 73 di repo utama (`%` → `%%`)~~ (sudah). Tinggal jalankan CI di Python 3.14.
2. Putuskan peran VPS ini: replika dashboard saja atau hybrid (lihat #2).
3. Setelah selesai uji: hapus file kunci SSH uji dari folder yang tersinkron ke cloud, ganti key di dashboard penyedia, dan buang data sintetis (`drop database vektorgauss`).
4. Semua kredensial uji (password gate dan password database) bersifat sementara dan hanya untuk pengujian. Jangan dipakai ulang, dan anggap yang pernah tercetak di log sesi sudah terbuka.
