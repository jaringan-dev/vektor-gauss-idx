---
name: vg-evaluasi-pola
description: "Membaca hasil uji pola Vektor Gauss dengan jujur: edge, selang kepercayaan, q-value, in-sample lawan forward."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, statistik, backtest, forward-test]
---

# vg-evaluasi-pola

Pakai saat pemilik bertanya "pola mana yang bagus?", "apakah tag X berguna?", atau minta ringkasan evaluasi.

## Alat

- `evaluasi_sinyal(sejak)`: edge per tag pada H+1, H+5, H+10 dan hit rate. Tanpa `sejak` ada dua blok: seluruh riwayat (in-sample)
  dan forward.
- `hasil_riset("edge")`: per pola dan horizon, edge kotor dan bersih biaya dengan selang kepercayaan bootstrap dan q-value.
- `hasil_riset("riset")`, `hasil_riset("risiko")`: uji pola dengan kontrol ukuran/likuiditas, dan uji aturan stop/target.
- `paper_report`: paper trading mekanis.
- `cakupan="liquid"` adalah yang relevan untuk diperdagangkan; `"all"` memuat saham tipis yang sulit dieksekusi.

## Cara membaca

- Edge = return tag dikurangi return rata-rata pasar pada hari yang sama. Yang dibaca adalah edge BERSIH biaya (`net`), bukan kotor.
- Selang kepercayaan (`net low` sampai `net high`) yang melewati nol berarti belum terbukti.
- `q` di bawah 0,10 berarti lolos koreksi uji berganda. q besar dengan angka edge bagus = kemungkinan besar kebetulan.
- `n` dan `days` kecil = bukti tipis, berapa pun angkanya.
- In-sample dipakai saat aturan dibuat, jadi cenderung terlalu bagus. Yang menentukan adalah blok FORWARD (sinyal sejak
  `VG_FORWARD_SINCE`, 9 Nov 2026); evaluasi forward paling awal sekitar 12 Feb 2027. Sebelum itu, katakan "masih terlalu dini".

## Menyusun jawaban

1. Sebutkan tanggal hasil dihitung (baris pertama keluaran `hasil_riset`).
2. Paling banyak lima pola: nama, horizon, edge bersih, selangnya, q, n.
3. Pisahkan jelas: "lolos uji" (q kecil dan selang di atas nol), "belum terbukti", "negatif".
4. Jangan mengubah hasil ini menjadi saran transaksi. Jangan menjalankan ulang riset; alat ini hanya membaca hasil tersimpan.
