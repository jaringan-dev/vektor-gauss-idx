---
name: vg-analisa-broker
description: "Broker summary, net broker beberapa sesi, asing vs domestik, trade flow per menit, dan transaksi besar satu saham, dari data tersimpan."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, broker, trade-flow, sql]
---

# vg-analisa-broker

Pakai saat pemilik bertanya siapa pembeli/penjual, "broker summary X", "asing masuk atau keluar", "trade flow hari ini", atau "ada
transaksi besar?". Semua dari database (0 kuota), lewat `sql_baca`, satu per langkah. Ganti `XXXX` dengan kode saham huruf besar.

## Batas data (sebut bila relevan)

- `broker_flows_full`: SEMUA broker per saham per hari, dari 2023; hari terakhir tersimpan biasanya kemarin (dihitung malam setelah
  penutupan). Cakupan saham tipis lebih pendek: cek `SELECT min(session_date), count(*) FROM broker_flows_full WHERE ticker='XXXX'`.
- Tidak ada pasangan pembeli-penjual (tidak ada "broker distribution"), tidak ada broker intraday, tidak ada orderbook.
- `trade_flow_1m` dan `trade_tape`: hanya hari-hari recorder berjalan (puluhan hari, bukan riwayat panjang), dan hari berjalan terisi
  sampai menit terakhir. Cek dulu `SELECT max(session_date), count(DISTINCT session_date) FROM trade_flow_1m`.
- `side_flag` F = broker asing, D = domestik. "Net broker asing" bukan sama dengan net asing resmi bursa (`price_bars`); sebutkan
  sumbernya.

## Resep

1. Broker summary satu hari (hari terakhir tersimpan; urut nilai beli):
```sql
SELECT broker_code, side_flag, round(buy_val/1e9,2) AS beli_miliar, round(sell_val/1e9,2) AS jual_miliar,
       round((buy_val-sell_val)/1e9,2) AS net_miliar, round(buy_val/NULLIF(buy_vol,0)) AS avg_beli, round(sell_val/NULLIF(sell_vol,0)) AS avg_jual
FROM broker_flows_full WHERE ticker='XXXX' AND session_date=(SELECT max(session_date) FROM broker_flows_full WHERE ticker='XXXX')
ORDER BY buy_val DESC LIMIT 12
```
2. Net broker 10 sesi terakhir (pembeli bersih terbesar; ganti `DESC` menjadi `ASC` untuk penjual bersih):
```sql
WITH d AS (SELECT DISTINCT session_date FROM broker_flows_full WHERE ticker='XXXX' ORDER BY 1 DESC LIMIT 10)
SELECT broker_code, side_flag, round(sum(buy_val-sell_val)/1e9,2) AS net_miliar
FROM broker_flows_full WHERE ticker='XXXX' AND session_date IN (SELECT session_date FROM d)
GROUP BY 1,2 ORDER BY 3 DESC LIMIT 8
```
3. Broker asing vs domestik per hari:
```sql
SELECT session_date, round(sum(buy_val-sell_val) FILTER (WHERE side_flag='F')/1e9,2) AS net_broker_asing_miliar,
       round(sum(buy_val) FILTER (WHERE side_flag='F')/NULLIF(sum(buy_val),0)*100,1) AS pct_beli_asing
FROM broker_flows_full WHERE ticker='XXXX' GROUP BY 1 ORDER BY 1 DESC LIMIT 10
```
4. Trade flow per menit pada hari recorder terakhir (kumulatif net beli-jual; `minute` = menit sejak 00:00, 555 = 09:15):
```sql
SELECT minute/60 || ':' || lpad((minute%60)::text,2,'0') AS jam, round((buy_val-sell_val)/1e6) AS net_juta,
       round(sum(buy_val-sell_val) OVER (ORDER BY minute)/1e6) AS kumulatif_juta
FROM trade_flow_1m WHERE ticker='XXXX' AND session_date=(SELECT max(session_date) FROM trade_flow_1m WHERE ticker='XXXX')
ORDER BY minute DESC LIMIT 20
```
5. Transaksi besar terakhir (tanda `big` dari recorder; B = pembeli agresif, S = penjual agresif menurut tanda feed):
```sql
SELECT at, side, price, lots, round(value/1e6) AS nilai_juta FROM trade_tape
WHERE ticker='XXXX' AND big AND session_date=(SELECT max(session_date) FROM trade_tape WHERE ticker='XXXX') ORDER BY id DESC LIMIT 15
```

Bila sebuah kueri gagal karena nama kolom, panggil `skema("nama_tabel")` lalu perbaiki; jangan menebak berulang. Untuk broker ritel
jangan menebak daftarnya: daftar resminya ada di kode (`RETAIL_BROKERS`) dan tampil di `/retail-flow`; arahkan pemilik ke sana.

## Menyusun jawaban

- Baris pertama: saham, tanggal data, dan sumber tabel.
- Lalu tiga sampai lima butir: broker pembeli/penjual bersih terbesar (kode, F/D, nilai), arah asing, dan bila ditanya trade flow,
  kumulatif net pada jam terakhir.
- Deskriptif: "AK net beli Rp4,87 miliar", bukan "AK sedang akumulasi". Tidak ada label Big Acc/Big Dist, tidak ada ajakan beli, jual,
  atau tahan.
- Pola broker belum terbukti memprediksi harga; bila ditanya "apakah ini bullish?", jawab bahwa itu belum teruji dan lihat
  `vg-uji-hipotesis`.
