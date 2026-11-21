---
name: vg-analisa-saham
description: "Ringkasan satu saham dari data Vektor Gauss yang tersimpan: harga, arus asing, broker, tag sinyal, kepemilikan KSEI."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, saham, idx, bandarmology, sql]
---

# vg-analisa-saham

Pakai saat pemilik menyebut satu kode saham dan ingin tahu "ada apa dengan X". Semua dari database (0 kuota); feed hanya bila
pemilik minta harga saat ini.

## Langkah

Ganti `XXXX` dengan kode saham (4 huruf, huruf besar). Jalankan lewat `sql_baca`, satu per satu.

1. Harga dan arus asing 10 sesi terakhir:
```sql
SELECT session_date, close, change, round(value/1e9, 1) AS nilai_miliar,
       round((foreign_buy_vol - foreign_sell_vol) * close / 1e9, 1) AS net_asing_miliar
FROM price_bars WHERE ticker = 'XXXX' ORDER BY session_date DESC LIMIT 10
```
2. Broker pembeli bersih terbesar pada sesi terakhir (tabel ini hanya memuat 20 pembeli bersih teratas, tanpa penjual bersih):
```sql
SELECT broker_code, side_flag, round((buy_val - sell_val)/1e9, 2) AS net_miliar, buy_avg
FROM broker_flows WHERE ticker = 'XXXX' AND session_date = (SELECT max(session_date) FROM broker_flows WHERE ticker = 'XXXX')
ORDER BY buy_val - sell_val DESC LIMIT 8
```
3. Tag sinyal 30 hari terakhir dan hasilnya sejauh ini (`ret2_h5`: hasil 5 sesi versi 2, masuk di VWAP sesi berikutnya; kosong = belum matang):
```sql
SELECT session_date, tag, round(ret2_h5 * 100, 2) AS hasil_5_sesi_persen,
       CASE WHEN session_date >= DATE '2026-11-09' THEN 'periode forward, hitung ulang malam' ELSE 'in-sample' END AS sampel
FROM signal_log
WHERE ticker = 'XXXX' AND session_date > current_date - 30 ORDER BY session_date DESC LIMIT 20
```
   Catatan sampel: sejak 9 Nov 2026 (`FREEZE_SINCE`) baris `signal_log` adalah hasil hitung ulang tiap malam, BUKAN catatan forward test
   (itu `signal_snapshot`, dinilai di halaman Track record). Sebutkan begitu bila menampilkan hasilnya. Tag `KSEI-INST-AKUM`, `KSEI-RITEL-EXIT`,
   `KSEI-KONFIRM` dan `KSEI-DIVERGEN` (KSEI v1) sudah dikeluarkan dari semua verdict: boleh disebut muncul, tapi bukan pola yang sedang diuji.
   Jangan pakai `ret_h5` (versi 1, entri di harga penutupan hari sinyal, sudah diganti).
4. `kepemilikan("XXXX", 6)` untuk asing / institusi lokal / individu lokal per bulan.
5. Hanya bila diminta harga sekarang: `harga_terkini` dari `idx-edge` (1 kuota; sebutkan biayanya).

Bila sebuah kueri gagal karena nama kolom, panggil `skema("nama_tabel")` lalu perbaiki; jangan menebak berulang.

## Menyusun jawaban

- Baris pertama: harga penutupan terakhir dan tanggalnya.
- Lalu tiga atau empat butir: arah arus asing, siapa pembeli bersih, tag yang muncul, perubahan kepemilikan.
- `side_flag` F = broker asing, D = domestik.
- Tag adalah hipotesis yang sedang diuji. Untuk tahu apakah sebuah tag punya edge, lihat skill `vg-evaluasi-pola`.
- Tidak ada ajakan beli, jual atau tahan, dan tidak ada target harga.
