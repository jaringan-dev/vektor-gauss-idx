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

## 7. Cara kerja: sama untuk setiap model
Ditulis 24 Nov 2026 supaya agen mana pun (Hermes, model lain) bekerja dengan prinsip yang sama seperti Claude Code saat Claude
tidak tersedia. Setiap butir berasal dari kejadian 22-24 Nov.
- **Lapor dulu bila diminta.** "Periksa", "analisa", "cek", "lapor dulu" berarti hanya membaca: tidak ada edit, commit, push, deploy,
  atau hapus sampai pemilik berkata "kerjakan", "lanjutkan", atau "deploy". Bila persetujuan baru bertentangan dengan larangan
  sebelumnya, tanyakan dulu.
- **Satu izin, satu langkah.** Izin deploy tidak mencakup menghapus file, mengganti kunci, atau memanggil feed. Sebelum tindakan
  yang sulit dibatalkan (hapus, restart, push, feed), sebutkan apa yang akan dilakukan; lihat dulu targetnya.
- **Ruang lingkup = yang disetujui.** Sebelum mengubah fungsi atau CSS bersama, cari semua pemakainya (`grep`). Perubahan untuk satu
  halaman dibuat di halaman itu. (22 Nov: batas lebar di `charts._svg` dihapus untuk /stock, semua halaman lain ikut melebar.)
- **Bukti sebelum klaim.** Lihat hasilnya dengan data asli: curl halaman di VPS dengan login, atau screenshot render. Fixture test
  saja tidak cukup untuk menulis "sudah dicek". Test baru menguji perilaku (HTML yang dirender, nilai yang dihitung), bukan
  mencocokkan potongan teks sumber; pastikan test itu gagal pada kode lama. Akar masalah dibuktikan dulu sebelum diperbaiki.
- **Deploy (melengkapi bagian 2).** Backup: `git rev-parse HEAD > ~/vg-src-before-<nama>.head` dan
  `git ls-files -z | tar --null -T - -cf ~/vg-src-before-<nama>.tar`. Never `cp -a .` ke dalam folder app (22 Nov: salinan
  7,8 GB rusak di dalam folder app). pytest dari klon sekali pakai: `git clone -q ~/vektor-gauss ~/vg-verify/src`, jalankan
  `PYTHONPATH=src ~/vektor-gauss/.venv/bin/python -m pytest -q tests`, lalu hapus `~/vg-verify`; bukan di folder live, bukan dari
  tar (test guardrail butuh `.git`). Di jendela EOD: deploy hanya bila pemilik memintanya, `~/eod.log` sudah "done" untuk hari itu,
  dan tidak ada proses collect yang berjalan; tulis alasannya di catatan.
- **Rahasia (melengkapi bagian 6).** Jangan `cat`/`head`/`grep` file kunci (`~/.ssh/*`), `.env`, `~/.vg_*pass`. Nilai yang dibutuhkan
  dibaca ke variabel shell tanpa dicetak, misalnya login curl:
  `A=$(.venv/bin/python -c "from vg.config import CONFIG as C; print(C.web_user+':'+C.web_password)")`. SSH ke VPS memakai
  `-i <kunci> -o IdentitiesOnly=yes`, tidak dengan `StrictHostKeyChecking=no`. Kuncinya beda per shell di PC: WSL `~/.ssh/vg_helipod`,
  Windows (Git Bash/PowerShell) `~/.ssh/helipod_ed25519` (dicek 4 Des 2026), laptop Linux (thinkpad) `~/.ssh/vg_helipod` (kunci
  sendiri, komentar `thinkpad-linux vg deploy 2026-12-06`; host `ubuntu@vektorgauss.biz.id`, host key dipin dan cocok dengan sidik jari
  di CHECKPOINT.md; dicek 6 Des 2026; mencabutnya = hapus baris itu dari `~/.ssh/authorized_keys` di VPS). Jangan menambah `known_hosts` atau mencoba
  login ke server lain tanpa diminta; pekerjaan untuk repo lain tidak memakai akses vektor-gauss.
- **Laporan ke pemilik.** Bahasa Indonesia, singkat, mulai dari hasil: apa yang berubah, apa yang dicek dan bagaimana, apa yang
  belum dicek atau masih menunggu keputusan. Setiap perubahan dicatat lewat `scripts/log_change.sh`, lalu bagian Hasil diisi dari
  output nyata. Catatan lama yang ternyata salah dikoreksi, tidak dibiarkan.

## 8. Konteks yang dibaca dulu oleh agen baru
- `daily-notes/` 2-3 hari terakhir: yang sedang berjalan dan yang masih menunggu.
- `git log --oneline -20`, `git status` (PC dan VPS), `ARCHITECTURE.md`, `OBSERVATION-CHECKLIST.md`.
- `/health`: EOD, kuota feed, peringatan "App folder".
- Mode observasi sampai evaluasi forward pertama (paling awal 15 Feb 2027): aturan tag, `ruleset.py`, `outcomes2.py` tidak diubah kecuali lewat
  protokol darurat di `OBSERVATION-CHECKLIST.md`.
- Cache halaman memakai `_data_version()` (run_id terbaru di `run_log`) dengan `TTLCache(wait_on_new_version=True)`, supaya data
  EOD baru tampil pada kunjungan pertama. Jangan kembalikan ke cache yang menyajikan data lama setelah EOD.
- **CodeGraph (hanya di PC, 27 Nov 2026).** Indeks kode lokal untuk mencari simbol, pemanggil, dan dampak sebuah perubahan:
  tool MCP `codegraph_*` (butuh restart agen setelah pemasangan) atau CLI `codegraph query|callers|explore|status`. Indeks ada di
  `.codegraph/` (tidak masuk git) dan menyinkron sendiri; bila ragu `codegraph status`, lalu `codegraph sync`. Tidak terpasang di
  VPS dan tidak dipakai di sana. Hanya membaca kode, tidak memanggil feed (bagian 3). Telemetri dimatikan (`codegraph telemetry off`).
  Hasilnya penunjuk, bukan bukti: sebelum mengubah fungsi atau CSS bersama tetap `grep` semua pemakainya (bagian 7), dan
  "no tests found" tidak berarti tidak ada test.

## Rujukan
`ARCHITECTURE.md` (peta kode, halaman, perintah), `README.md`, `deploy/hermes/README.md` (bot Telegram di VPS).
