# Pra-registrasi (DRAF): apakah harga di bawah biaya beli kelompok asing menandai area masuk yang lebih baik pada horizon 20 sesi? (uji ke depan)

Tanggal draf: 19 Nov 2026. Status: **draf; aturan menjadi beku oleh commit yang memuat berkas ini** (dengan izin pemilik). Ini **uji ke depan (prospektif)**: hanya hari sinyal sesudah tanggal pembekuan yang dihitung. Hasil retrospektif sebelumnya tidak dipakai untuk memutuskan apa pun. Indikator di grafik halaman saham hanya muncul bila syarat "layak ditampilkan" di bawah terpenuhi; selain itu catatan di bawah grafik tetap (sudah ada sejak `93fdb51`). Istilah di situs: "area harga acuan masuk (biaya beli asing)"; tidak memakai kata saran (`AGENTS.md` bagian 5).

## Mengapa uji ini ada, dan mengapa harus ke depan
- Uji kelompok broker (`ANALISIS-KELOMPOK-BROKER.md`, aturan beku `8139ff3`) menguji tiga hipotesis primer pada horizon 5 sesi; asing hanya "sebagian" (D +0,66% pada pengembangan, -0,36% di luar sampel). Di antara 15 uji **sekunder**, satu terlihat kuat: **asing, horizon 20 sesi**, D = +1,64% [+0,66%, +2,76%] pada jendela penuh 2023-2026, q BH 0,002. Uji sekunder tidak punya kriteria lulus; itu hanya hipotesis yang muncul dari data.
- Karena hasil itu ditemukan dari data yang sama, **tidak ada sampel retrospektif yang bersih**: seluruh 2023-2026 sudah dilihat (jendela penuh). Riwayat tangga broker sebelum 2023 tidak ada. Satu-satunya sampel tak terkontaminasi adalah hari-hari **setelah pembekuan**.
- Efek "pemenang" (winner's curse) pada uji sekunder yang dipilih karena paling menonjol biasanya menyusut pada data baru; uji ke depan adalah cara memeriksanya.

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Dari uji kelompok broker: hasil primer lengkap (tabel di catatan itu) dan hasil sekunder **hanya pada jendela penuh** (D dan q). Pemecahan pengembangan / di luar sampel hasil sekunder S1 (asing, 20 sesi) dan rata-rata tiap lengannya **ada di snapshot `group_edge_research_v1` tetapi tidak dibaca** sebelum pembekuan; aturan di bawah tidak disetel terhadapnya.
- Hasil terkait: uji zona (`ANALISIS-ZONA-EDGE.md`), BPI, SMC x aliran asing, retail flow (semuanya negatif); lihat `PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md`.

## Definisi (beku; tidak ada parameter baru)
Sama persis dengan uji kelompok broker (`group_research.py`, kode `fbd3e8e`) untuk kelompok **F** (kode di `FOREIGN_BROKERS`), **tanpa mengubah satu angka pun**: jendela 10 sesi dari tangga pembeli top 25 (`broker_levels`, sisi B), `cost_F` = harga rata-rata beli tertimbang nilai disesuaikan split, `share_F` = nilai beli kotor tangga / nilai transaksi 10 sesi, "pembeli utama" = tersil teratas harian di antara populasi likuid, minimal 5 sesi bertangga; tag `F-AT` (close <= `cost_F`) dan `F-ABOVE` (close > `cost_F`).
- **Horizon**: 20 sesi (`research.HORIZONS[20]`, blok bootstrap dan embargo = `research.block_for(20)` / `embargo_for(20)` = 20). Return, pembanding, kontrol sektor + momentum, biaya, winsorisasi: konvensi `research.py` (entri VWAP sesi t+1, total return).
- **Hari sinyal yang dihitung**: sesi t dengan `t >= 2026-11-20` (sesi bursa pertama sesudah tanggal pembekuan; commit pembeku dicatat di hasil). Return harus lengkap sampai sesi t+21; hari yang belum lengkap tidak ikut.
- Pengelompokan dan kode dibaca ulang dari tabel yang sama; tidak ada panggilan feed. Data masa depan tidak ada saat pembekuan, sehingga aturan tidak bisa disesuaikan dengannya.

## Hipotesis primer (satu)
**H-F20**: **D = (selisih return bersih rata-rata `F-AT`) - (selisih return bersih rata-rata `F-ABOVE`) > 0**, horizon 20 sesi, sesudah kontrol dan biaya.
- Interval 95% D: bootstrap blok berpasangan per hari dengan blok 20 sesi (`smc_research.paired_diff`), galat terklaster saham x waktu per lengan (`research.two_way`) dilaporkan.
- **Keputusan akhir** hanya diambil saat jumlah blok efektif (hari bersinyal / 20) tiap lengan >= `research.MIN_EFF_BLOCKS` (30), yaitu sekitar **600 sesi bursa** sesudah pembekuan (kira-kira awal 2029 dengan sekitar 240 sesi per tahun, ditambah 21 sesi untuk return terakhir). Ambang 30 **tidak dilonggarkan** untuk uji ini.
  - **Area masuk asing 20 hari didukung** bila batas bawah interval D > 0 **dan** p satu sisi < 0,05.
  - **Tidak didukung** bila interval memuat 0 atau di bawah 0.
  - **Layak ditampilkan di grafik** bila didukung **dan** batas bawah interval selisih bersih lengan `F-AT` terhadap pembanding > `HURDLE_NET` (0,5%).
- **Sebelum jumlah blok itu tercapai tidak ada keputusan lulus/gagal**, dan halaman tidak menggambar area.

## Laporan antara (deskriptif saja; tanpa aturan berhenti)
Pada akhir Feb, Mei, Agu dan Nov 2027, `vg research-foreign20` mencetak D, intervalnya, n, dan blok efektif, ditandai "antara: bukan keputusan". **Tidak ada penghentian lebih awal** karena hasil bagus atau jelek (supaya intip berulang tidak menambah peluang temuan palsu). Hasil antara dicatat di `ANALISIS-ASING-20HARI.md` apa adanya.

## Keterbatasan (dinyatakan sebelum hasil)
Dari uji kelompok broker: tangga top 25 (biaya dan ukuran kelompok = batas bawah), kelompok menurut rumah broker bukan nasabah, bias penyintas, rights dikeluarkan, satu rezim pasar ke depan yang belum diketahui. Tambahan: sampel tumbuh perlahan (30 blok efektif pada horizon 20 butuh sekitar 2,4 tahun), jadi hasil mungkin baru muncul lama; kedua lengan retrospektif net negatif setelah biaya pada horizon 5, sehingga syarat "layak ditampilkan" (lengan `F-AT` > +0,5% bersih) bisa tidak terpenuhi walaupun D positif; hanya area masuk yang diuji, **target dan stop tidak** (pra-registrasi terpisah bila area masuk didukung); hasil bukan saran.

## Proses
1. Commit berkas ini (dengan izin pemilik) = pembekuan; catat hash dan tanggal. 2. Kode `foreign20_research.py` + `vg research-foreign20 [--since DATE] [--reps N]` + test (data sintetis, tanpa look-ahead; filter `t >= 2026-11-20`; blok efektif), memakai `group_research.source_sql(horizon=20)` dan `smc_research.diff_report`; tanpa mengubah definisi di atas. 3. Laporan antara pada tanggal di atas (jalan manual atau terjadwal), disimpan di snapshot `foreign20_forward_v1`. 4. Keputusan akhir saat blok efektif >= 30; tulis hasil apa adanya di `ANALISIS-ASING-20HARI.md`. 5. Halaman membaca snapshot hanya untuk catatan di bawah grafik ("sedang diuji ke depan sejak 2026-11-20, belum ada keputusan") sampai keputusan akhir.
