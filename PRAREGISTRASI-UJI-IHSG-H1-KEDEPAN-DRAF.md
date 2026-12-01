# Pra-registrasi (DRAF): apakah arus asing agregat yang kuat mendahului return IHSG yang lebih tinggi pada horizon 5 sesi? (uji ke depan H1)

Tanggal draf: 1 Des 2026. Status: **draf; aturan menjadi beku oleh commit yang memuat berkas ini** (dengan izin pemilik). Ini **uji ke depan (prospektif)**: hanya hari sinyal pada atau sesudah **2026-12-01** (sesi bursa pertama sesudah data terakhir yang dipakai uji sebelumnya, 2026-11-30) yang dihitung. Tidak ada angka dari 2020-2026 yang dipakai untuk memutuskan apa pun. Situs tidak berubah; tidak ada garis, label, atau sinyal baru. Istilah: deskripsi data, bukan saran (`AGENTS.md` bagian 5).

## Mengapa uji ini ada, dan mengapa harus ke depan
- Uji level indeks (`ANALISIS-IHSG-FLOW.md`, aturan beku `3614d1b`, kode `343fe92`) menguji lima hipotesis. Hanya **H1** (asing masuk) selamat di pengembangan 2020-2025: D = +0,48% per 5 sesi [+0,11%, +0,84%], 252 hari sinyal (50 blok efektif), p Holm 0,0225, plasebo p 0,013.
- Di holdout 2026 tanda D sama dan lebih besar (+0,77%) tetapi hanya 31 hari sinyal (6 blok efektif), interval [-1,12%, +2,59%], p 0,21. Menurut aturan beku (p < 0,10 di holdout) H1 **tidak didukung**; hasilnya tidak konklusif, bukan bantahan.
- Seluruh 2020-2026 sudah dilihat untuk H1 (pengembangan dan holdout), jadi **tidak ada sampel retrospektif yang bersih**. Satu-satunya sampel tak terkontaminasi adalah hari sesudah pembekuan. Efek "pemenang" (winner's curse): H1 dipilih karena satu-satunya yang selamat dari lima uji, jadi taksiran +0,48% kemungkinan melebih-lebihkan; uji ke depan adalah cara memeriksanya.

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Semua hasil H1 di atas, dan hasil H2-H6, hasil sekunder h = 1 dan 20 (`research/ihsg_flow/REPORT_IHSG_FLOW.txt`). Kolom `ihsg`, `f_net`, `v_flow` untuk 2020-01-02 sampai 2026-11-30 sudah dibaca. Tidak ada data sesudah 2026-11-30 yang dilihat.
- Hasil level saham: arus asing memberi edge kecil dan stabil sebelum biaya jauh di bawah biaya (`RINGKASAN-PENGUJIAN.md`).
- **Tidak diperiksa dan tidak akan dipakai**: H1 per tahun, per rezim, atau dengan ambang lain. Tidak ada perubahan definisi sama sekali.

## Definisi (beku; tidak ada parameter baru)
Sama persis dengan H1 di `PRAREGISTRASI-UJI-IHSG-DRAF.md` dan `research/ihsg_flow/lib.py` (kode `343fe92`), **tanpa mengubah satu angka pun**:
- `F_t` = jumlah `signal_components.nff_d0` seluruh saham pada hari t; `V_t` = jumlah `price_bars.value` saham yang sama; `f_t = F_t / V_t`; `f5_t` = jumlah `f` lima sesi (t-4..t); `z(f5)_t` = z-score terhadap 120 sesi sebelum t (t tidak ikut jendela).
- **Sinyal**: `z(f5)_t >= +1`. Pembanding: semua hari lain dengan fitur terdefinisi ("bukan sinyal").
- **Return**: `R_5(t) = IHSG[t+6] / IHSG[t+1] - 1` (entri penutupan t+1, keluar penutupan t+6). Horizon **5 sesi** (satu-satunya).
- **Hari yang dihitung**: sesi t dengan `t >= 2026-12-01` dan return lengkap sampai t+6. Jendela z memakai data sebelum 2026-12-01 hanya sebagai riwayat fitur (bukan sebagai hasil).
- Data dibaca dari tabel yang sama dengan ekspor `research/ihsg_flow/export_daily.sql` (baca-saja, tanpa panggilan feed). Baris dengan satuan salah yang diketahui (FORU 14-15 Sep 2026) tetap dikeluarkan; baris baru yang gagal audit `scripts/data_audit.py` dikeluarkan dengan alasan tertulis di laporan.

## Hipotesis primer (satu)
**H1-ke-depan**: `D = rata-rata R_5(sinyal) - rata-rata R_5(bukan sinyal) > 0`.
- Statistik dan interval: bootstrap blok melingkar atas deret harian (`lib.d_test`), `BLOCK` = 5, `REPS` = 2000, `SEED` = 20261103; interval 95% dua sisi; p satu sisi pada arah positif.
- Kontrol plasebo: tanggal sinyal diacak per blok (1.000 permutasi, `lib.placebo_p`).
- **Keputusan akhir** hanya diambil saat blok efektif (hari sinyal / 5) >= `research.MIN_EFF_BLOCKS` (30), yaitu **150 hari sinyal**. Dengan laju sinyal 2020-2025 (sekitar 47 hari per tahun; holdout 2026: sekitar 35 per tahun) itu **kira-kira 3 sampai 4 tahun** (sekitar akhir 2029 sampai 2030). Ambang 30 **tidak dilonggarkan**.
  - **Didukung** bila batas bawah interval D > 0, p satu sisi < 0,05, dan p plasebo < 0,05.
  - **Tidak didukung** bila interval memuat 0 atau di bawah 0 saat ambang blok tercapai.
- **Layak dinyatakan berguna secara ekonomi** (dilaporkan terpisah dan hanya bila didukung): pada proksi yang dapat dibeli (LQ45/IDX30 atau ETF setara), biaya bolak-balik **0,30%** (sensitivitas 0,15% dan 0,60%), rata-rata trade bersih pada episode tak tumpang tindih (`lib.econ`) >= `research.HURDLE_NET` (0,5%) **dan** batas bawah interval bersih > 0. Taksiran pengembangan +0,48% per 5 sesi sebelum biaya berarti syarat ini kemungkinan besar **tidak** terpenuhi bahkan bila H1 didukung; itu dicatat di muka dan tidak mengubah definisi.
- **Sebelum ambang blok tercapai tidak ada keputusan lulus atau gagal.**

## Daya uji (dinyatakan sebelum hasil)
Pada pengembangan, galat baku D sekitar 0,19% dengan 50 blok. Dengan 30 blok sekitar 0,25%. Bila efek sebenarnya +0,48%, peluang menolak H0 pada alpha 0,05 satu sisi kira-kira 60%; bila efek menyusut ke separuh (+0,24%, wajar karena winner's curse), kira-kira 20%. Hasil "tidak didukung" pada ambang 30 blok karenanya **tidak membuktikan** tidak ada efek; hanya bahwa efeknya tidak terdeteksi pada ukuran sampel itu. Perkiraan ini kasar (galat baku diambil dari satu hasil).

## Laporan antara (deskriptif; tanpa aturan berhenti)
Pada akhir Feb, Mei, Agu, dan Nov 2027 (dan seterusnya tiap kuartal) dicetak D, intervalnya, jumlah hari sinyal, dan blok efektif, ditandai "antara: bukan keputusan". **Tidak ada penghentian lebih awal** karena hasil bagus atau jelek, dan tidak ada tambahan hipotesis atau perubahan ambang dari laporan antara. Hasil antara dicatat di `ANALISIS-IHSG-H1-KEDEPAN.md` apa adanya.

## Keterbatasan (dinyatakan sebelum hasil)
- Sampel tumbuh lambat (150 hari sinyal butuh 3-4 tahun); rezim pasar ke depan tidak diketahui; satu hipotesis diuji pada satu horizon.
- Hubungan bisa mekanis: arus asing hari t ikut menggerakkan harga hari t; entri t+1 hanya menahan sebagian.
- Bias penyintas dan universe yang berubah ukuran; normalisasi `V_t` mengurangi, tidak menghilangkan.
- Pembelian IHSG tidak mungkin langsung; proksi memiliki tracking error.
- Hasil bukan saran beli atau jual.

## Proses
1. Commit berkas ini (dengan izin pemilik) = pembekuan; catat hash dan tanggal di `FORWARD-REGISTER.md` sebagai tag uji level indeks, berlaku sejak 2026-12-01. 2. Kode: tambahkan `--since 2026-12-01 --stage forward` ke `research/ihsg_flow/run.py` (atau modul `src/vg/` setara) yang memanggil `lib.sample`/`lib.d_test`/`lib.placebo_p`/`lib.econ` tanpa mengubah definisi, plus tes (data sintetis, filter tanggal, tanpa look-ahead, blok efektif). 3. Ekspor ulang baca-saja dengan `export_daily.sql` pada tiap laporan antara; jangan menjalankan ekspor ini di jendela EOD. 4. Laporan antara pada tanggal di atas; keputusan akhir saat 150 hari sinyal; tulis hasil apa adanya di `ANALISIS-IHSG-H1-KEDEPAN.md` dan baris di `RINGKASAN-PENGUJIAN.md`. 5. Situs tidak membaca hasil ini sampai ada keputusan akhir.
