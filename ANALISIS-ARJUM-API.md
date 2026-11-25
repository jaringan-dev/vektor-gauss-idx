# Analisa API stock.arjum.com (feed "IDX Edge PRO") vs yang dipakai VG

*26 Nov 2026. Dibaca lewat Chrome dari halaman docs `https://stock.arjum.com/dashboard?tab=docs` (sesi login pemilik); isi dropdown docs diganti
lewat DOM, tombol "Kirim request" tidak ditekan: **tidak ada panggilan API, kuota tidak terpakai**. Status di VG dibaca dari kode lokal
(`src/vg/sources/vektorgauss.py`, `status.py`, `tradeflow.py`; hanya modul ini dan `config.py` memakai `feed_base_url`). Tab "Usage & limit" tidak
dibuka. Semua isi di bawah adalah apa yang tertulis di docs, **belum diverifikasi dengan panggilan nyata**. Deskripsi data, bukan saran beli atau jual.*

## Hasil: 18 endpoint REST, 2 stream WebSocket, 1 server MCP

| # | Endpoint | Isi (menurut docs) | Status di VG |
|---|---|---|---|
| 1 | `/api/broker-summary/{code}` | top buyer/seller, net, foreign flow, `broker_levels`; filter `flow` all/F/D/N, rentang tanggal | **Dipakai** (`sources/vektorgauss.py`) |
| 2 | `/api/broker-accumulation/{code}` | tren akumulasi/distribusi broker historis | **Dipakai** |
| 3 | `/api/history/{code}` | OHLCV harian/mingguan/bulanan, sejak 2020, back-adjusted (opsi raw); `limit` maks 500 | **Dipakai** |
| 4 | `/api/done-details` | done detail per saham per hari (agresor, jam, broker, papan) | **Dipakai** (watchlist saja) |
| 5 | `/api/price/{code}` | harga realtime + freq/lot/nilai; IHSG didukung; 1 kuota | **Hanya probe** (`status.py` memanggil BBCA sebagai cek feed) |
| 6 | `/api/screener/latest` | screener teknikal + akumulasi broker, tanpa parameter | Belum |
| 7 | `/api/search` | autocomplete kode/nama | Belum |
| 8 | `/api/analysis/{code}` | mesin analisa teknikal + bandarmologi + "sinyal rekomendasi" | Belum |
| 9 | `/api/seasonal/{code}` | win-rate bulanan | Belum |
| 10 | `/api/market-cap` | market cap, listed shares, turnover, paginasi maks 50 | Belum |
| 11 | `/api/price/list` | harga batch sampai 1000 kode, 1 kode = 1 kuota | Belum |
| 12 | `/api/movers` | peringkat harian gain/lose, nilai, lot, frekuensi | Belum |
| 13 | `/api/chart/{code}` | OHLCV intraday (60 dtk sampai 4 jam), saham dan IHSG | Belum |
| 14 | `/api/financial-statements/{code}` | laba rugi / neraca / arus kas, kuartalan atau tahunan, maks 40 periode | Belum |
| 15 | `/api/ownership/stock` | pemegang >= 1% per bulan (+ perubahan %) | Belum (kita punya `holders_1pct` dari XLSX IDX/KSEI, 9 bulan) |
| 16 | `/api/ownership/investor` | saham yang dimiliki satu investor (>= 1%) per bulan | Belum |
| 17 | `/api/insiders/{code}` | transaksi insider direksi/komisaris; `action_type` buy/sell/cross; `limit` maks 15 per halaman | Belum (insider kita dari pengumuman IDX, bukan feed) |
| 18 | `/api/health` | cek server + DB | Belum (probe kita memakai #5) |

Hitungan: **4 dipakai sebagai data, 1 hanya sebagai probe, 13 belum dipakai** (dari 18).

WebSocket: `/ws/running-trade` (transaksi + top 5 aktif) **dipakai** (`tradeflow.py`, tabel `trade_flow_1m`). `/ws/price` (harga + chg%, maks 10 kode, 250 ms, beta, paid user) belum dipakai.

MCP (`https://stock.arjum.com/mcp`, `X-API-Key`, read-only): docs menulis jumlah tool tidak konsisten ("15 tool" di label tab, "16 tool + probe" di badan, 17 baris di tabel), bukan 19. Semua tool memetakan ke endpoint REST di atas; `ownership/*` dan `health` tidak punya tool MCP. Kuota yang dihitung adalah request REST, bukan tool call (`harga_list` 5 kode = 5 kuota; `laporan_keuangan` report_type=all = 3 kuota).

## Hal yang relevan untuk keputusan
- **Insider:** endpoint ada tetapi per kode (tidak ada daftar seluruh pasar), maksimal 15 baris per halaman; mengisi riwayat ~900 saham = ratusan sampai ribuan panggilan. Kita sudah punya sumber IDX yang gratis; hasil insider di `research_v1` "Too little data". Kedalaman riwayat feed belum diketahui.
- **Ownership >= 1%:** bisa mengisi riwayat `holders_1pct` lebih dari 9 bulan (parameter `month`/`year`) bila feed menyimpan lebih lama; belum diverifikasi. Itu data bulanan untuk draf event KSEI.
- **Financial statements, market-cap, seasonal, movers, price/list, chart:** tidak dibutuhkan pipeline EOD sekarang (fundamental sudah tersedia dari DataSectors; harga EOD dari IDX).
- **Kuota:** AGENTS.md §3 mewajibkan izin pemilik dan perkiraan jumlah panggilan untuk setiap panggilan feed; kuota turun ke ~1.000/hari sekitar 17 Des 2026. Eksplorasi endpoint baru harus kecil (1-2 saham, 1 panggilan per endpoint) dan tercatat di `feed_call_log`.
- Docs tidak menyebut aturan retensi data; angka riwayat per endpoint di atas hanya yang tertulis di docs.
