# Hasil uji pra-registrasi: zona harga (pita biaya, stop dan target dari riwayat saham) (19 Nov 2026)

Aturan dibekukan di `f029b5a` (`PRAREGISTRASI-UJI-ZONA-DRAF.md`); kode `3c8cd84` (`vg research-zones`, hanya membaca tabel tersimpan, tanpa feed).
Run penuh: 19 Nov 2026 21:15-21:21 WIB di VPS, `--reps 2000 --sensitivity --save` (snapshot `zones_edge_research_v1`), jendela 2023-01-02..2026-11-11,
pengembangan 2023-2025, di luar sampel dari 2026-01-02, biaya 1,7%. Satu-satunya hal yang dilihat dari data nyata sebelum run penuh adalah jumlah trade
per lengan pada run asap 25 saham (untuk memastikan kode tidak error); angka return tidak dibaca.

## Hasil utama (satu hipotesis, beku)
D = rata-rata net trade di dalam/bawah pita - rata-rata net trade di atas pita (aturan: stop "low 20%", target "high 25%", 10 sesi).

| Periode | IN (n) | OUT (n) | D [95%] | p satu sisi |
|---|---|---|---|---|
| Pengembangan | -1,96% (65.414) | -1,50% (47.431) | **-0,46%** [-0,76%, -0,18%] | 0,9985 |
| Di luar sampel | -4,20% (26.525) | -3,22% (15.624) | -0,98% [-2,39%, +0,47%] | 0,8961 |
| Penuh | -2,51% (93.677) | -1,89% (63.866) | -0,62% [-1,13%, -0,10%] | 0,993 |

- **Pita biaya memisahkan hasil: tidak didukung.** D pada pengembangan negatif dan intervalnya seluruhnya di bawah 0: trade di dalam/bawah pita lebih buruk dari yang di atasnya.
- **Layak dibahas sebagai aturan: tidak.** Kedua lengan net negatif setelah biaya (sekitar -2% pengembangan, -4% di luar sampel).
- Catatan penyimpangan dari teks beku: blok efektif memakai blok bootstrap (10) bukan 5, sehingga di luar sampel 20,1 blok (< 30) dan alasan "too few effective blocks" muncul;
  dengan pembagi 5 jadi 40,2 (>= 30). Vonis "tidak didukung" ditentukan oleh interval pengembangan (D < 0), jadi tidak berubah karena penyimpangan ini.

## Sekunder (eksploratif; q-value BH semuanya 0,994)
- S1 aturan vs hold (semua trade): -0,12% [-0,66%, +0,42%]: stop/target tidak menambah dibanding hold.
- S2 hold saja, di dalam vs di atas pita: -0,96% [-1,85%, -0,07%]: pita saja pun tidak membantu.
- S3 di bawah pita vs di dalam pita: -0,36% [-0,90%, +0,17%] (di dalam pita hanya 3.729 trade).
- S4 H=5: -0,32% [-0,59%, -0,06%].
- S5 di dalam pita, BPI5 kuintil atas vs lainnya: -0,19% [-0,38%, +0,01%] (konsisten dengan uji BPI 8 Nov: tidak ada keunggulan).
- Sensitivitas (pasangan stop/target lain, 3 atau 10 pembeli teratas, pita hanya biaya): D antara -0,30% dan -0,63%; tidak ada yang positif.

## Bacaan
Dengan definisi beku ini, "masuk di bawah biaya pembeli terbesar dan VWAP" tidak menandai titik masuk yang lebih baik; arahnya justru sedikit lebih buruk, dan aturan stop/target
dari riwayat saham tidak membuat trade untung setelah biaya 1,7%. Zona tetap sah sebagai deskripsi masa lalu (kalibrasinya mendekati nominal), tetapi tidak ada dasar untuk menampilkannya sebagai indikator.

## Keterbatasan (dari pra-registrasi, plus)
Retrospektif; bias penyintas; rights dikeluarkan bukan disesuaikan; tanpa kontrol beta/sektor/momentum (IN = harga di bawah rata-rata 10 sesi, jadi selisih bisa mencerminkan momentum jangka pendek, bukan zona);
tick diabaikan; tangga pembeli top 25 (batas bawah biaya modal); satu rezim 3,9 tahun; biaya 1,7% datar. Hanya satu keluarga aturan yang diuji; hasil negatif tidak membuktikan tidak ada formula lain,
dan tidak menguji versi yang memakai kelompok broker (asing, institusi lokal, retail) secara langsung.
