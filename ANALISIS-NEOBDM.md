# Analisa NeoBDM — screener "Top Akum Asing / Akum Bandar / Retail Jualan"

*25-26 Nov 2026. Dilihat langsung di neobdm.tech (sesi browser pemilik, sudah login): `/dashboard/screener/`, `/dashboard/settings/`, `/faq/`,
`/tutorial/neobdm`, dan respons `GET /api/screeners/dashboard` yang dipanggil halaman itu sendiri (dibaca saja). Data sesi 25 Nov 2026.
Dokumen ini mendeskripsikan apa yang terlihat dan membandingkannya dengan VG. **Not tested**: tidak ada klaim bahwa peringkat NeoBDM
mendahului kenaikan harga; tidak ada data NeoBDM yang disalin ke VG.*

**Ringkasan.** NeoBDM menyatakan sendiri di FAQ bahwa semua rumus dan perhitungannya adalah "rahasia dapur dan tidak akan dibahas maupun
dijawab". Jadi rumus persisnya **tidak diketahui**. Yang bisa dibaca hanya definisi screener (kolom, filter, urutan) dan deskripsi
singkat kolom dari API-nya.

## 1. Definisi enam screener (fakta dari respons API)

| Screener | Kolom diurutkan (menurun) | Deskripsi kolom menurut NeoBDM |
|---|---|---|
| Top Akum Asing | `f_dn_0` (%Fd0) | %Foreign Flow Hari ini |
| Top Akum Asing 5d | `f_cn_5` (%Fc5) | %Foreign Flow Kumulatif 5 candle |
| Top Akum Bandar | `m_dn_0` (%Md0) | %Bandar Flow Hari ini |
| Top Akum Bandar 5d | `m_cn_5` (%Mc5) | %Bandar Flow Kumulatif 5 candle |
| Top Retail Jualan | `nr_dn_0` (%NRd0) | %NonRetail Flow Hari ini |
| Top Retail Jualan 5d | `nr_cn_5` (%NRc5) | %NonRetail Flow Kumulatif 5 candle |

Kolom lain di setiap tabel: `close`, `pct_1` (%perubahan harga 1 candle). Syarat setiap screener: nilai flow >= 0%.

Filter bersama (terbaca lengkap pada tiga screener pertama: Akum Asing, Akum Asing 5d, Akum Bandar). Untuk tiga lainnya (Akum Bandar 5d,
Retail Jualan, Retail Jualan 5d) saya hanya membaca `clean_score`, `is_comp_*` dan syarat flow; filter `is_liquid`, `is_crossing`,
`is_pinky`, `suspend`, `special_notice` sengaja tidak ikut kueri saya, jadi **belum diverifikasi** apakah ada di sana:
`is_liquid = true`, `clean_score >= 2`, `is_crossing = false`, `is_pinky = false`, `suspend = false`, `special_notice = false`,
dan `is_comp_f` / `is_comp_m` / `is_comp_nr = true` sesuai metriknya.

Menu "Custom Screener (Legacy)" memuat nama metrik: Market Maker 1D/5D (%), Market Maker Cumulative 1D/5D, Non Retail 1D/5D (%),
Non Retail Cumulative 1D/5D (%), XYZ Clean Buy Normalized 1D/5D.

## 2. Yang bisa dibaca dari strukturnya (inferensi, bukan klaim NeoBDM)
1. "Retail Jualan" mengurutkan **%NonRetail Flow** positif; bukan ukuran retail yang berdiri sendiri. Karena setiap transaksi punya pembeli
   dan penjual, non-retail membeli berarti retail menjual.
2. "Bandar" di menu legacy bernama "Market Maker". Hubungan `clean_score` dengan "XYZ Clean Buy Normalized" hanya dugaan.
3. Kebersihan data dijaga lewat **filter** (crossing, pinky, suspend, special notice, likuiditas), sebelum diurutkan.
4. Data EOD (kolom "Update: 25 Nov 2026"); jam pembaruan tidak dicek.

## 3. Tidak diketahui
Penyebut persentase flow (PWON tampil +68,3% asing hari itu); daftar broker yang dihitung asing / bandar / non-retail; arti `clean_score`
dan `is_comp_*`; ambang `is_liquid`; cara "bandar" ditentukan. Tidak ditebak di sini.

## 4. Perbandingan dengan VG
| Aspek | NeoBDM | VG |
|---|---|---|
| Asing | `%Foreign Flow` (penyebut tidak diketahui) | `FOREIGN_BROKERS`, net 5 hari terhadap free float (`FLOAT2-ASING-PADAT`), batas net dari `broker_levels` |
| Bandar | `%Bandar Flow` / "Market Maker" | `bpi3`/`bpi5` (konsentrasi beli minus jual), `BANDAR-CANDIDATE`, wash `AKUM-NETRAL-WASH` |
| Retail jual | `%NonRetail Flow` | `RETAIL_BROKERS`, `retail_div_state` dengan batas pasti (interval) |
| Crossing | Saham crossing dibuang dari screener | `CROSSING-TINGGI` hanya flag (`nonreg_ratio` > 20%) |
| Uji edge | Tidak ada yang terlihat | `research_v1`: tidak ada pola yang membayar biaya (lihat `RINGKASAN-PENGUJIAN.md`) |

## 5. Keterbatasan
Satu hari data, satu akun, satu halaman. Tidak ada rumus yang diverifikasi dan tidak ada perhitungan ulang dari data VG untuk dibandingkan
dengan angka NeoBDM. Perbandingan ticker-per-ticker (mis. apakah daftar "Top Akum Asing" 25 Nov cocok dengan `nff` VG) belum dilakukan.
