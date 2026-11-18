# Catatan: skripsi UGM "Analisis Sentimen ... Data Saham Indonesia ... SVM" dan kaitannya dengan Vektor Gauss

Tanggal: 19 Nov 2026. Status: catatan bacaan, **bukan** hasil uji dan bukan dasar sinyal. Tidak ada kode yang berubah.

## Sumber yang benar-benar dibaca
- Halaman katalog: https://etd.repository.ugm.ac.id/penelitian/detail/241052 (HTTP 200, tanpa login).
- Empat PDF publik (teks biasa, Word 2019, 2-3 halaman): abstrak/intisari, daftar isi, daftar pustaka, halaman judul (`S1-2024-412642-*.pdf`, unduhan `.../home/detail_pencarian_downloadfiles/{1381452,1381458,1381469,1381445}`).
- **Tidak dibaca:** bab-bab skripsi (isi, hasil, pembahasan). Teks lengkap tidak dipublikasikan di halaman itu.

## Isi yang terkonfirmasi
- Iqbal Adi Wicaksono, skripsi S1 Ilmu Komputer, FMIPA UGM, 2024; pembimbing Dr. Nur Rokhman. 7 bab, isi sampai halaman 56, daftar pustaka halaman 57.
- Objek: ulasan Google Play untuk aplikasi **Data Saham Indonesia** (aplikasi informasi saham BEI). 1.000 ulasan; label VADER: 130 positif, 29 negatif, 841 netral.
- Metode: web-scrape, preprocessing, VADER, TF-IDF, SMOTE, pembagian data, Grid Search CV, SVM, confusion matrix.
- Hasil: SVM + oversampling akurasi 86%, presisi 54%, recall 37%; + Grid Search CV akurasi 86%, presisi 62%, recall 36%.
- Temuan pengguna: pujian "bagus"/"bantu"; keluhan informasi terlambat, aplikasi error, langganan mahal.
- Daftar pustaka 30 entri: buku data/text mining, SMOTE, VADER, ulasan aplikasi lain. **Tidak ada** rujukan harga saham, aliran broker, atau sentimen pasar.

## Kaitan dengan Vektor Gauss
- **Tidak ada bukti untuk sinyal apa pun.** Skripsi ini tidak menguji hubungan sentimen dengan return. Sentimen ulasan aplikasi bukan sentimen pasar.
- **Konteks produk sejenis** (inferensi, bukan temuan skripsi): tiga keluhan penggunanya adalah risiko kita juga: jam rilis data EOD (lihat pengukuran jam rilis feed/IDX), gangguan feed (arjum, 18 Nov), dan biaya/kuota feed. Fitur transparansi kita (`/health`, log run, label "not live", "Not tested") menjawab dua yang pertama.

## Catatan metodologi (untuk eksperimen NLP apa pun di proyek ini)
Terbukti dari dokumen:
1. Akurasi 86% hampir sama dengan baseline kelas mayoritas (841/1000 = 84,1%). Selisih sekitar 2 poin.
2. Kelas negatif hanya 29 ulasan: presisi/recall dari data uji sekecil itu sangat berisik; beda 54% vs 62% tidak bisa dibaca sebagai perbaikan tanpa interval kepercayaan (tidak dilaporkan).

Dugaan dari daftar isi/pustaka, **belum terbukti** (perlu bab V-VI):
3. VADER adalah leksikon bahasa Inggris; tidak ada rujukan adaptasi Indonesia dan tidak ada bagian penerjemahan di daftar isi. Bila ulasannya berbahasa Indonesia, label hanya mengukur kecocokan dengan VADER, bukan sentimen sebenarnya.
4. SMOTE (5.5) dibahas sebelum pembagian data (5.6). Bila dilakukan sebelum membagi, ada kebocoran data uji.
5. Tidak tampak validasi manual atas label.

## Daftar periksa bila kelak ada eksperimen teks (mis. pengumuman keterbukaan informasi yang sudah dikumpulkan)
- Bandingkan dengan baseline kelas mayoritas; laporkan macro-F1/PR-AUC dan interval kepercayaan (bootstrap, seperti `research.py`).
- Bagi data (menurut waktu) **dulu**, baru oversampling, hanya pada data latih.
- Leksikon/model berbahasa Indonesia; subset berlabel manual sebagai acuan.
- Hipotesis, ambang, dan kriteria lulus dibekukan sebelum return dilihat (lihat `PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md`); forward test sesudahnya; sebelum lulus tetap berlabel **Not tested**.

## Belum diketahui
Periode pengumpulan ulasan, fitur aplikasi (bab 3.1), model pembanding yang disebut abstrak, dan isi bab hasil.
