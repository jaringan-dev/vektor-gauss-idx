# Pra-registrasi (DRAF): apakah agregat transaksi pasar memprediksi return IHSG? (uji level indeks)

Tanggal draf: 1 Des 2026. Status: **draf; aturan menjadi beku oleh commit yang memuat berkas ini** (dengan izin pemilik). Uji ini **retrospektif dengan holdout beku**, bukan uji ke depan: 2020-2025 untuk pengembangan, 2026-01-02 s/d 2026-11-30 sebagai holdout yang tidak dibuka sebelum pembekuan. Hari sesudah 2026-11-30 menjadi sampel ke depan yang dilaporkan terpisah. Istilah di situs: deskripsi data, bukan saran (`AGENTS.md` bagian 5).

## Mengapa uji ini ada
Semua uji yang ada (`RINGKASAN-PENGUJIAN.md`) bekerja di level saham. Belum ada uji level indeks: apakah arus asing agregat, breadth, atau lonjakan nilai transaksi seluruh pasar punya hubungan dengan return IHSG ke depan. Pembanding bukan nol, melainkan drift IHSG tanpa syarat.

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Hasil level saham: arus asing memberi edge kecil dan stabil sebelum biaya (+0,15% 1 hari, +0,3-0,4% 5 hari) jauh di bawah biaya; sebagian besar pola memudar setelah kontrol sektor dan momentum (`RINGKASAN-PENGUJIAN.md`, `research/next_day_prob`, `research/flow_impact`).
- Level indeks: **tidak ada hasil yang dilihat**. Yang dilihat hanya ketersediaan data (Tahap 0, 1 Des 2026: rentang, cakupan, audit baca-saja) dan enam nilai harian total net asing 23-30 Nov 2026 untuk memeriksa kewajaran satuan. Return IHSG ke depan tidak dihitung dan tidak dibaca.

## Data dan cakupan (dari Tahap 0)
- IHSG = `index_bars` `COMPOSITE`, 1.666 hari 2020-01-02 s/d 2026-11-30, tanpa hari hilang.
- Net asing, nilai, frekuensi, nonreg: `signal_components` / `price_bars`, 2020-2026 penuh. Net broker kelompok (ritel, institusi asing) hanya 2023-2026.
- Breadth tidak dibaca dari `market_breadth` (tertinggal sampai 16 Nov); dihitung ulang dari `price_bars`.
- HAKA/HAKI dan KSEI tidak dipakai (terlalu tipis atau terlalu jarang untuk level indeks).
- Universe harian: saham dengan volume > 0 pada hari itu, apa adanya (saham delisting tidak ada; bias penyintas dinyatakan di Keterbatasan). Dua baris FORU 14-15 Sep 2026 dengan nilai tidak cocok dikeluarkan.

## Definisi (beku)
**Waktu.** Fitur hari t hanya memakai data sampai penutupan sesi t. Return: entri pada penutupan t+1, keluar pada penutupan t+1+h, `R_h(t) = IHSG[t+1+h] / IHSG[t+1] - 1`. Entri hari berikutnya dipakai karena sinyal baru diketahui setelah penutupan.

**Fitur dasar.**
- `F_t` = jumlah `nff_d0` (net asing IDR) seluruh saham pada hari t. `V_t` = jumlah nilai transaksi (`price_bars.value`) saham yang sama. `f_t = F_t / V_t`.
- `f5_t` = jumlah `f` lima sesi terakhir (t-4..t). `z(x)_t` = (x_t - rata-rata 120 sesi sebelumnya) / simpangan baku 120 sesi sebelumnya, **tanpa memasukkan hari t** ke jendela.
- `ret5_t` = IHSG[t] / IHSG[t-5] - 1. `nv_t` = V_t / rata-rata V 20 sesi sebelumnya (tanpa hari t). `br_t` = porsi saham likuid (nilai harian >= Rp 5 miliar) yang naik, rata-rata 5 sesi. `near_high_t` = IHSG[t] >= 0,98 x maksimum IHSG 60 sesi terakhir.

**Hipotesis konfirmatori (5; horizon utama h = 5).** Tiap hipotesis: hari sinyal vs semua hari lain (bukan sinyal) pada kumpulan yang sama; statistik `D = rata-rata R_5(sinyal) - rata-rata R_5(bukan sinyal)`; arah ditetapkan di muka.
- **H1 asing masuk**: `z(f5)_t >= +1`. Arah: `D > 0`.
- **H2 divergensi**: `ret5_t >= +1%` **dan** `z(f5)_t <= -1`. Arah: `D < 0`.
- **H3 breadth sempit**: `near_high_t` **dan** `br_t <= 0,40`. Arah: `D < 0`.
- **H4 kapitulasi**: `nv_t >= 1,5` **dan** return IHSG hari t `<= -1%`. Arah: `D > 0`.
- **H5 persistensi**: `f_t > 0` pada >= 8 dari 10 sesi terakhir. Arah: `D > 0`, **horizon utama h = 20** (pengecualian tunggal; blok 20).

**Horizon sekunder** (h = 1 dan 20 untuk H1-H4, h = 5 untuk H5) dilaporkan **tanpa kriteria lulus** dan tidak masuk keluarga koreksi.

**Eksploratif (tanpa kriteria lulus, 2023-2026 saja).** H6: `z(bkr_dom_retail_net)` agregat `>= +1`, arah `D < 0` pada h = 5. Dilaporkan sebagai deskripsi karena hanya sekitar 700 hari pengembangan.

## Pembagian dan statistik
- **Pengembangan**: 2020-01-02 s/d 2025-12-31 (jendela z butuh 120 sesi, sehingga sinyal pertama sekitar Juli 2020). **Holdout**: 2026-01-02 s/d 2026-11-30 (return lengkap sampai t+1+h).
- Interval 95% D dan p: bootstrap blok melingkar pada deret harian, `research.interval` / `research.block_bootstrap` dengan `BLOCK` = h (5 atau 20), `REPS` = 2000, `SEED` = 20261103. Koreksi uji ganda **Holm** atas 5 uji primer (h utama) pada pengembangan, alpha 0,05 (`research.ALPHA`).
- **Blok efektif** = hari sinyal / blok. Dengan kurang dari `research.MIN_EFF_BLOCKS` (30) blok efektif hipotesis dilabeli **"data tipis"** dan tidak dinilai.
- **Kontrol plasebo**: tanggal sinyal diacak per blok (1.000 permutasi); hasil yang tidak berbeda dari distribusi plasebo tidak dihitung walaupun interval lolos. **Kontrol look-ahead**: menggeser fitur satu hari ke depan harus mengubah hasil; uji unit memeriksanya.

## Kriteria (beku)
Sebuah hipotesis **didukung statistik** bila: (1) pada pengembangan, interval 95% D tidak memuat 0 dan berada di arah yang ditetapkan, p Holm < 0,05, blok efektif >= 30; (2) tanda D sama di holdout dan p satu sisi di holdout < 0,10; (3) lolos kontrol plasebo (p plasebo < 0,05).

**Lolos ekonomi** (dilaporkan terpisah, hanya untuk yang didukung statistik): pada proksi yang dapat dibeli (LQ45/IDX30 atau ETF setara; entri dan keluar seperti di atas), biaya bolak-balik **0,30%** per trade (komisi, pajak, spread; sensitivitas 0,15% dan 0,60%), rata-rata trade bersih **>=** `research.HURDLE_NET` (0,5%) dan batas bawah interval bersih > 0. Hipotesis arah negatif (H2, H3) dinilai sebagai penghindar posisi: return IHSG yang dihindari, bukan posisi jual (IHSG tidak dapat dijual pendek di sini).

Metrik yang selalu dilaporkan: rata-rata dan median R, win rate, profit factor, drawdown dan exposure strategi "ikut sinyal", volatilitas, jumlah hari dan blok efektif.

## Keterbatasan (dinyatakan sebelum hasil)
- 1.666 hari dan horizon 5-20 hari berarti sekitar 330 blok 5 hari dan 80 blok 20 hari; kekuatan uji rendah, efek kecil tidak akan terdeteksi.
- Bias penyintas (saham delisting tidak ada); universe tumbuh dari 571 ke 845 saham per hari sehingga komposisi `F_t` berubah; normalisasi `V_t` mengurangi, tidak menghilangkan.
- IHSG berbobot kapitalisasi besar; arus asing terkonsentrasi di saham besar sehingga hubungan bisa mekanis (arus asing memengaruhi harga hari itu), bukan prediksi; entri t+1 menahan sebagian.
- Satu rezim pasar 2020-2026 (pandemi, kenaikan suku bunga 2022, pemilu 2024); ambang tidak disetel per rezim.
- Pembelian IHSG tidak mungkin langsung; proksi LQ45/IDX30 berbeda dari IHSG dan memiliki tracking error.
- Rights issue tidak disesuaikan; tidak relevan untuk indeks, relevan untuk `nff` saham.
- Lima hipotesis dipilih dari literatur umum dan hasil level saham, bukan dari data indeks, tetapi pemilihan tetap subjektif.
- Hasil bukan saran beli atau jual.

## Proses
1. Commit berkas ini (dengan izin pemilik) = pembekuan; catat hash dan tanggal. 2. `research/ihsg_flow/`: ekspor SQL baca-saja, fitur agregat murni, uji (data sintetis, tanpa look-ahead, geser fitur, plasebo), tanpa mengubah definisi di atas. 3. Jalankan pengembangan lalu holdout satu kali; hasil apa adanya di `ANALISIS-IHSG-FLOW.md` dan satu baris di `RINGKASAN-PENGUJIAN.md`. 4. Hipotesis yang didukung statistik dan ekonomi dicatat di `FORWARD-REGISTER.md` sebagai tag baru untuk uji ke depan dari 2026-12-01; selain itu dilaporkan sebagai tidak didukung.
