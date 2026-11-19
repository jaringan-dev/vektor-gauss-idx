---
name: vg-peta-fitur
description: "Peta fitur Vektor Gauss: halaman dan data yang ada, yang belum ada, dan perbandingan jujur dengan fitur gaya Stockbit (broker flow, trade flow, broker distribution)."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, fitur, peta, perbandingan]
---

# vg-peta-fitur

Pakai saat pemilik bertanya "Vektor punya fitur X?", "di mana saya lihat Y?", "bisa tidak Vektor seperti Stockbit?". Anda tidak bisa
membuka halaman web; arahkan pemilik ke rutenya, dan bila datanya bisa dibaca dari database, jawab sendiri dengan skill
`vg-analisa-broker` atau `vg-analisa-saham`. Daftar di bawah bersumber dari `ARCHITECTURE.md` dan satu pemeriksaan halaman Stockbit
pada 19 Nov 2026; bila pemilik menanyakan sesuatu yang tidak ada di sini, katakan "belum saya ketahui" dan jangan menebak.

## Halaman (dibuka pemilik di dashboard)

| Kebutuhan | Rute |
|---|---|
| Daftar saham dengan tag, bukti, peringatan | `/`, `/screener` |
| Satu saham: grafik, broker map, ringkasan | `/stock/{ticker}` |
| Net asing dan net ritel (daftar) | kotak di `/`, `/retail-flow` |
| Broker: siapa mengumpulkan/melepas | `/stalker`, `/inventory` |
| Transaksi per menit dan daftar transaksi hidup | `/running-trade` |
| Top mover, ranking, rotasi sektor, indeks | `/movers`, `/ranking`, `/rotation`, `/indices` |
| Hasil uji (apakah edge nyata) | `/research`, `/pattern/{tag}`, `/track-record`, `/risk-test` |
| Kepemilikan KSEI, musiman, kalender | `/balance`, `/seasonality`, `/calendar` |
| Kesehatan sistem dan cakupan data | `/health`, `/coverage` |

## Perbandingan dengan fitur gaya Stockbit (halaman saham, 19 Nov 2026)

| Fitur Stockbit | Di Vektor Gauss |
|---|---|
| Broker Summary (beli, jual, lot, harga rata-rata per broker, satu hari) | Datanya ada di `broker_flows_full` (nilai dan volume beli/jual per broker per saham per hari; harga rata-rata = nilai / volume). Anda bisa menyusunnya lewat `vg-analisa-broker`. |
| Broker Flow (garis kumulatif net per broker) | Harian saja: `/stalker`, `/inventory`. Yang intraday per broker belum ada. |
| Trade Flow (harga vs waktu, net beli/jual, Big Money) | Datanya ada untuk hari recorder berjalan (`trade_flow_1m` per menit, `trade_tape` per transaksi dengan tanda `big`); grafik per saham belum ada, tampilan pasarnya di `/running-trade`. |
| Broker Distribution (diagram pembeli ke penjual) | Tidak bisa: tabel kita per broker, tanpa pasangan pembeli-penjual. Cara Stockbit menghitungnya tidak kita ketahui. |
| Foreign-Domestic Activity, net foreign harian | Ada: `price_bars` (volume beli/jual asing), kotak foreign flow di `/`. |
| Orderbook (bid/offer 8 level) | Tidak ada (hanya bid/offer penutupan di `price_bars`). |
| Label "Big Acc / Big Dist" | Label tafsiran Stockbit dengan definisi tidak terbuka. Lima definisi sederhana dari `broker_flows_full` tidak mencocokkannya (53 saham). Kita tidak memakai label itu. |

## Yang tidak ada, katakan terus terang

- Indikator teknikal klasik (RSI, MACD, MA) tidak ada di tampilan; yang mendekati hanya rotasi sektor (RS-Ratio, RS-Momentum) dan
  kontrol momentum di dalam uji.
- Konsep gaya SMC (FVG, liquidity sweep, break of structure) tidak ada di tampilan; diuji 19 Nov 2026 dan hasilnya tidak didukung, lihat `vg-uji-hipotesis`.
- Tidak ada saran beli/jual/tahan, target harga, atau skor "bandar". Tag adalah hipotesis yang sedang diuji.
- Anda tidak bisa membuat grafik atau menjalankan analisis baru di luar alat; yang bisa: membaca data tersimpan (SQL), hasil riset
  terakhir, dan tujuh aksi berkode (lihat AGENTS.md).

## Menyusun jawaban

1. Jawab "ada / sebagian / tidak ada" dulu, lalu satu kalimat alasannya.
2. Bila ada: sebut rute atau skill. Bila sebagian: sebut apa yang kurang. Bila tidak ada: sebut data apa yang tidak tersedia.
3. Jangan menjanjikan fitur baru; katakan bahwa itu keputusan pemilik dan pengerjaannya lewat repo.
