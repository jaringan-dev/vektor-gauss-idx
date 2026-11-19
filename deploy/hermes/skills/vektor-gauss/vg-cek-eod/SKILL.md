---
name: vg-cek-eod
description: "Diagnosa EOD Vektor Gauss: apakah jalan, langkah mana yang gagal, dan apa yang perlu dilakukan pemilik."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, eod, monitoring, diagnosa]
---

# vg-cek-eod

Pakai saat pemilik bertanya "EOD jalan?", "kenapa digest belum datang?", "kenapa semalam lama?", atau saat status menunjukkan masalah.

## Yang perlu diketahui

- EOD berjalan lewat cron pukul 18:45 WIB dan biasanya selesai sekitar 21:30. Digest dikirim di akhir.
- Data IDX (harga, indeks, pengumuman) lewat relay PC rumah, yang hanya hidup di hari kerja 19:00-22:30. Feed arjum (broker, done
  details) tidak butuh relay tetapi memakai kuota.
- Gerbang kualitas bisa MEMBLOKIR perhitungan sinyal bila data harga hari itu rusak atau kurang. Itu perlindungan, bukan galat.
- Di akhir pekan atau hari libur bursa tidak ada data baru; itu wajar.

## Langkah

1. `sistem`: jam berapa sekarang, hari bursa atau bukan, apakah EOD sedang berjalan. Bila masih berjalan, katakan itu dan berhenti.
2. `status`: baca tiap baris yang bertanda peringatan.
3. Bila ada yang gagal: `riwayat_run(hanya_gagal=true)` untuk fase dan pesan galatnya.
4. Bila perlu rinciannya: `log("eod", 120)`. Cari baris `relay`, `BLOCK`, `quota`, `error`, `Killed`, `skip`.
5. Bila soal data: `mutu_data`.

## Membaca gejala

| Gejala di log atau status | Arti | Yang disampaikan |
|---|---|---|
| "home relay down" / menunggu relay | PC rumah mati atau tunnel putus | Harga IDX diisi cadangan dari feed; pemilik perlu menyalakan relay |
| `quality_gate` blocked | data harga hari itu tidak lolos | sebut temuannya dari `mutu_data`; sinyal hari itu sengaja tidak dihitung |
| "another run holds the lock" | EOD lain masih jalan | tunggu; jangan minta ulang EOD |
| `Killed` atau memori habis | proses berat dimatikan | laporkan angka memori dari `sistem` |
| kuota tersisa sedikit | lihat skill `vg-kuota-feed` | |
| "not a trading day" | hari libur | wajar |

## Menutup

Jawab dalam tiga bagian pendek: keadaan (jalan / gagal di langkah X / masih berjalan), penyebab menurut log, dan satu saran.
Menjalankan ulang EOD hanya atas permintaan pemilik, lewat `minta_aksi("jalankan_ulang_eod")`; jangan menawarkannya bila EOD
sedang berjalan atau di hari libur.
