# Pra-registrasi (DRAF): uji klaim artikel UBS "bandarmology -> volatilitas" pada data Vektor Gauss

Tanggal draf: 19 Nov 2026. Status: **draf; aturan menjadi beku oleh commit yang memuat berkas ini**. Hasil hubungan skor-volatilitas baru dihitung sesudahnya, dan hash commit pembeku dicatat di hasil. Uji ini retrospektif: bukan uji ke depan, bukan dasar sinyal, tidak mengubah label situs (semua tetap **Not tested**).
Sumber klaim: Sayyaf & Rosyadi, *J. Economics and Business UBS* 14(3), 2025 (catatan: `ANALISIS-ARTIKEL-BANDARMOLOGY-UBS.md`).

## Yang sudah dilihat sebelum pembekuan (diungkap)
- Audit data (cakupan, hari bervolume 0, satuan volume) dan kalibrasi **distribusi marginal** skor dan volatilitas ke-17 emiten artikel (2020-2023). Hubungan skor dengan volatilitas **belum dihitung**.
- Volatilitas = simpangan baku return harian yang dianualkan (%): rata-rata 64,3, SD 24,5, minimum 0,00, maksimum 113,9 pada ke-17 emiten (N = 68), vs artikel 62,9 / 24,3 / 0,0 / 112,7. Minimum 0,0 cocok: KREN 2023 bertahan di harga Rp50 sepanjang tahun (nilai transaksi rata-rata Rp5,9 juta per hari). Definisi ini dianggap yang dipakai artikel.
- Skor: **tidak ada** definisi sederhana yang mereproduksi sebaran skor artikel (rata-rata 13,82, SD 4,114, rentang 1-26). Definisi terdekat memberi rata-rata sekitar 13-14 dengan SD 6,4-6,8, dan angka per emiten yang dikutip artikel (mis. ATIC 2020 22,2; EMTK 2023 8,3) tidak cocok. Jadi yang diuji adalah **klaim sebagaimana tertulis** dengan definisi di bawah, bukan angka skor artikel.
- Dua temuan sebelumnya yang membentuk aturan: banyak saham Teknologi sangat tidak likuid (10,3% hari-saham bervolume 0, 2020-2023), dan data VG tidak memuat saham yang sudah delisting.

## Definisi (beku)
Semua dari tabel tersimpan (`price_bars`, `price_adj`, `tickers`); tanpa panggilan feed. Harga = `close` disesuaikan split/bonus (`close_adj`); rights issue tidak disesuaikan (keterbatasan).
- **Return harian** r_t = close_adj_t / close_adj_(t-1) - 1.
- **VA (volume abnormal)**: volume_t > 5 x median volume 20 sesi sebelumnya (hari ini tidak ikut), median > 0.
- **HE (harga ekstrem)**: |r_t| > 3 x simpangan baku r pada 20 sesi sebelumnya (hari ini tidak ikut), simpangan baku > 0.
- **Skor_t** (tahun t) = % hari valid dalam t yang memenuhi VA **atau** HE (kata artikel: "salah satu atau kedua"); hari valid = kedua jendela 20 sesi terisi.
- **Volatilitas_t** = simpangan baku r harian tahun t x akar(250) x 100 (%).
- **Populasi U**: saham-tahun 2020-2025 dengan >= 150 hari valid, nilai transaksi rata-rata harian >= Rp500 juta, hari bervolume 0 <= 20%. Kapitalisasi_t = listed_shares x close pada sesi terakhir tahun t. 2026 (tahun parsial) tidak dipakai. Populasi replikasi **R**: ke-17 emiten artikel x 2020-2023 (tanpa filter likuiditas, seperti artikel; N <= 68).

## Hipotesis primer (satu)
**H-P**: skor tahun t memprediksi volatilitas tahun t+1 setelah mengontrol volatilitas t, ln(kapitalisasi_t), ln(nilai transaksi rata-rata_t), porsi hari bervolume 0 pada t, dan dummy tahun.
Model: Vol_(t+1) = a + b Skor_t + c Vol_t + d ln(Kap_t) + e ln(Nilai_t) + f Nol_t + dummy tahun + galat; OLS; galat baku terklaster per saham (CR1).
- **Periode pengembangan**: t = 2020-2023 (Vol 2021-2024). **Di luar sampel**: t = 2024 (Vol 2025); aturan tidak boleh diubah setelah melihatnya.
- **Didukung (retrospektif)** bila: b > 0, p dua sisi < 0,05 (terklaster), dan interval bootstrap 95% (resampling saham, 2.000 ulangan, seed tetap) tidak memuat 0 pada periode pengembangan, **dan** di luar sampel b > 0 dengan p satu sisi < 0,05. **Tidak didukung** bila interval pengembangan memuat 0. Selain itu: **sebagian**.

## Uji sekunder (deskriptif, tanpa lulus/gagal)
- **T1 replikasi** pada R: OLS pooled Vol_t ~ Skor_t (tahun sama), bandingkan dengan artikel (koefisien 2,643; R2 0,200); galat baku biasa dan terklaster per saham.
- **T2 sirkularitas** pada U (tahun sama): korelasi Skor-Vol dibanding korelasi Skor-Vol_tanpa_HE (volatilitas dari hari non-HE saja), dan skor hanya-VA vs hanya-HE. Disebut **mekanis** bila korelasi turun >= 50% saat hari HE dikeluarkan dari volatilitas.
- **T3** efek tetap saham (within) dan uji permutasi (acak tahun skor dalam saham, 2.000 ulangan) pada R dan pada U.
- **T5 perluasan**: U dibatasi sektor Teknologi (klasifikasi sekarang), per sektor, dan R.
- **Sensitivitas** (laporan, bukan pemilihan): (k=3, HE |r|>=10%), (k=4, HE |r|>=20%), hanya-VA (k=5), hanya-HE (3 sigma), volatilitas dari return logaritmik. BH atas hasil b primer pada varian ini.

## Keterbatasan (dinyatakan sebelum hasil)
Bias penyintas (saham delisting tidak ada di VG); sektor = klasifikasi sekarang; rights issue tidak disesuaikan (bisa dihitung sebagai hari ekstrem); definisi VA/HE asumsi karena artikel tidak mendefinisikannya dan sumber yang dibaca (halaman Naim dkk. 2021) juga tidak; hasil retrospektif, 17 emiten artikel hanya contoh kecil.

## Proses
1. Commit berkas ini (dengan izin pemilik) = pembekuan. 2. Jalankan skrip scratch, simpan JSON keluaran. 3. Tulis hasil di `ANALISIS-ARTIKEL-BANDARMOLOGY-UBS.md` dengan angka dari keluaran dan hash commit pembeku. 4. Bahasa deskriptif, tanpa saran beli/jual.
