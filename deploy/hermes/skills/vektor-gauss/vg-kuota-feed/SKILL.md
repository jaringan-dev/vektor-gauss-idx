---
name: vg-kuota-feed
description: "Menjaga kuota feed arjum: memeriksa sisa, memperkirakan biaya, dan memutuskan kapan idx-edge boleh dipakai."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, kuota, arjum, idx-edge, mcp]
---

# vg-kuota-feed

Pakai sebelum memakai alat `idx-edge` lebih dari sekali, dan saat pemilik bertanya soal kuota.

## Fakta

- Satu akun, satu kuota harian, dipakai bersama oleh EOD dan oleh Anda. Reset pukul 00:00 WIB.
- EOD butuh sekitar 1.700 panggilan per hari bursa (sekitar 700 tanpa done details). Backfill malam (00:10) memakai sisanya.
- Batas akun 21.000 per hari sampai paket berakhir sekitar 6 Des 2026, lalu 1.000 per hari. Setelah itu kuota tidak cukup untuk EOD
  penuh, jadi `idx-edge` praktis tidak boleh dipakai kecuali pemilik memutuskan lain.
- Yang dihitung adalah permintaan ke feed, bukan panggilan alat: `laporan_keuangan` dengan `report_type=all` = 3; daftar harga
  = 1 per kode. Parameter salah tetap memotong kuota.

## Memeriksa sisa

`status` memuat baris kuota dari pemeriksaan terakhir (pagi 08:00 dan akhir EOD), jadi angkanya bisa beberapa jam lebih tua;
sebutkan itu. Jangan memanggil `idx-edge` hanya untuk melihat kuota.

## Aturan pakai

1. Data historis (harga harian, broker, kepemilikan, sinyal) SELALU dari `vg-ops`; sudah tersimpan sejak 2023.
2. `idx-edge` hanya untuk: harga saat ini, chart intraday, top mover hari ini, laporan keuangan, transaksi insider, market cap.
3. Paling banyak 3 panggilan per pertanyaan. Butuh lebih: sebut perkiraan biayanya, tunggu persetujuan pemilik.
4. Selalu pakai `fields` dan batas kecil (`limit`, `n`, `per_page`).
5. Bila sisa kuota di status di bawah 2.000 sebelum pukul 21:30 pada hari bursa, jangan pakai `idx-edge`; EOD lebih penting.
6. Setelah memakai, laporkan `_meta.biaya_kuota`.
