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

## Hasil uji pada data VG (19 Nov 2026)
Aturan dibekukan sebelum hubungan skor-volatilitas dihitung: `PRAREGISTRASI-UJI-ARTIKEL-UBS-DRAF.md`, commit `8c06eb5`. Data: `price_bars`/`price_adj`/`tickers` (ekspor 1.203.620 baris, 2020-2025, sha256 `8f84d15c...`), nol panggilan feed, hanya `SELECT`. Skrip Python murni di scratchpad sesi (bukan repo); keluaran identik pada dua kali jalan (seed tetap). Uji-diri OLS/klaster/bootstrap pada data sintetik lulus; EMTK 2021 dicocokkan dengan SQL independen (13 hari VA dari 247 = 5,2632%; volatilitas 53,9482; sama persis).
Skor = % hari dengan volume > 5x median 20 sesi sebelumnya atau |return| > 3 simpangan baku 20 sesi sebelumnya (definisi saya; artikel tidak mendefinisikannya). Populasi U = 2.451 saham-tahun, 743 saham, yang lolos filter likuiditas.

**Hipotesis primer (skor tahun t -> volatilitas t+1, dengan kontrol): TIDAK DIDUKUNG menurut aturan beku.**
- Pengembangan (t = 2020-2023, n = 1.509, 591 saham): b = 0,238 (galat terklaster 0,140), p = 0,089, bootstrap 95% [-0,043; 0,525] memuat 0.
- Di luar sampel (t = 2024, n = 390): b = 0,681, p satu sisi = 0,0036, bootstrap [0,187; 1,196]. Positif, tetapi satu tahun saja dan tidak mengubah vonis pengembangan.
- Sensitivitas (pengembangan): semua p antara 0,06 dan 0,79; q BH >= 0,19, tidak ada yang bermakna. Di luar sampel semua varian berbasis volume positif (p < 0,01), varian hanya-harga-ekstrem tidak (p = 0,72).

**Uji sekunder (deskriptif)**
- T1 replikasi 17 emiten artikel (N = 68, tahun sama): b = 0,881, R2 = 0,053, r = 0,23 (artikel: 2,643; 0,200; 0,447). Galat baku biasa p = 0,058; terklaster per saham p = 0,139. Kekuatan hubungan artikel tidak terpulihkan dengan definisi ini (definisi skor artikel tidak diketahui, jadi ini bukan bukti kesalahan hitung artikel).
- T2 sirkularitas (U, tahun sama): korelasi skor-volatilitas 0,50; tanpa hari harga ekstrem 0,37 (rasio 0,74): tidak mekanis menurut aturan 50%. Hanya-volume 0,51, hanya-harga-ekstrem 0,23. Hubungan sezaman terutama dibawa oleh lonjakan volume. (Pada 17 emiten: hanya-volume 0,20, hanya-harga 0,43; sampel kecil.)
- T3 dalam-saham (efek tetap): U kemiringan 1,31, p terklaster 5,7e-17, p permutasi 0,0005 (tahun dengan lebih banyak hari anomali berbeda volatilitasnya pada tahun yang sama). 17 emiten: 0,63, p 0,33, permutasi 0,28.
- T5 sektor: korelasi sezaman 0,41-0,66 di semua sektor; **Teknologi terendah (0,33)**, bukan lebih tinggi. H-P pada Teknologi saja: n = 62, 30 saham, b = -0,28, p = 0,70, interval [-1,85; 0,96] (terlalu kecil untuk menyimpulkan).

**Arti:** di data kita, hari-hari volume atau harga anomali memang berjalan bersama volatilitas pada tahun yang sama, di semua sektor dan bukan khas Teknologi; itu bukan bukti manipulasi dan bukan bukti bahwa skor memprediksi volatilitas tahun berikutnya (setelah volatilitas tahun ini dikendalikan, tidak lolos di pengembangan, positif hanya pada 2024). Tidak ada return, biaya, atau uji ke depan yang diuji: **bukan sinyal**, tetap **Not tested**.
**Keterbatasan:** bias penyintas (saham delisting tidak ada di VG), sektor = klasifikasi sekarang, rights issue tidak disesuaikan, definisi VA/HE dan ambang 5x/3 sigma adalah asumsi saya (sensitivitas dilaporkan), "valid" untuk tahun t+1 hanya mensyaratkan >= 150 return (tidak ada filter likuiditas tahun itu; penafsiran atas teks aturan), uji-uji sekunder tidak dikoreksi untuk banyak uji.

**Temuan sumber (Langkah 0):** halaman Naim dkk. 2021 tidak memuat definisi volume abnormal/harga ekstrem/volatilitas (metode di PDF, tidak diunduh); halaman Rasyid 2025 dan DOAJ Wijaya 2024 diblokir (403), isinya tidak terverifikasi. DOI `10.15575/jim.v4i2.30422` di artikel terbukti milik artikel kehutanan Sukmayana 2023 (halaman dibuka), jadi salah untuk Wijaya; DOI Wijaya yang benar menurut hasil pencarian (belum dibuka): `10.24123/mabis.v23i2.808`.

## Metrik "bandarmology" di screener Stockbit: aturan yang terbaca dan dokumentasinya (19 Nov 2026)
Status: catatan bacaan dari halaman dan aplikasi yang dibuka hanya untuk dibaca (tanpa menyimpan atau mengubah apa pun, tanpa panggilan feed). **Bukan hasil uji dan bukan sinyal; tetap Not tested.** Tujuannya mengetahui apakah ukuran akumulasi Stockbit bisa direplikasi di VG.

**Aturan yang terbaca di terminal Stockbit** (universe IHSG):
- Preset "Big Accumulation" (22 saham saat dibuka): Bandar Accum/Dist > 20 dan Value (Today) > 3 B. "Big Distribution" (favorit akun): Accum/Dist < -20 dan Value (Today) > 3 B.
- Preset "Bandar Accumulation Uptrend" (74 saham): Bandar Value > 1 x Bandar Value MA 20; Value MA 20 > 1 B; Previous Bandar Value <= 1 x Bandar Value; Bandar Value MA 10 > 1 x Bandar Value MA 20.
- Screener favorit akun "Stockbit Accumulation Uptrend" (pembaruan 10 Nov 23): Previous Bandar Value < 1 x Bandar Value; Bandar Value MA 10 > 1 x Bandar Value MA 20; Bandar Accum/Dist > 25; harga sebelumnya dan sekarang > 0. "1 Week Price Returns" (02 Nov 23): Bandar Accum/Dist > 10, 1 Week Price Returns (%) >= 3, Popularity > 10.000, ditambah syarat data > 0 (harga, volume, 52 week low/high); ini screener buatan akun, bukan preset bawaan.
- Kategori metrik Bandarmology berisi 7 metrik: Bandar Accum/Dist, Bandar Acc/Dist MA 2, MA 5, Bandar Value, Previous Bandar Value, Bandar Value MA 10, MA 20. Pemilih metrik tidak menampilkan deskripsi atau tooltip.

**Dokumentasi publik (8 halaman Stockbit dibaca):**
- Bandar Value: nilai transaksi (rupiah) dari 3 broker teratas sisi beli dan jual, dijumlahkan kumulatif per hari; titik balik dibaca dari MA 10 (Help Center, "Chartbit: Cara mengakses indikator Bandarmology"). Bandar Movement: volume 3 broker teratas, dijumlahkan per hari. Bandar Volume: volume harian, hijau net beli, merah net jual.
- Bandar Detector memakai Broker Summary dengan skenario 3, 5, atau 10 broker dan rentang tanggal pilihan pengguna; label hasil (Big Acc, Big Dist, Normal, Small, Netral) tanpa ambang angka.
- Artikel screener Bandarmology hanya berisi langkah pemakaian dan nama preset.

**Tidak terjawab (tidak ada di sumber yang bisa dibuka):** rumus Bandar Accum/Dist beserta skala dan satuannya; arti Previous Bandar Value dan MA 2/5/10/20 secara rinci; apakah Bandar Value netto atau bruto; titik awal kumulasi; cara memilih "3 broker teratas" (per hari atau per periode). Halaman rujukan yang dijanjikan artikel Chartbit ("Bandar Movement, Bandar Value and Bandar Volume") mengembalikan HTTP 404. Pencarian web tidak menemukan rumus; rumus Accumulation/Distribution umum (harga high/low/close x volume) berbeda dasar data dan **tidak boleh dianggap sama**.

**Arti untuk VG:** definisi Stockbit tertutup di titik terpenting, jadi screener "akumulasi uptrend" mereka tidak bisa diuji apa adanya. Bandar Value kemungkinan didekati dari `broker_flows_full` (sejak Jan 2023), tetapi itu tebakan sampai dicocokkan dengan angka Stockbit (butuh acuan angka dari layar; belum ada). Bandar Accum/Dist tidak bisa didekati dari dokumentasi. Mengikuti catatan UBS di atas, ukuran apa pun yang dibangun sendiri harus dibekukan lebih dulu (pra-registrasi) dan diuji lewat `research.py`, dengan biaya dan uji ke depan.

**Uji kecocokan Bandar Value Stockbit pada data VG (19 Nov 2026): tidak ada kecocokan.** Acuan: kolom "Previous Bandar Value" (penutupan 18 Nov) untuk 53 saham, dibaca dari layar screener pada 19 Nov 14:31 WIB (disalin dari teks halaman, transkripsi tidak diperiksa ulang satu per satu). Lima definisi kandidat dari `broker_flows_full`, dibekukan sebelum hasil dilihat dalam skrip scratch `bv_match.py` (sha1 `b1a123dd...`, tidak ada di repo): bersih 3, 5, dan 10 broker pembeli teratas ditambah penjual teratas; bersih 3 broker dengan beli kotor terbesar; beli kotor 3 teratas dikurangi jual kotor 3 teratas. Masing-masing dikumulasi pada lima jendela (seluruh data, 250, 120, 60, 20 sesi): 25 kandidat, tidak dikoreksi untuk banyak uji. Syarat cocok (ditetapkan di muka): Spearman >= 0,90, selisih relatif median <= 0,15, tanda sama >= 90%.
- Hasil: Spearman tertinggi 0,24 (bersih 3 broker, 250 sesi, 8 saham); mayoritas sekitar 0 atau negatif (sampai -0,59). Kecocokan tanda 0,3-0,75. Selisih relatif median sekitar 1,0 (angka kita jauh lebih kecil dari Stockbit, termasuk skalanya); kandidat beli-kotor terlalu besar (1,1-1,7). Tidak satu pun memenuhi syarat.
- Keterbatasan: hanya 6 dari 53 saham punya >= 300 sesi tersimpan, jadi kandidat "seluruh data" tidak teruji; jendela 250 sesi memakai 8 saham, 120 sesi 16, dan hanya jendela 20 sesi memakai ke-53 saham; banyak saham (mis. BBCA, ITMG) baru punya sekitar 27 sesi sejak 13 Okt 2026. Titik awal kumulasi dan cara memilih "3 broker teratas" pada Stockbit tidak diketahui.
- Arti: dengan definisi sederhana itu, Bandar Value Stockbit tidak bisa direplikasi dari data VG; "tidak cocok" bukan bukti bahwa rumusnya mustahil didekati. Bandar Accum/Dist tidak diuji (definisi tidak diketahui). Tidak ada pencarian rumus pasca-hoc. Langkah yang lebih tegas bila dilanjutkan: kumpulkan Previous Bandar Value beberapa hari berturut-turut dan bandingkan selisih harian dengan penambahan harian kita (tidak bergantung pada titik awal kumulasi). Semuanya tetap **Not tested** dan bukan sinyal.

## Belum diketahui
Definisi operasional VA/HE pada artikel (volatilitas kemungkinan simpangan baku return harian dianualkan: marginalnya cocok pada 17 emiten, termasuk minimum 0,0), acuan "kebangkrutan sebenarnya", dan penyesuaian split pada data harga artikel.
