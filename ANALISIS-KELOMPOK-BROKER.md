# Hasil uji pra-registrasi: harga terhadap biaya modal kelompok broker sebagai area masuk (19 Nov 2026)

Aturan dibekukan di `8139ff3` (`PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md`); kode `fbd3e8e` (`vg research-groups`, hanya membaca tabel tersimpan, tanpa feed).
Run penuh 19 Nov 2026 22:05-22:27 WIB di VPS, `--reps 2000 --sensitivity --save` (snapshot `group_edge_research_v1`), horizon 5 sesi, pengembangan 2023-2025,
di luar sampel dari 2026-01-02, return dan kontrol ala `research.py` (selisih terhadap pembanding, kontrol sektor dan momentum, bersih biaya).
Sebelum run penuh hanya dilihat: jumlah baris per tag (sekitar 56 ribu hari-saham "pembeli utama" per kelompok) dan kecocokan fitur SQL dengan acuan Python pada 54 hari-saham-kelompok
BBCA/TLKM (tanpa selisih); tidak ada return yang dibaca.

## Hasil utama (tiga hipotesis, koreksi Holm)
D = selisih bersih rata-rata (kelompok G pembeli utama, close <= biaya rata-rata belinya) - (close di atasnya).

| Kelompok | Pengembangan D [95%] | Di luar sampel D [95%] | p satu sisi di luar sampel (Holm) | Vonis |
|---|---|---|---|---|
| F asing | **+0,66%** [+0,37%, +0,95%] | -0,36% [-1,19%, +0,44%] | 0,82 (1,0) | sebagian; tidak layak ditampilkan |
| R retail | -1,36% [-1,73%, -0,99%] | -2,15% [-3,06%, -1,22%] | 1,0 | tidak didukung |
| L lokal dan lainnya | -0,83% [-1,14%, -0,51%] | -1,66% [-2,25%, -1,06%] | 1,0 | tidak didukung |

- **Tidak ada kelompok yang lolos; tidak ada area yang digambar.**
- **Asing** adalah satu-satunya yang menarik: pada pengembangan harga di bawah/di dalam biaya beli asing lebih baik daripada di atasnya (p 0,0005), tetapi tanda itu **hilang di luar sampel**
  (D negatif), jadi sesuai aturan beku vonisnya "sebagian". Kedua lengan asing net negatif setelah biaya (-0,95% dan -1,62% pada pengembangan).
- **Retail dan lokal**: justru lebih buruk saat harga di bawah/di dalam biaya modal mereka (lengan AT: retail -3,05% vs -1,70%; lokal -1,94% vs -1,11% pada pengembangan). Pola ini
  konsisten dengan harga yang sedang turun (belum diuji sebagai penyebab).

## Sekunder dan sensitivitas (eksploratif; q BH)
- S1 horizon 20: asing +1,64% [+0,66%, +2,76%] (q 0,002), retail -2,48%, lokal -1,59%.
- S4 hanya saham dengan >= 8 sesi tangga: asing +0,44% (q 0,013), retail -1,66%, lokal -0,99%.
- S3 cermin penjual (di atas - di bawah): asing -0,39%, retail +1,72% (q 0,002), lokal +1,34% (q 0,002).
- S2 pembeli utama saja (tanpa pita): net negatif untuk ketiganya (asing -1,08%, retail -2,94%, lokal -1,41%).
- S5 replikasi 2026 dengan tabel lengkap: tidak ada yang berbeda jelas dari nol (asing -1,17% [-2,33%, +0,10%], retail -0,06%, lokal -1,21%); sampel kecil.
- Sensitivitas (jendela 5/20, kuintil, 3/10 broker): asing D antara +0,41% dan +0,55% pada jendela penuh, retail -1,18% sampai -1,89%, lokal -0,81% sampai -1,06%; tanda sama dengan hasil utama.

## Bacaan
Memisahkan pembeli menurut kelompok tidak menghasilkan area masuk yang lolos. Tanda asing yang positif pada pengembangan tidak bertahan di 2026 dan, bahkan di pengembangan,
rata-rata tradenya masih rugi setelah biaya; hasil sekunder horizon 20 untuk asing (+1,64%) tampak kuat tetapi bukan bagian dari keputusan beku dan perlu pra-registrasi sendiri
sebelum dipercaya. Untuk halaman: tidak ada garis area; catatan di bawah grafik sekarang menyebut hasil uji kelompok (tanggal, vonis per kelompok).

## Keterbatasan
Dari pra-registrasi: tangga top 25 (ukuran dan biaya kelompok adalah batas bawah), kelompok menurut rumah broker bukan nasabah, bias penyintas, rights dikeluarkan, riwayat 2023+ (satu rezim),
tiga hipotesis dan belasan sekunder (Holm dan BH mengurangi, tidak menghapus risiko temuan palsu). Tambahan: label jendela hasil mencetak `2020-01-02..2026-11-05` karena memakai kalender
penuh `research.py`; kejadian hanya dari 2023-01-02. Hanya satu keluarga aturan yang diuji: hasil negatif tidak membuktikan tidak ada formula lain. Area target dan stop dari data kelompok
**tidak diuji** (sesuai pra-registrasi: hanya bila ada kelompok yang lolos).
