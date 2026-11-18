# Catatan: artikel "Pengaruh Aktivitas Bandarmology terhadap Volatilitas Harga Saham ... Sektor Teknologi ... 2020-2023" dan kaitannya dengan Vektor Gauss

Tanggal: 19 Nov 2026. Status: catatan bacaan, **bukan** hasil uji dan bukan dasar sinyal. Tidak ada kode yang berubah.

## Sumber yang benar-benar dibaca
- PDF 20 halaman penuh (berkas unduhan pemilik, `Downloads/chaerudin,+23.+556-575_UBS_FIX_-_Chaidhir_Rais_Sayyaf.pdf`, teks diekstrak dengan `pdftotext`). Seluruh isi dibaca: abstrak, pendahuluan, metode, hasil, kesimpulan, daftar pustaka.
- Artikel jurnal, bukan skripsi: Sayyaf & Rosyadi (Universitas Muhammadiyah Surakarta), *Journal of Economics and Business UBS* 14(3), Mei-Juni 2025, hlm. 556-575.
- Tabel 1-3 (skor Z, Grover, Springate), uji Kruskal-Wallis, tabel akurasi dan aritmetika regresi dihitung ulang dengan skrip sekali pakai di scratchpad sesi (tidak di repo; Python murni).

## Isi yang terkonfirmasi
- 17 emiten teknologi BEI x 4 tahun (2020-2023) = 68 pengamatan; purposive sampling; hanya laporan tahunan dan data harga; SPSS 25.
- Skor "bandarmology" = persentase hari dalam setahun dengan volume abnormal (VA) atau harga ekstrem (HE).
- Regresi sederhana: koefisien 2,643, R2 = 0,200, F = 16,46. Regresi moderasi (dummy risiko kebangkrutan dari G-Score): interaksi -1,540, p = 0,245 (tidak signifikan).
- Akurasi model kebangkrutan: Z 85%, G 83%, S 79%; F1 G = 0,65, Z dan S = 0,5; Kruskal-Wallis H = 121,2.

## Hasil hitung ulang (dari tabel di artikel)
- Aritmetika regresi (R2, F, t) cocok.
- Skor Z (4 rasio) dan Springate terproduksi persis (68 dari 68 baris).
- G-Score: rasio pertama (X1) identik dengan laba ditahan/aset (kolom X2 tabel Z) di 68 baris, bukan modal kerja/aset seperti model Grover; tanda koefisien ROA +0,016 (aslinya -0,016), memengaruhi label 1 baris (KREN 2021); asal kolom X2 tidak bisa dilacak.
- 1 label zona Z tidak sesuai batas standar (skor 2,936 diberi "abu-abu", batas atas Z'' 2,6; batas yang dipakai tidak dinyatakan).
- Teks G-Score 2023 menulis 6 bangkrut/11 sehat; tabel menunjukkan 7/10.
- Regresi sederhana dan moderasi: seluruh t, p, interval kepercayaan, galat baku dan R2 terkoreksi konsisten secara internal (p dihitung ulang tanpa pustaka statistik). Tambahan dua suku (dummy risiko kebangkrutan dan interaksi) hanya menaikkan R2 sebesar 0,031; uji gabungannya F(2,64) = 1,30, p = 0,28. Model moderasi tidak lebih baik dari model sederhana. Data mentah (skor bandarmology, volatilitas) tidak ada, jadi regresi tidak bisa direplikasi, hanya dicek keselarasannya.
- **Kruskal-Wallis tidak terproduksi persis:** dari skor di tabel 1-3, H = 119,5 (artikel 121,2); peringkat rata-rata Z 161,4 (sama dengan artikel), S 94,5, G 51,6, sedangkan artikel menuliskan G 96,31 dan S 50,12 (terbalik). Kesimpulan "signifikan" tidak berubah. Uji Friedman (data berpasangan) juga signifikan, tetapi sama-sama tidak mengukur akurasi karena skor berbeda skala (Z'' -0,9..169; Springate -31,8..7,9; Grover -11..2,9).
- **Tabel akurasi tidak terproduksi:** Z-Score hanya menandai 5 dari 68 baris sebagai bangkrut, padahal "error tipe 1 = 11%" butuh sekitar 7,5 kasus pada 68 pengamatan; jumlah kasus dari semua baris tabel tidak bulat. Dasar hitungannya tidak dijelaskan.
- Ketiga model sangat tidak sepakat: Z menandai 7% baris bangkrut, G dan S masing-masing 29%; ketiganya sepakat bangkrut hanya di 3 dari 68 baris. Hasil "akurasi" karena itu sepenuhnya bergantung pada acuan kebenaran yang tidak dinyatakan.

## Masalah metodologi (urut berat)
1. Hubungan utama hampir pasti sirkular: skor X dibangun dari hari harga ekstrem/volume abnormal, Y adalah volatilitas harga. Ambang VA/HE, rumus dan satuan volatilitas tidak diberikan.
2. Bukan analisis broker summary: pendahuluan mendefinisikan bandarmology lewat broker summary, tetapi tidak ada data broker yang dipakai; hari anomali disebut "manipulasi" tanpa bukti manipulasi; ambang 15% "spekulatif" tanpa sumber.
3. "Akurasi" kebangkrutan tanpa acuan kebenaran yang dinyatakan, dan angka tabel akurasinya tidak terproduksi pada N = 68; sampel membuang saham yang disuspensi permanen (bias penyintas); Kruskal-Wallis membandingkan skor mentah berbeda skala (bukan akurasi) pada 68 pengamatan yang sama di tiga kelompok (tidak independen).
4. Pemilihan G-Score tidak konsisten: false positive 0% berarti presisi 100%, sehingga F1 0,65 mengimplikasikan recall sekitar 0,48 (hitungan sendiri, dari definisi galat artikel); disebut "paling stabil" padahal melewatkan sekitar separuh kasus.
5. 68 baris dari 17 emiten berulang 4 tahun dianalisis dengan regresi biasa (tanpa penyesuaian klaster); bahasa kausal untuk korelasi sezaman. Kesimpulan menyebut efek pada saham "yang mengalami kesulitan keuangan", bertentangan dengan uji moderasinya sendiri.
6. Satuan tidak konsisten (skor dalam persen hari vs "14 hari per tahun"); volatilitas minimum 0,0 tidak dijelaskan.
7. Rujukan (dinilai dari judul saja, isinya tidak dibaca): beberapa tidak sesuai dengan klaim yang disandarkan; dua artikel berbeda memakai DOI yang sama; G-Score disandarkan ke Piotroski (2000), yang adalah F-Score sembilan indikator.

## Kaitan dengan Vektor Gauss
- Bukan bukti untuk sinyal apa pun: asosiasi sezaman, tanpa return, biaya, atau uji di luar sampel. Tetap **Not tested** (`AGENTS.md` bagian 5).
- Hasilnya tidak berlaku untuk analisis broker kita (`RETAIL_BROKERS`, `FOREIGN_BROKERS`), karena artikel tidak memakai data broker.
- Bahasa: kata "manipulasi" untuk saham tertentu adalah tuduhan yang tidak bisa dibuktikan dari data kita; narasi tetap deskriptif.
- Ide yang mungkin berguna kelak, **belum dikerjakan dan belum diuji**: frekuensi hari volume abnormal per tahun dengan ambang tertulis; skor Z''/Springate dari data fundamental (keduanya hanya deskriptif).
- Petunjuk literatur (belum dibaca): Rasyid et al. 2025 (random forest, fitur fundamental/teknikal/bandarmologi), dikutip artikel ini.

## Belum diketahui
Definisi operasional VA/HE dan volatilitas, daftar 17 emiten, acuan "kebangkrutan sebenarnya", penyesuaian split pada data harga.
