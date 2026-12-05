# FORWARD-REGISTER — register hipotesis uji forward (audit BL-01 / keputusan D12a)

| | |
|---|---|
| Ditulis | **2026-11-12** (WIB), di `main` setelah `b7e5025` |
| Status | **Terdaftar sebagai draf teknis**. Butir bertanda **[DRAF]** ditetapkan oleh Claude pada hari penulisan dan boleh diamandemen sampai evaluasi forward PERTAMA, hanya lewat bagian "Amandemen" dengan tanggal dan alasan. Setelah evaluasi pertama dijalankan, tidak ada yang boleh diubah. Disarankan ditinjau reviewer kedua (D22) sebelum evaluasi pertama |
| Jam forward | mulai **2026-11-09** (`engine.FREEZE_SINCE`) |
| Id aturan | `RULESET_VERSION = 2026-11-21.1`, sidik jari sha256 `cc77e07df648af68ca3a2353f5ac85049282317d41182250299370318cb2921c` (`src/vg/ruleset.py`; dijaga oleh `tests/test_ruleset_frozen.py` di CI). Versi sebelumnya: `2026-11-12.1` (`e8eecae4fae9a0161e71433e68ccce08e045b7c5f6b2c01ede1c50e39e7d820a`); lihat Amandemen A1 |
| Dasar | Register pra-registrasi Fase 4 audit (`EVIDENCE/p04_HYPOTHESIS_REGISTER.md`, sha256 `6f353dcd5811de0e…`, 2026-11-11 08:30) dan hasilnya (`PHASE_04`) |

## 0. Yang harus jujur dinyatakan di muka

- Register ini ditulis **3 hari setelah jam forward berjalan** (9 Nov). Sinyal 9–11 Nov sudah ditangkap sebelum register ada. Baris `signal_snapshot` mulai 12 Nov membawa id aturan; baris sebelumnya `NULL` (ditangkap dengan aturan commit `e70a0ab`).
- Perubahan sesudah `e70a0ab` yang memengaruhi nilai tersimpan: **BL-14 (12 Nov)**: `atr14` melewati hari tanpa transaksi (di data IDX baris itu bertanda `high = low = 0`; ATR lama terlalu tinggi untuk saham jarang). Itu **bukan aturan tag**, tetapi memengaruhi paper trade dan model biaya riset; paper trade yang dibuka 9–11 Nov memakai ATR lama. Tag yang dihasilkan tidak berubah karenanya.
- **Tidak buta.** Semua aturan dibuat September–November 2026 dengan seluruh riwayat 2020–2026 sudah terlihat; tidak ada periode sebelum 2026-09-04 yang out-of-sample bagi perancang aturan. Hasil Fase 4: **tidak ada tag** yang lolos syarat di periode V dan T sekaligus. Ekspektasi awal yang wajar: sebagian besar tag berakhir "No robust evidence".
- Forward beku 0 hasil pada saat penulisan. Tidak ada keputusan statistik di bawah ini yang dipengaruhi oleh hasil forward.

## 1. Yang dibekukan

Aturan = semua ambang, jendela, dan kode penentu tag yang tercakup sidik jari `ruleset.fingerprint()` (konstanta `vg.engine`, `vg.engine.scoring`, `vg.disclosure_rules`, himpunan broker asing/ritel, dan teks `engine._components`, `engine._classify`, `engine.is_wash`, seluruh `engine/scoring.py` dan `disclosure_rules.py`; komentar dibuang). Tidak tercakup: sumber data, perhitungan hasil (return), dashboard.
**Cara mengubah aturan (satu-satunya):** aturan baru = **tag baru** dengan tanggal mulai sendiri; naikkan `RULESET_VERSION`, tambahkan satu baris `RULESET_HISTORY`, catat di "Amandemen". Mengubah tag yang sudah ada di catatan forward tidak diizinkan, kecuali lewat amandemen tertulis yang disetujui pemilik; tag yang diubah di tempat **memulai ulang jam forward-nya** pada versi itu (`ruleset.FORWARD_RESTARTS`, lihat A1). Baris `signal_snapshot` tidak pernah ditimpa; `compute` mengisi `ruleset_version` dan `ruleset_hash` pada baris baru.

## 2. Hipotesis (keluarga 17 tag, sama dengan Fase 4)

Untuk tiap tag *i*: **H0**: rata-rata return 5 sesi (`r5` v2) saham bertag sama dengan rata-rata saham pembanding pada hari yang sama (edge = 0). **H1**: edge ≠ 0 (dua sisi). **Uji ekonomi** (hanya arah beli): batas bawah selang 95% edge > rata-rata biaya skenario B.

`AKUM-ASING`, `DISTRIBUSI-ASING`, `MARKUP`, `MARKDOWN`, `FLOAT-ASING-PADAT`, `TIKET-BESAR-AKUM`, `TIKET-KECIL-MARKUP`, `CROSSING-TINGGI`, `KSEI2-INST-AKUM`, `KSEI2-RITEL-EXIT`, `BROKER2-ASING-AKUM`, `BROKER2-DOMISILI-KONFIRM`, `FOREIGN-INST2`, `DOM-RETAIL2`, `AKUM-NETRAL-WASH`, `BANDAR-CANDIDATE`, `INSIDER2-AKUM`.
**Di luar keluarga (hanya lampiran eksploratif; ukuran sudah dinyatakan cacat, BL-04):** `KSEI-INST-AKUM`, `KSEI-RITEL-EXIT`, `BROKER-ASING-AKUM`, `FOREIGN-INST`, `DOM-RETAIL`, `INSIDER-AKUM`. Tag dihentikan tetap dihitung dan disimpan supaya riwayat forward tidak putus. Sejak A1 (21 Nov 2026) `KSEI-INST-AKUM`, `KSEI-RITEL-EXIT`, `KSEI-KONFIRM`, dan `KSEI-DIVERGEN` tidak dinilai sama sekali (`ruleset.VERDICT_RETIRED`), juga tidak di lampiran.

## 3. Sampel, universe, hasil

| Hal | Ketetapan |
|---|---|
| Sampel forward | Sinyal dengan `session_date ≥ 2026-11-09` yang **tertangkap (`captured_at`) sebelum 08:00 WIB hari kalender berikutnya**, dibaca dari `signal_snapshot` (bukan `signal_log`, yang bisa ditulis ulang) |
| Universe P (utama) | Nilai transaksi hari *t* ≥ Rp5 miliar (`LIQUID_VALUE_IDR`) **dan** close ≥ Rp100 **dan** `r5` ada |
| Universe S (sensitivitas) | Semua saham bertransaksi hari *t* dengan `r5` ada, `r5` di-winsorize harian pada persentil 1 dan 99 |
| Hasil utama | `r5` v2: masuk VWAP *t*+1, keluar close *t*+5, disesuaikan harga acuan IDX dan dividen. Sekunder: `r1`, `r10` |
| Pembanding **B2 (metrik keputusan)** | Rata-rata `r5` saham se-universe hari itu yang **tidak** membawa tag *i* dan punya kelas arah harga 5 sesi yang sama (naik > +2%, turun < −2%, datar). Sinyal tanpa ≥ 5 pembanding dibuang dari B2 |
| Pembanding B1, B3 | B1: seluruh universe tanpa tag *i*. B3: tertil nilai transaksi yang sama hari itu. Dilaporkan, tidak menentukan keputusan |
| Biaya (skenario) | **A** 0,4%; **B** 0,4% + 1 tick/harga; **C** = B + 2 × 0,5 × 0,03 × √(Rp100 juta / nilai transaksi). Fraksi harga: < 200 → 1; < 500 → 2; < 2.000 → 5; < 5.000 → 10; selain itu 25 |

## 4. Uji statistik

- Edge harian = rata-rata `r5` saham bertag *i* dikurangi rata-rata B2 hari itu; statistik = Σ edge / Σ n. Bootstrap blok melingkar atas **hari** (menjaga ketergantungan antar-saham dalam sehari), 2.000 ulangan, selang 95% persentil, p dua-sisi = 2 × min(P*(≤ 0), P*(≥ 0)). Benjamini-Hochberg atas 17 tag pada metrik keputusan (Universe P, B2, `r5`).
- **[DRAF] Panjang blok.** Fase 4 memakai blok 20 hari pada ±1.600 hari. Di forward hanya 60–150 hari bersinyal, dan blok 20 hanya memberi 3–7 blok. Ditetapkan: blok **5 hari** bila hari bersinyal < 120, blok **20 hari** bila ≥ 120. Blok 5/10/20 dilaporkan semuanya sebagai sensitivitas; keputusan memakai blok yang ditetapkan di sini, bukan yang paling menguntungkan. Seed: 20261111.
- Dilaporkan juga: n sinyal, n hari bersinyal, rata-rata dan median edge, kuantil 5/25/75/95, hit rate vs pembanding, autokorelasi edge harian (lag 1, 5, 10, 20), tumpang tindih keanggotaan tag antar-hari, dan edge per rezim IHSG (tren 60 sesi ±3%).

## 5. Sampel minimum dan tanggal evaluasi paling awal

- Per tag: **≥ 300 sinyal dan ≥ 60 hari bersinyal**. Di bawah itu = **Inconclusive**, tanpa pengecualian. Yang dihitung: sampel keputusan (amandemen A3 butir 2).
- 60 sesi bursa dari 2026-11-09 jatuh pada awal Februari 2027, ditambah 5 sesi sampai `r5` sinyal terakhir terselesaikan: evaluasi pertama **paling awal 15 Februari 2027** (sesi ke-65 menurut kalender bursa `tradeflow.NON_TRADING_DAYS` 2026-2027; untuk tag yang jam forward-nya diulang di amandemen A1, paling awal 1 Maret 2027). *Dikoreksi 5 Des 2026 atas izin pemilik: sebelumnya tertulis "±12 Februari 2027", hitungan kasar sebelum kalender libur 2027 ada di repo. Hanya tanggal yang dihitung ulang; aturan dan ambang tidak berubah.* Sebelum itu tidak ada klaim apa pun tentang "uji forward". Evaluasi paling awal bukan jadwal wajib; boleh lebih lambat bila sampel belum cukup.

## 6. Aturan keputusan (dari Fase 4 §5, disesuaikan untuk forward murni)

| Klasifikasi | Syarat |
|---|---|
| **Supported (forward)** | Sampel minimum terpenuhi; batas bawah selang edge B2 (blok sesuai §4) > rata-rata biaya B; q < 0,10 |
| **Promising but unproven** | Sampel terpenuhi; selang edge B2 tidak memuat 0, arah konsisten, q < 0,10; tetapi batas bawah tidak di atas biaya B. Tafsiran: seluruh selang di atas 0 (amandemen A3 butir 1) |
| **No robust evidence** | Sampel terpenuhi, tetapi syarat di atas tidak terpenuhi |
| **Inconclusive** | Sampel di bawah minimum |
| **Invalid test** | Ukuran atau data tag dinyatakan cacat (lampiran eksploratif) |

Edge negatif yang konsisten dicatat sebagai "informasi untuk menghindari", bukan strategi (jual kosong tidak diasumsikan tersedia). **"Supported (forward)" paling jauh berarti: edge bertahan setelah biaya pada data setelah 9 Nov 2026 untuk satu keluarga 17 hipotesis; bukan jaminan, bukan rekomendasi.**

## 7. Batas yang diakui di muka

- Multiple testing: proyek sudah menjalankan ≥ 39 pola, uji pola, dan uji broker pada data yang sama; koreksi FDR di sini hanya atas 17 tag.
- Riwayat broker hanya untuk saham terpilih (161–360 per sesi); tag broker mewarisi pemilihan itu.
- Asumsi bisa membeli di VWAP sehari penuh tanpa dampak pasar; kapasitas tidak dihitung.
- Sinyal tanpa transaksi di *t*+1 tidak punya hasil (simetris untuk tag dan pembanding).
- Tag V2 memulai jam forward sendiri pada 2026-11-09 (`V2_TAGS_SINCE`); riwayat sebelumnya hanya in-sample (`vg backfill-tags-v2`).

## Amandemen

### A1 — 2026-11-21: audit batch 3, `RULESET_VERSION` 2026-11-12.1 → 2026-11-21.1

**Keputusan pemilik (21 Nov 2026):** perbaikan dilakukan **di tempat** (bukan tag baru), dan tag yang aturannya berubah memulai ulang jam forward. Ini menyimpang dari aturan §1 "aturan baru = tag baru"; alasannya: perubahan menyentuh `price_chg_5d`, yang dibaca 14 tag sekaligus, sehingga tag baru berarti menggandakan lebih dari separuh keluarga, sementara catatan forward baru berumur 2 minggu dan evaluasi pertama paling awal ±12 Feb 2027. Belum ada hasil forward yang dilihat sebelum keputusan ini.

Sidik jari baru: `cc77e07df648af68ca3a2353f5ac85049282317d41182250299370318cb2921c`.

1. **Return 5/10/20 sesi disesuaikan dengan reset harga acuan IDX** (audit tahap 1 #1). `engine._components` dulu membagi harga lama dengan catatan `split:` di `corp_actions`, yang tidak menutup 136 dari 208 reset harga acuan (contoh MEGA, split 2:1 tanpa catatan pada 10 Apr 2026: `price_chg_5d` −0,50 dan MARKDOWN palsu 13–17 Apr), dan 64 catatannya ternyata private placement. Sekarang faktornya = hasil kali `prev / close kemarin` pada sesi Tier-0 yang selisihnya > `REF_JUMP` (2%), aturan yang sama dengan `outcomes2.day_factor`. Dampak ke catatan forward s.d. 20 Nov: **0 baris** (sejak 2 Nov hanya ada satu reset, PPGL 3 Nov, tanpa tag).
2. **Broker asing yang sudah tidak aktif tidak lagi diberi rentang di bounds asing** (audit tahap 2 #5). ML, DB, MS, CG (tidak pernah terlihat di ladder maupun tabel lengkap sejak data mulai 2 Jan 2023) dan CS (terakhir 10 Okt 2023) dulu dianggap bernilai [0, cut-off] di kedua sisi setiap hari, yang menambah rata-rata 1,69% nilai transaksi pada lebar interval asing 3,17%. Mulai versi ini mereka keluar dari kohort bounds sejak tanggal di `FOREIGN_DORMANT_FROM`, kecuali bila muncul di data hari itu; `side_flag` tidak berubah. In-sample: saham-hari yang lolos ambang 5% naik dari 1.585 ke 1.691.
3. **Jam forward diulang** untuk tag berikut: di bagian forward (`signal_snapshot`) tag itu hanya dihitung dari baris dengan `ruleset_version` ≥ 2026-11-21.1 (`engine.EVAL_SOURCE`). Baris lama tetap tersimpan, tidak dihapus.
   - membaca arah harga 5 sesi: `AKUM-ASING`, `DISTRIBUSI-ASING`, `MARKUP`, `MARKDOWN`, `KSEI-KONFIRM`, `KSEI-DIVERGEN`, `KSEI2-KONFIRM`, `KSEI2-DIVERGEN`, `TIKET-BESAR-AKUM`, `TIKET-KECIL-MARKUP`, `BROKER-ASING-AKUM`, `BROKER-ASING-DIST`;
   - membaca bounds asing: `BROKER2-ASING-AKUM`, `BROKER2-ASING-DIST`, `BROKER2-DOMISILI-KONFIRM`, `BROKER2-DOMISILI-DIVERGEN`, `FOREIGN-INST2`.

   Tidak terdampak: `FLOAT-ASING-PADAT`, `CROSSING-TINGGI`, `KSEI2-INST-AKUM`, `KSEI2-RITEL-EXIT`, `DOM-RETAIL2`, `AKUM-NETRAL-WASH`, `BANDAR-CANDIDATE`, `INSIDER2-AKUM`, dan tag di luar keluarga yang tidak disebut di atas. Konsekuensi: untuk 9 dari 17 tag keluarga (`AKUM-ASING`, `DISTRIBUSI-ASING`, `MARKUP`, `MARKDOWN`, `TIKET-BESAR-AKUM`, `TIKET-KECIL-MARKUP`, `BROKER2-ASING-AKUM`, `BROKER2-DOMISILI-KONFIRM`, `FOREIGN-INST2`), sampel minimum §5 (≥300 sinyal, ≥60 hari bersinyal) dihitung mulai tanggal deploy versi ini, sehingga evaluasi pertama tag-tag itu bergeser ±2 minggu.
4. **KSEI-* v1 dipensiunkan dari semua verdict** (audit tahap 1 #3): `KSEI-INST-AKUM`, `KSEI-RITEL-EXIT`, `KSEI-KONFIRM`, `KSEI-DIVERGEN` bisa membaca file bulanan KSEI sebelum file itu terbit (18,5–24,9% barisnya) dan melonjak saat saham lama disetor ke KSEI. Penggantinya, KSEI2-*, berjalan sejak 7 Nov 2026. Tag v1 tetap dihitung dan disimpan; `EVAL_SOURCE` dan `risk_eval` tidak membacanya lagi (`ruleset.VERDICT_RETIRED`).
5. **Riwayat sebelum freeze** (in-sample) akan dihitung ulang dengan aturan baru setelah deploy, dengan izin pemilik (`compute` sesi pra-freeze yang tidak menulis `signal_snapshot`, lalu `backfill-outcomes`, `backfill-outcomes2 --all`, `flag-signals`, dan snapshot riset), sehingga riwayat dan forward memakai definisi yang sama.

### A2 — 2026-12-01: pendaftaran uji ke depan level indeks (H1 asing masuk vs IHSG), di luar keluarga 17 tag

**Keputusan pemilik (1 Des 2026):** uji ke depan ini didaftarkan di sini supaya semua uji prospektif tercatat di satu tempat. **Tidak ada aturan sinyal yang berubah**: `RULESET_VERSION` dan sidik jari di atas tetap `2026-11-21.1` / `cc77e07d…921c`, jam forward 17 tag (`FREEZE_SINCE`) tidak diulang, dan tidak ada tag baru di `signal_snapshot`.

1. **Apa yang didaftarkan.** Satu hipotesis level indeks, **H1-ke-depan**: hari dengan `z(f5) >= +1` (arus asing agregat 5 sesi dinormalisasi nilai transaksi) diikuti return IHSG 5 sesi yang lebih tinggi daripada hari lain (D > 0). Definisi, kriteria, daya uji, dan batasnya ada di `PRAREGISTRASI-UJI-IHSG-H1-KEDEPAN-DRAF.md`, **beku oleh commit `ad9ce1e`**; kode hasil uji asal di `research/ihsg_flow/` (aturan induk `3614d1b`, kode `343fe92`, tahap forward `06cbccc`, `python research/ihsg_flow/run.py --stage forward`).
2. **Jam forward tersendiri:** hanya hari sinyal sejak **2026-12-01**. Keputusan hanya saat 150 hari sinyal (30 blok efektif, kira-kira 3-4 tahun); laporan antara bukan keputusan, tanpa aturan berhenti.
3. **Terpisah dari keluarga 17 tag.** Tidak masuk koreksi uji ganda (BH) keluarga itu, tidak mengubah §6 (aturan keputusan) di atas, dan hasilnya tidak dipakai untuk menilai tag mana pun. Ini satu uji dengan koreksinya sendiri.
4. **Asal hipotesis dinyatakan:** H1 dipilih dari lima hipotesis level indeks karena satu-satunya yang selamat di pengembangan 2020-2025 (D +0,48% per 5 sesi, p Holm 0,0225), sedangkan holdout 2026 tidak konklusif (31 hari sinyal, p 0,21). Seluruh 2020-2026 sudah dilihat; sampel ke depan adalah satu-satunya yang bersih. Ringkasan di `ANALISIS-IHSG-FLOW.md` dan `RINGKASAN-PENGUJIAN.md` (A5).
5. **Situs tidak berubah** dan tidak membaca hasil ini sampai ada keputusan akhir.

### A3 — 2026-12-05: tafsiran §5 dan §6 untuk skrip evaluasi (`vg forward-eval`)

**Keputusan pemilik (5 Des 2026):** dua kalimat register yang bisa dibaca lebih dari satu cara ditetapkan tafsirannya sebelum evaluasi pertama. **Tidak ada aturan sinyal, ambang, atau tanggal yang berubah**: `RULESET_VERSION` dan sidik jari tetap `2026-11-21.1` / `cc77e07d…921c`, jam forward tidak diulang. Status saat keputusan: skrip evaluasi baru dijalankan dalam mode sampel (hanya ukuran sampel; tidak ada edge B2, selang, q, atau kelas §6 yang dicetak). Situs `/track-record` memang sudah menampilkan angka forward dengan saringannya sendiri, jadi keputusan ini tidak sepenuhnya buta; kedua tafsiran dipilih dari teks §2 dan §6, bukan dari hasil.

1. **"Promising … tidak memuat 0, arah konsisten" (§6) = seluruh selang edge B2 di atas 0**: batas bawah > 0, q < 0,10, dan batas bawah tidak di atas rata-rata biaya B. Dasarnya: §2 menyebut uji ekonomi "hanya arah beli"; §6 mencatat edge negatif yang konsisten sebagai informasi, bukan strategi; dan syarat "batas bawah tidak di atas biaya B" hanya bermakna untuk selang positif. Selang seluruhnya di bawah 0 dengan q < 0,10 = **No robust evidence**, dicatat sebagai "edge negatif konsisten" (`negative_consistent`). Akibatnya tag yang namanya mengarah ke penurunan (misalnya `DISTRIBUSI-ASING`, `MARKDOWN`) paling jauh mendapat "No robust evidence, edge negatif konsisten". "Arah konsisten" **tidak** mensyaratkan tanda yang sama di uji sensitivitas: blok 5/10/20, B1, B3, dan universe S dilaporkan di samping keputusan dan tidak mengubah kelas.
2. **Sampel minimum §5 dihitung pada sampel keputusan**: sinyal forward §3 di universe P (dengan `r5`) yang mempertahankan pembanding B2 (≥ 5 pembanding). Baris tanpa `r5`, di luar universe P, atau yang dibuang karena pembanding < 5 tidak dihitung; selang dan q dihitung dari sampel yang sama. Akibatnya tag yang banyak muncul di saham tidak likuid tetap Inconclusive lebih lama (9-20 Nov: `INSIDER2-AKUM` 81 baris tertangkap → 15 sinyal keputusan, `BANDAR-CANDIDATE` 169 → 30). Saringan `/track-record` menghitung semua sinyal ber-return tanpa syarat universe P, sehingga bisa menunjukkan sampel cukup sementara evaluasi ini masih Inconclusive; saringan situs bukan verdict.
3. **Catatan teknis (bukan tafsiran):** `r5` dihitung dengan rumus `outcomes2` begitu sesi t+5 ada, sesuai hitungan §5 (60 sesi + 5 sesi). `outcomes2.backfill` sendiri menunggu t+10 karena mengisi semua horizon sekaligus; `outcomes2.py` tidak diubah. Pada saham-hari yang punya keduanya, nilainya identik (0 selisih dari 8.283, dicek 5 Des 2026).
4. Kode: `src/vg/forward_eval.py` (`classify`, `edges`, `returns_sql`); `tests/test_forward_eval.py` mencocokkan teks amandemen ini dengan perilaku skrip.
