# Hasil uji pra-registrasi: apakah tanda akumulasi menambah sesuatu di saham yang sedang uptrend (20 Nov 2026)

Aturan dibekukan di `1a5d8a8` (`PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md`); kode `27a2a23` + perbaikan urutan stream `26b457a`
(`vg research-uptrend`, hanya membaca tabel tersimpan, tanpa feed). Run penuh di VPS, selesai 20 Nov 2026 02:02 WIB, dari salinan kode di
`~/vg-scratch` (folder app tidak disentuh): `--no-rebuild --reps 2000 --sensitivity --save` (snapshot `uptrend_edge_research_v1`).
Event sampai 2026-11-20; di luar sampel dari 2026-01-02. Return dan kontrol ala `research.py` (selisih terhadap pembanding, bersih biaya).
Sebelum run penuh hanya dilihat jumlah baris per lengan (h5: UP-ACC 9.409, UP-NONE 4.329); tidak ada return yang dibaca.

## Hasil utama (H=5 dan H=20, koreksi Holm atas dua p di luar sampel)
D = selisih bersih rata-rata (uptrend, >= 2 tanda akumulasi) - (uptrend, 0 tanda).

| Horizon | Jendela | UP-ACC n, net [95%] | UP-NONE n, net [95%] | D [95%] | p satu sisi | Blok efektif |
|---|---|---|---|---|---|---|
| 5 | pengembangan | 7.511, -1,76% [-2,05%, -1,47%] | 3.703, -1,52% [-1,95%, -1,12%] | -0,24% [-0,77%, +0,30%] | 0,82 | 139,6 / 138,0 |
| 5 | di luar sampel | 1.603, -1,34% [-1,99%, -0,66%] | 527, -0,89% [-1,93%, +0,10%] | -0,46% [-1,60%, +0,83%] | 0,76 (Holm 1,0) | 37,8 / 33,0 |
| 5 | penuh | 9.272, -1,71% | 4.271, -1,43% | -0,28% [-0,77%, +0,20%] | 0,87 | 179,4 / 173,0 |
| 20 | pengembangan | 7.353, -3,06% [-4,26%, -1,86%] | 3.623, -2,01% [-3,26%, -0,72%] | -1,05% [-2,93%, +0,75%] | 0,87 | 34,4 / 34,0 |
| 20 | di luar sampel | 1.552, +0,05% [-1,80%, +2,18%] | 518, +0,87% [-1,73%, +3,95%] | -0,83% [-3,17%, +1,56%] | 0,78 (Holm 1,0) | 8,9 / 7,8 |
| 20 | penuh | 9.176, -2,59% | 4.247, -1,59% | -1,00% [-2,55%, +0,47%] | 0,90 | 44,4 / 42,9 |

- **Vonis: tidak didukung di kedua horizon.** Interval D pada pengembangan memuat 0 dan titiknya negatif; di luar sampel juga negatif. Tidak layak disebut.
  Pada H=20 blok efektif di luar sampel (8,9 / 7,8) juga di bawah `MIN_EFF_BLOCKS` 30.
- Arah yang terlihat justru berlawanan dengan klaim: hari uptrend **dengan** >= 2 tanda akumulasi sedikit lebih buruk daripada uptrend **tanpa** tanda (tidak berbeda jelas dari nol).
- Kedua lengan net negatif setelah biaya pada pengembangan (sekitar -1,5% sampai -1,8% pada 5 sesi), jadi uptrend saja juga tidak menutup biaya dalam kerangka ini.

## Sekunder (eksploratif, horizon 5, q BH)
- S1 jumlah tanda: satu tanda vs nol -0,62% [-1,16%, -0,13%]; tiga tanda vs nol -0,37% [-0,90%, +0,20%] (q 1,0). Tidak ada pola "makin banyak tanda makin baik".
- S2 satu tanda saja: BPI -0,46%, pembeli bertahan (BUYER) -0,58% [-1,09%, -0,10%], net beli -0,20% (semua q 1,0).
- S4 tanpa syarat uptrend (semua saham likuid, >= 2 vs 0 tanda): +0,16% [-0,08%, +0,40%] (q 0,77).
- S5 pembeli utama asing atau lokal (dari uji kelompok broker) di saham uptrend vs UP-NONE: +0,18% [-0,16%, +0,53%] (q 0,77).
- S6 replikasi 2026 dengan tabel lengkap: -0,48% [-2,63%, +1,73%] (q 1,0); UP-NONE hanya puluhan baris, sampel kecil.
- S3 lengan sendiri (net terhadap pembanding, jendela penuh): UP-ACC -1,71% [-1,98%, -1,45%], UP-NONE -1,43% [-1,82%, -1,05%].

## Sensitivitas (pasangan utama, H=5, jendela penuh; dilaporkan, tidak dipilih)
| Varian | D [95%] |
|---|---|
| garis BPI 0,05 | -0,04% [-0,54%, +0,46%] |
| garis BPI 0,15 | -0,30% [-0,76%, +0,13%] |
| uptrend tanpa syarat return 20 hari | -0,24% [-0,65%, +0,16%] |
| MA 10/30 | -0,29% [-0,71%, +0,12%] |
| tanda selama 10 sesi | -0,17% [-0,57%, +0,24%] |

Semua varian non-positif; tidak ada varian yang membalik hasil.

## Keterbatasan
- Retrospektif, satu rezim pasar, bias penyintas, tangga broker top 25. Tanda A-BUYER muncul di sekitar 88% hari uptrend (dicatat sebelum run, tidak diubah),
  sehingga UP-NONE adalah kelompok yang relatif kecil dan khusus.
- Hasil negatif hanya berlaku untuk **formula beku ini** (uptrend = close > MA50, MA20 > MA50, return 20 hari > median likuid; tanda dari `evidence.read` tanpa HAKA/retail).

## Akibat
- Filter screener "Uptrend with accumulation signs" boleh ada sebagai deskripsi (sesuai pra-registrasi butir 6) dengan label **Not tested** dan catatan bahwa uji 20 Nov 2026
  tidak mendukungnya; tidak ada klaim bahwa kombinasi ini mendahului kenaikan.
