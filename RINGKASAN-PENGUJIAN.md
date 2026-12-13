# Ringkasan pengujian (rujukan tunggal), per 20 Nov 2026

Berkas ini hanya **merangkum dan menunjuk**. Rujukan lengkap, angka asli, dan keterbatasan ada di berkas ANALISIS dan PRAREGISTRASI yang disebut di tiap baris.
Angka bagian A dibaca ulang dari berkas ANALISIS asalnya; bagian B dikutip dari catatan dan commit lama dan **tidak dihitung ulang** di sini.
Semua uji retrospektif (satu rezim pasar 2023-2026, bias penyintas, tangga broker top 25 sehingga ukuran kelompok adalah batas bawah) kecuali uji ke depan di A4.
Satu hasil negatif hanya berarti **formula yang dibekukan itu** tidak lolos, bukan bahwa tidak ada formula lain. Label **Not tested** di situs berlaku sampai ada uji yang lolos.

## A. Pengujian area masuk, target, dan stop (19 Nov 2026)

| # | Pengujian | Hasil | Berkas |
|---|---|---|---|
| A1 | **Kalibrasi zona harga** (walk-forward: apakah level "tersentuh di q% jendela" tersentuh sebesar itu pada jendela berikutnya) | Level tersentuh 1-2 poin persen lebih sering dari yang tertulis (mis. "low 10%" ternyata 11,8% pada 5 hari, 12,3% pada 10 hari, semua saham). 5 dari 16 sel masuk interval, semuanya horizon 10 hari. **Tidak berarti zona itu menguntungkan.** | `src/vg/zones_check.py`, `tests/test_zones_check.py`, `ANALISIS-KALIBRASI-ZONA-HARGA.md` (kode `1a120af`) |
| A2 | **Uji zona harga** (masuk di bawah/dalam pita: harga rata-rata 5 pembeli terbesar dan VWAP reguler; stop = level "low 20%", target = "high 25%", 10 sesi, biaya 1,7%) | **Tidak didukung.** D = -0,46% [-0,76%, -0,18%] pada pengembangan (di bawah pita lebih buruk daripada di atasnya). Kedua lengan net negatif (sekitar -2% pengembangan, -4% pada 2026). Stop/target tidak menambah dibanding hold (S1 -0,12%). Semua sekunder dan sensitivitas non-positif. | aturan beku `PRAREGISTRASI-UJI-ZONA-DRAF.md` (`f029b5a`), `src/vg/zones_research.py`, `ANALISIS-ZONA-EDGE.md`, snapshot `zones_edge_research_v1` (kode `3c8cd84`) |
| A3 | **Uji kelompok broker** (harga di bawah/dalam biaya beli kelompok pembeli utama: asing, retail, lokal dan lainnya; 5 sesi; tiga hipotesis, koreksi Holm) | **Tidak ada yang lolos.** Asing: sebagian (D +0,66% [+0,37%, +0,95%] pengembangan, -0,36% di luar sampel). Retail: -1,36% dan -2,15%. Lokal: -0,83% dan -1,66%. Semua lengan net negatif. Hasil sekunder asing horizon 20 sesi: +1,64% [+0,66%, +2,76%] (q 0,002), tidak punya kriteria lulus. | `PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md` (`8139ff3`), `src/vg/group_research.py`, `ANALISIS-KELOMPOK-BROKER.md`, snapshot `group_edge_research_v1` (kode `fbd3e8e`) |
| A4 | **Uji ke depan: area masuk asing, 20 sesi** (muncul dari hasil sekunder A3) | **Sedang berjalan.** Belum ada hasil dan belum ada snapshot (`foreign20_forward_v1`). Hanya hari sinyal sejak 2026-11-20; keputusan hanya saat 30 blok efektif (sekitar 600 sesi, kira-kira 2,4 tahun); laporan antara bukan keputusan. | `PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md` (`b3be7c0`), `src/vg/foreign20_research.py`, `scripts/foreign20_report.sh`, `tests/test_foreign20_research.py`, `tests/test_foreign20_report_script.py` (kode `3bcbf96`, jadwal `4fe0b9f`) |
| A5 | **Uji level indeks: agregat transaksi pasar vs return IHSG** (5 hipotesis: asing masuk, divergensi, breadth sempit, kapitulasi, persistensi; holdout 2026 beku) | **Tidak ada yang didukung.** H1 asing masuk: pengembangan D +0,48% per 5 hari [+0,11%, +0,84%], p Holm 0,0225, plasebo 0,013; holdout D +0,77% tetapi hanya 31 hari sinyal, p 0,21 (tipis), jadi tidak didukung menurut aturan beku. H2-H5: data tipis (kurang dari 30 blok efektif). Uji ekonomi tidak dinilai. | `PRAREGISTRASI-UJI-IHSG-DRAF.md` (`3614d1b`), `research/ihsg_flow/`, `ANALISIS-IHSG-FLOW.md`, `tests/test_ihsg_flow.py` |

**Akibat untuk halaman `/stock/{ticker}`:** tidak ada garis area masuk, target, atau stop. Di bawah grafik ada catatan yang menyebut hasil A2, A3, dan bahwa A4 berjalan. Tabel "Price zones" tetap sebagai deskripsi masa lalu, bertanda Not tested. Garis hanya boleh muncul bila snapshot uji menyatakan lolos (`zones_research.evidence`, `group_research.evidence`, `foreign20_research.evidence`).

## B. Pengujian lain yang sudah ada (rujukan; tidak dihitung ulang di sini)

| Pengujian | Hasil menurut catatan | Berkas |
|---|---|---|
| Aturan stop 2 x ATR dan target 1R-3R (`risk_eval`) | Net negatif setelah biaya 1,7%; aturan 2R rata-rata -1,28%, hold 10 hari -0,86% | `src/vg/risk_eval.py`, snapshot `risk_eval_v1` (15 Nov), halaman `/risk-test` |
| BPI (Bandar Power Index) 5 sesi | Kuintil atas tidak lebih baik dari kuintil bawah (tidak ada bukti keunggulan) | `CHECKPOINT.md`, `src/vg/broker_research.py` |
| SMC (FVG, sweep, BOS) x aliran asing | Tidak didukung; tidak ada kelompok yang menutup biaya | `PRAREGISTRASI-UJI-SMC-DRAF.md` (`4ee08ba`), `ANALISIS-SMC-FLOW.md`, `src/vg/smc_research.py` |
| RSI 14 ≤ 30 x konsentrasi pembeli BPI (13 Des 2026) | Tidak didukung: D +0,15% [-0,54%, +0,85%] pengembangan, -1,23% di luar sampel; tidak ada kelompok yang menutup biaya; lima sekunder tidak lolos | `PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md` (`9b3a9d4`), `ANALISIS-TEKNIKAL-FLOW.md`, `src/vg/ta_flow_research.py`, snapshot `ta_flow_research_v1` (kode `8870c50`) |
| Breakout bervolume pertama x konsentrasi pembeli BPI (13 Des 2026) | Tidak didukung: D -0,37% [-1,27%, +0,50%] pengembangan, -0,80% di luar sampel (20,8 blok efektif per lengan, < 30); semua varian sensitivitas bertanda negatif; breakout sendiri -1,25% setelah biaya; lima sekunder tidak lolos (S2 berlawanan arah) | `PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md` (`4291406`), `ANALISIS-BREAKOUT-FLOW.md`, `src/vg/breakout_flow_research.py`, snapshot `breakout_flow_research_v1` (kode `407e609`) |
| Aliran retail (klaim kontrarian) | Tidak didukung | `src/vg/retail_research.py`, snapshot `retail_flow_research_v1` (17 Nov) |
| Klaim artikel bandarmologi UBS | Sebagian angkanya tidak bisa direproduksi | `PRAREGISTRASI-UJI-ARTIKEL-UBS-DRAF.md` (`8c06eb5`), `ANALISIS-ARTIKEL-BANDARMOLOGY-UBS.md` |
| Analisis pihak ketiga (Stockbit, Namora Quant, skripsi UGM, validasi) | Catatan deskriptif | `ANALISIS-STOCKBIT.md`, `ANALISIS-NAMORA-QUANT.md`, `ANALISIS-SKRIPSI-UGM-SENTIMEN.md`, `ANALISIS-VALIDASI.md` |
| Inferensi edge dan riset harian | Dasar label pola di situs | `src/vg/edge_inference.py`, `src/vg/research.py`, snapshot `edge_inference_v1`, `research_v1` |
| Jumlah pemegang saham (uji) | **Beku 20 Nov 2026** (aturan di `CHECKPOINT.md`, bagian 2026-11-20; draf `ee4be3a`). Belum dijalankan: menunggu backfill LBRE selesai (16 dari 41 bulan per 20 Nov) dan laporan coverage | `PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md`, `src/vg/holders_research.py` |
| Tanda akumulasi di saham uptrend (>= 2 tanda vs 0 tanda; 5 dan 20 sesi, Holm) — dihitung 20 Nov 2026, berbeda dari baris lain di bagian ini | **Tidak didukung.** 5 sesi: D -0,24% [-0,77%, +0,30%] pengembangan, -0,46% di luar sampel. 20 sesi: D -1,05% [-2,93%, +0,75%] dan -0,83%. Kedua lengan net negatif; semua sekunder dan sensitivitas tidak lolos | `PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md` (`1a5d8a8`), `src/vg/uptrend_research.py`, `ANALISIS-AKUMULASI-UPTREND.md`, snapshot `uptrend_edge_research_v1` (kode `26b457a`) |

## C. Sedang berjalan atau terjadwal

- **Uji ke depan asing 20 sesi (A4)**: laporan antara pukul 22:00 pada 28 Feb, 31 Mei, 31 Agu, dan 30 Nov 2027 lewat cron VPS (`deploy/vps/crontab`, `scripts/foreign20_report.sh`; skrip hanya bekerja di tahun 2027). Hasil dikirim ke Telegram dan disimpan di snapshot.
- **Uji jumlah pemegang saham**: beku 20 Nov 2026; pengukuran hanya setelah backfill selesai dan coverage dilaporkan (`vg research-holders --backfill-complete`).
- **Backfill jumlah pemegang saham (LBRE)**: `lbre-daily.sh` di VPS (loop harian 00:05, maksimal 10 kali jalan); 16 dari 41 bulan selesai pada 19 Nov; berhenti sendiri pada batas harian atau HTTP 429 dari IDX.
- **EOD 18:45**: jadwal baru (commit `294b1bb`); EOD Jumat 20 Nov adalah uji pertamanya. Task Windows relay perlu mulai 18:30 (diubah pemilik).
- **Pekerjaan sesi Claude Code (hanya jalan selama sesi terbuka), Jumat 20 Nov 2026**: 08:17 pasang crontab EOD 18:45; 08:41 hapus tiga file crontab sisa; 18:36 cek relay; 19:57 cek hasil EOD.
- **Belum dikerjakan**: target dan stop dari data kelompok, hanya bila area masuk asing 20 sesi akhirnya didukung (pra-registrasi terpisah).

## D. Cara membaca
Hasil dan nama berkas di atas adalah deskripsi data, bukan saran beli atau jual. Sebuah uji dikatakan lolos hanya bila aturan beku sebelum hasil dilihat, melewati interval pada pengembangan, tanda yang sama di luar sampel, koreksi uji ganda, dan rata-rata trade yang menutup biaya (`research.HURDLE_NET`). Sampai saat ini tidak ada formula area masuk, target, atau stop yang memenuhi itu.
