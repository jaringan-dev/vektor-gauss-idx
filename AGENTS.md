# Aturan untuk agen yang bekerja di repo ini

Berlaku untuk setiap agen coding atau chat yang bekerja di folder ini (Hermes CLI di PC, Claude Code, dan lain-lain). Bot Telegram
Hermes di VPS punya aturannya sendiri di `deploy/hermes/AGENTS.md`. Setiap aturan di bawah lahir dari kejadian nyata (tanggal di
kurung). Kalau ragu: berhenti, jelaskan, dan tanya pemilik.

## 1. Repo git adalah satu-satunya sumber kebenaran
- **Never edit files in `~/vektor-gauss` on the VPS directly**: tidak ada `cp`, `scp`, `rsync`, `sed -i`, atau editor ke folder app
  yang sedang berjalan. Alurnya selalu: ubah di repo → test → commit → push → deploy. (16 Nov 2026: folder live diedit seharian,
  route `/retail-flow` hanya ada di server; deploy dari repo akan membuatnya 404.)
- `/health` dan status Telegram memberi peringatan "App folder" bila folder app punya perubahan yang tidak ada di git.

## 2. Deploy
- Hanya dengan izin pemilik untuk deploy itu, dan di luar jendela EOD **18:45** sampai sekitar 21:30 WIB pada hari bursa.
- Urutan: `git status` di VPS harus bersih (kalau tidak: berhenti dan laporkan) → backup `~/vg-src-before-<nama>` →
  `git merge --ff-only origin/main` → `python -m py_compile` + `pytest` → `sudo systemctl restart vg-web` hanya bila kode web
  berubah → cek `/healthz` dan halaman yang berubah.
- File percobaan, skrip sekali pakai, dan log: di `/home/ubuntu/vg-scratch/` (VPS) atau di PC, tidak pernah di folder app.
  Hapus setelah selesai. (16 Nov: 30 file `check_bf_*.py` / `analyze_*.py` tertinggal di folder app.)

## 3. Kuota feed (arjum) dipakai bersama EOD
- Perintah yang memanggil feed (`vg collect-*`, `broker-deep`, `broker-illiquid`, `collect-done-details`, `collect-price-history`,
  MCP `idx-edge`) perlu izin pemilik dengan perkiraan jumlah panggilan. Analisa selalu dari tabel yang sudah tersimpan.
- Jangan pernah menjalankan dua backfill feed **at the same time**. `broker-illiquid` dan `broker-deep` kini menolak run kedua
  (kunci di `src/vg/runlock.py`); jangan mengakalinya. Cek sisa kuota di `/health` dulu; jangan di jendela EOD.
  (17 Nov 07:22: `broker-illiquid` dijalankan dua kali bersamaan, kuota tinggal 152 untuk EOD malam itu.)

## 4. Perubahan kode
- Setiap perubahan disertai test; `pytest` harus lulus (CI menjalankannya). Jangan melemahkan atau menghapus test supaya lulus:
  test yang gagal berarti ada yang perlu dipahami.
- Jangan memperbaiki dengan menebak. Cari akar masalahnya dan buktikan dengan data. (17 Nov: digest mingguan gagal karena pesan
  dipotong di tengah `<pre>`; "perbaikannya" mengganti `parse_mode` ke `"plain"`, nilai yang tidak ada di Telegram, sehingga
  SEMUA notifikasi gagal.)
- Konstanta bersama dipakai dari sumbernya (`RETAIL_BROKERS`, `FOREIGN_BROKERS`), tidak ditulis ulang. Error ditampilkan,
  tidak ditelan (`except: pass`).

## 5. Bahasa di web dan Telegram
- Deskriptif, tanpa saran beli/jual/hindari ("buy", "avoid", "watchlist (buy stocks)"); lihat `narrative.FORBIDDEN`.
- Ide yang belum diuji diberi label **Not tested**. Klaim "pola X mendahului kenaikan" baru boleh tampil setelah diuji lewat
  kerangka yang ada (`research.py`, `edge_inference.py`: selisih terhadap pasar, biaya, uji ganda), bukan skrip probabilitas cepat.

## 6. Catatan dan laporan
- Tulis hanya yang sudah dicek, dari output nyata (`/health`, log, query), bukan dari ingatan. Sebutkan yang belum diverifikasi.
  (17 Nov: catatan harian menulis "K7 3 hari sisa" padahal `/health` 100% selesai.)
- Rahasia (`.env`, token bot, kunci SSH, password) tidak pernah dicetak, disalin, atau di-commit.

## Rujukan
`ARCHITECTURE.md` (peta kode, halaman, perintah), `README.md`, `deploy/hermes/README.md` (bot Telegram di VPS).
