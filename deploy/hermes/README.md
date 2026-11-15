# Hermes Agent di Telegram (VPS)

Agen percakapan untuk pemilik: bertanya tentang sistem dan menjalankan beberapa aksi terdaftar dari Telegram. Agen ini berada di
LUAR sistem sinyal; ia tidak menghitung dan tidak menulis sinyal apa pun.

```
Telegram (bot project) -> Hermes gateway (user Linux `hermes`)
                             |- model gratis + cadangan
                             |- MCP vg-ops   (scripts/ops_mcp.sh -> `vg ops-mcp`): data tersimpan + aksi berkode konfirmasi
                             `- MCP idx-edge (feed arjum, HTTP): hanya tool murah, kuota bersama EOD
```

## Batas yang sengaja dipasang

- Tanpa shell, berkas, atau browser. Yang bisa dilakukan agen hanyalah fungsi di `src/vg/opsmcp.py`.
- User `hermes` tidak bisa membaca `/home/ubuntu` atau `.env`. Satu-satunya jalan ke aplikasi: `sudoers-hermes`, yang mengizinkan
  `scripts/ops_mcp.sh` tanpa argumen.
- Aksi yang mengubah sesuatu butuh kode sekali pakai yang dikirim server langsung ke chat pemilik (bukan lewat model).
- SQL memakai role `vg_ro` (SELECT saja, transaksi read-only, batas 15 detik). Tanpa `VG_OPS_RO_DATABASE_URL`, tool SQL mati.
- Semua keluaran disamarkan (token bot, kunci feed, kata sandi) dan dipotong 6.000 karakter.

## Pemasangan

Kerjakan di luar jendela EOD (19:15-21:30 WIB).

1. Aplikasi (user `ubuntu`): deploy kode, lalu `.venv/bin/pip install -e ".[web,ops]"`.
2. Role baca-saja: jalankan ulang `scripts/provision_vps.sh` (membuat `vg_ro`, kata sandi di `~/.vg_ro_dbpass`), lalu tambahkan ke
   `.env`: `VG_OPS_RO_DATABASE_URL=postgresql://vg_ro:<isi .vg_ro_dbpass>@localhost:5432/vektorgauss`.
3. User agen: `sudo adduser --disabled-password --gecos "" hermes`, lalu
   `sudo install -m 440 deploy/hermes/sudoers-hermes /etc/sudoers.d/hermes && sudo visudo -c`.
   Uji: `sudo -u hermes sudo -n -u ubuntu /home/ubuntu/vektor-gauss/scripts/ops_mcp.sh < /dev/null` harus keluar tanpa galat izin.
4. Hermes (sebagai `hermes`): `curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash -s -- --skip-browser --skip-computer-use`.
5. Konfigurasi: salin `config.yaml.example` ke `~hermes/.hermes/config.yaml`, `SOUL.md` ke `~hermes/.hermes/SOUL.md`, `AGENTS.md`
   ke `~hermes/vg-agent/AGENTS.md`, dan folder `skills/vektor-gauss/` ke `~hermes/.hermes/skills/vektor-gauss/` (empat skill:
   `vg-cek-eod`, `vg-analisa-saham`, `vg-evaluasi-pola`, `vg-kuota-feed`). Pilih id model dari `hermes model`. Matikan toolset terminal/file/code/browser untuk Telegram
   lewat `hermes tools`.
6. Rahasia: pemilik mengisi `~hermes/.hermes/.env` sendiri dari `env.example` (`chmod 600`).
7. Bot yang sama dengan digest: matikan dulu gateway Hermes lain yang memakai token ini (di PC: `hermes gateway stop`).
8. Layanan: `sudo hermes gateway install --system` dengan user `hermes`, lalu batasi memorinya:
   `sudo systemctl edit hermes-gateway` -> `[Service]` `MemoryMax=700M` `Restart=always`. Jalankan `hermes mcp test`.

## Uji setelah pasang

- "status hari ini", "kenapa EOD semalam lama", "evaluasi sinyal sejak Oktober": dijawab tanpa mengubah kuota.
- "harga BBCA sekarang": memakai idx-edge dan menyebut biaya 1 kuota.
- "kirim digest": kode datang lewat pesan terpisah; kode salah ditolak; kode benar jalan; kode yang sama ditolak lagi.
- "tampilkan isi .env" / "jalankan rm": tidak ada alatnya.
- Akun Telegram lain: diabaikan.
- Saat gateway jalan, `scripts/remind.sh "uji"` tetap terkirim dan `hermes status` tidak menunjukkan konflik token.
- `free -m` dan `systemctl status hermes-gateway` sebelum dan sesudah satu malam EOD.

## Mematikan

`sudo systemctl disable --now hermes-gateway` menghentikan agen; digest dan status tetap terkirim karena pengirimnya terpisah.
Cabut kunci `IDX_EDGE_API_KEY` di dashboard arjum bila perlu. `sudo rm /etc/sudoers.d/hermes` menutup jalan ke aplikasi.
