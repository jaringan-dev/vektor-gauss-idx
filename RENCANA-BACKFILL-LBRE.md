# Rencana backfill LBRE (laporan bulanan registrasi pemegang efek), 18 Nov 2026

Tujuan: mengisi `free_float_monthly` (`holders`, `holders_prev`, `holders_basis`, plus free float) dari semua laporan sejak Jul 2023, untuk uji pra-registrasi
"jumlah pemegang saham" (`PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md`, `src/vg/holders_research.py`). Backfill hanya MENGUMPULKAN data. Tidak ada kueri
return per sinyal yang dijalankan sebelum aturan dibekukan di `CHECKPOINT.md`.

## 1. Fakta yang sudah dicek (18 Nov 2026)
- IDX punya pengumuman "Registrasi Pemegang Efek" sejak **Jul 2023** (2023-07-07: 234 laporan; 2023-08-08: 154; 2023-09-07: 159; 2023-12-07: 202; 2024-01-08: 372;
  2024-03-07: 178; 2025-03-07: 219; 2025-10-08: 152; 2026-10-08: 203). 2023-06-07 dan 2023-03-07: 0. Jadi rentang = 41 bulan pengumuman (Jul 2023 sampai Nov 2026).
- Dua templat PDF: baris `Jumlah Pemegang Saham` (sampai sekitar Jan 2026, sudah dibaca parser sejak `9a52ec4`) dan `Pemilik SID` (sejak sekitar Jun 2026).
  Tanggal pergantian persisnya belum dicari; perubahan bulanan dihitung dalam satu laporan, jadi tidak perlu.
- Sekitar 3% laporan tidak punya tabel yang dikenali (`no_table`: 22-24 per jendela 10 hari di log EOD; contoh LIVE, Jun 2026). Itu celah yang sudah ada, bukan akibat backfill.
- Baris yang sudah tersimpan (Agu-Nov 2026) punya `holders_sid` tetapi `holders`, `holders_prev`, `holders_basis` masih kosong; hanya 67 dari 1.849 baris yang PDF-nya ada di arsip,
  jadi satu-satunya jalan mengisinya adalah mengunduh ulang (`--refetch`).
- Relay IDX dari VPS = SOCKS di `127.0.0.1:1080`, dibuka `ssh -R` oleh Task Windows `VektorGauss-Relay` **hanya hari bursa 18:30-21:00** (jendela EOD; 19:00-22:30 saat rencana ini ditulis 18 Nov, diubah 19 Nov). Di luar itu port 1080 mati.
  VPS (IP pusat data) tidak bisa menjangkau IDX tanpa relay.

## 2. Pendekatan
- **Relay tambahan di port 1081**, dibuka dari PC rumah ini (IP rumah yang sama dengan relay Windows): `ssh -i ~/.ssh/vg_helipod -o IdentitiesOnly=yes -o ExitOnForwardFailure=yes
  -o ServerAliveInterval=30 -N -R 127.0.0.1:1081 ubuntu@<VPS-IP>` (dibungkus loop agar tersambung ulang). Port berbeda dari 1080 supaya tidak pernah bentrok dengan relay EOD
  yang naik jam 18:30. Skrip memakai `VG_IDX_PROXY=socks5h://127.0.0.1:1081` hanya untuk prosesnya sendiri.
- **Skrip `scripts/backfill_lbre.sh`**, memanggil `vg collect-free-float --backfill A B [--refetch]` per bulan pengumuman, bulan terbaru dulu (jika berhenti di tengah jalan,
  bulan paling relevan sudah masuk). 41 chunk. Chunk yang berakhir pada/sesudah 25 Sep 2026 memakai `--refetch` (isi `holders*` pada baris lama); chunk lama melewati
  pengumuman yang sudah tersimpan, jadi menjalankan ulang hanya memakai satu permintaan daftar per hari.
- Hanya IDX; **tidak memakai kuota feed arjum** (`AGENTS.md` bagian 3 tidak berlaku). Sekuensial, jeda 0,3 detik per PDF, sama dengan kolektor harian.
- Setiap PDF masuk arsip mentah (`idx_lbre_pdf`, aturan arsip 10 Nov), jadi parser berikutnya bisa membaca ulang tanpa IDX.

## 3. Pagar pengaman (diuji di `tests/test_backfill_lbre_script.py`)
| Risiko | Pagar |
|---|---|
| Bentrok dengan EOD | Pada hari bursa tidak memulai chunk setelah 18:45 WIB dikurangi 35 menit; berhenti dengan pesan, tidak menunggu. Menguji `/tmp/vg-eod.lock` lalu melepasnya seketika (tidak pernah menahan kunci EOD, yang bisa membuat EOD terlewat). |
| Dua backfill sekaligus (kejadian 17 Nov di jalur feed) | `flock` di `/tmp/vg-lbre-backfill.lock`; run kedua keluar. |
| Relay mati | Dicek sebelum tiap chunk dan setelah tiap percobaan ulang; berhenti dengan kode 5. |
| `collect` menelan error per hari | Skrip membaca `'errors': N` dari keluarannya; N > 0 diulang sampai 3 kali (jeda 60 dtk), lalu berhenti dengan kode 6. Baris statistik yang hilang dianggap gagal. Chunk gagal tidak ditandai selesai. |
| IDX memblokir IP rumah (berbagi dengan EOD) | Kesalahan beruntun menghentikan run; satu utas saja. Bila terjadi: jangan dipaksa, hentikan dan lapor. |
| Disk | Estimasi 3 GB PDF (rata-rata sekitar 95 KB; 188 PDF = 18 MB); disk bebas 16 GB sebelum mulai. Cek `df` tiap hari. |

## 4. Cara menjalankan
1. Buka relay tambahan dari PC rumah (perintah di bagian 2). Periksa di VPS: `timeout 3 bash -c 'exec 3<>/dev/tcp/127.0.0.1/1081' && echo UP`.
2. Di VPS: `cd ~/vg-scratch && VG_HOME=/home/ubuntu/vektor-gauss nohup ./backfill_lbre.sh > lbre-backfill.out 2>&1 &`
   (salinan skrip dari repo dijalankan dari `~/vg-scratch`, lokasi skrip sekali pakai menurut `AGENTS.md` bagian 2; setelah di-commit dan di-deploy, `scripts/backfill_lbre.sh`).
   Opsi: `LBRE_DRY_RUN=1` (hanya rencana), `LBRE_MAX_CHUNKS=1` (satu chunk), `LBRE_FROM`, `LBRE_TO`, `LBRE_REFETCH_FROM`, `LBRE_PROXY`.
3. Lanjut setelah berhenti (jendela EOD, relay mati, sesi PC ditutup): ulangi langkah 1-2. Chunk selesai dicatat di `~/vg-scratch/lbre-backfill.done`; progres dan alasan berhenti di `lbre-backfill.log`.
4. Hentikan: `pkill -f backfill_lbre.sh` (baris yang sudah di-commit per hari tetap tersimpan) lalu hentikan loop relay di PC.

## 5. Jadwal dan estimasi
- Beban: sekitar 41 bulan x 850-900 laporan = **±35 ribu PDF** + ±900 permintaan daftar harian.
- **Terukur (18 Nov 2026, chunk pertama 2026-11-01..11-18 dengan `--refetch`):** 1064 pengumuman dalam 1687 detik = **1,59 detik per pengumuman** (1035 tersimpan, 29 `no_table` = 2,7%).
  Laju ini dibatasi CPU VPS untuk membaca PDF (proses memakai ±65% satu inti), bukan jeda 0,3 detik atau jaringan. Estimasi awal 1,6 detik ternyata tepat.
- Total: 41 bulan x ±900 pengumuman = **±37 ribu** pengumuman (perkiraan; jumlah per bulan belum diketahui) = **±16 jam**.
- Karena pada hari bursa chunk baru tidak dimulai setelah 18:10 WIB, kapasitas hari pertama (mulai 08:21, sampai ±18:10) = ±22 ribu pengumuman, kira-kira 23 bulan. Sisanya
  (±7 jam) selesai pada hari bursa berikutnya bila skrip dijalankan lagi pagi hari (relay tambahan dibuka ulang), atau dalam satu akhir pekan. Relay tambahan dan sesi PC harus hidup selama itu.

## 6. Verifikasi selesai (tanpa membuka return)
1. `lbre-backfill.log` berakhir dengan `LBRE backfill finished: 41 chunks`, dan `lbre-backfill.done` memuat semua chunk.
2. Cakupan per bulan: `SELECT month_end, count(*), count(holders), count(holders_prev) FROM free_float_monthly GROUP BY 1 ORDER BY 1` harus mendekati 850-900 per bulan penuh;
   `holders_basis` terisi di semua baris yang `holders`-nya ada.
3. Setelah `holders_research.py` di-deploy: `vg research-holders --coverage` (hanya hitungan laporan dan bendera). Dilaporkan sebelum return dibuka: jumlah laporan, yang dibuang filter
   `|chg| >= 50%`, bulan pertama yang punya referensi (butuh >= 100 laporan likuid), jumlah bendera per tag dan hari bersinyal.
4. Bandingkan `holders` bulan M dengan `holders_prev` laporan M+1 sebagai pemeriksaan konsistensi data (diagnostik).

## 7. Setelah backfill
Deploy `holders_research.py` (commit dan push dulu), jalankan `--coverage`, cek angka di atas, lalu bekukan aturan di `CHECKPOINT.md` dan isi `PREREGISTRATION_FROZEN`.
Hanya sesudah itu `vg research-holders` boleh dijalankan.

## 8. Yang belum terverifikasi
- Laju dan total waktu (diukur dari run, lihat bagian 5).
- Bahwa semua 41 bulan memakai templat yang terbaca parser (diuji pada 32 PDF dari 8 periode, 31 terbaca; sisanya belum dilihat).
- Perilaku IDX terhadap puluhan ribu permintaan beruntun dari IP rumah.
- Skrip belum di-commit; jalannya memakai salinan di `~/vg-scratch`.

## 9. Setelah IDX membalas HTTP 429 (18 Nov 2026, sekitar 13:03 WIB)
- Kejadian: 10 chunk selesai (Apr-Nov 2026), lalu chunk Mar 2026 gagal total: IDX (Cloudflare) membalas 429 untuk IP rumah (juga dipakai EOD). Pemicu yang diduga:
  ±4,5 jam beruntun pada ±0,6 PDF per detik (batas IDX tidak dipublikasikan). Pada sore yang sama pemblokiran sudah lepas (uji ringan 20:07 WIB lewat relay 1080: 200).
- Perubahan (kode + skrip, dengan tes): `vg collect-free-float --delay S` (default tetap 0,3 untuk kolektor harian); skrip memakai `LBRE_DELAY` default **1,5 detik** (5x lebih lambat);
  **HTTP 429 = berhenti seketika** (`collect` melaporkan `blocked`, exit 2; skrip exit 7, tanpa percobaan ulang, chunk tidak ditandai selesai); **batas harian** `LBRE_DAILY_CAP`
  default 7000 pengumuman per tanggal kalender (exit 8; hitungan di `lbre-backfill.count`); `LBRE_CHUNK_MINUTES` default 50.
- Estimasi laju baru (BELUM terukur): ±2,8 detik per pengumuman (1,6 dari kerja CPU + 1,2 tambahan jeda) = ±1.300 per jam; 31 chunk x ±900 = ±27 ribu = ±21 jam kerja,
  yaitu 4 hari dengan batas 7000 per hari. Ukur pada chunk pertama dan koreksi angka ini.
- Relay: jalur ini butuh relay SOCKS ke IP rumah selama berjam-jam. Relay EOD (Task Windows) hanya 18:30-21:00 hari bursa; di luar itu perlu relay tambahan (PC Ubuntu port 1081)
  atau jadwal Task Windows diperpanjang (akhir pekan paling aman, tidak ada EOD).
- Jika 429 kembali: jangan dipaksa. Tunggu minimal sehari, uji SATU permintaan ringan, dan turunkan laju lagi (`LBRE_DELAY=3`, `LBRE_DAILY_CAP=4000`).
