# Catatan Harian — Perapihan Skill Vektor Gauss

- **Tanggal:** 2026-11-16
- **Pemilik:** kris
- **Lokasi file:** `deploy/hermes/skills/vektor-gauss/`, `~/.hermes/skills/`, `deploy/hermes/skills/`
- **Tujuan:** perapian/pembersihan 5 skill vektor-gauss
- **Alur:** A terminogi -> B cross-ref -> C frontmatter/struktur -> D source unity -> E verifikasi

## Hasil perapian

### A. Terminologi & gaya
- `vg-analisa-saham` baris 20: `"satu per satu"` -> `"satu per langkah"`
- `vg-kuota-feed`: `"belum dijawab"` sudah disatukan (tidak ada campur `"belum terjawab"`) — dari langkah sebelumnya.

### B. Audit cross-reference
- Yang dikutip: `vg-analisa-saham`, `vg-cek-eod`, `vg-evaluasi-pola`, `vg-kuota-feed` -> semua tersedia di `~/.hermes/skills`.
- `vg-ops`, `idx-edge`, `status` -> alat/system, bukan skill.
- Tabel `"which skill to use"` di `vg-project` mencakup tepat 4 sub-skill. Bersih.

### C. Frontmatter & struktur
- **KORUPSI krusial baris 33 `vg-project`:** berisi literal `\n\n` (backslash-n + backslash-n) yang menyisipkan dua poin bolos `"7. Proposal, then consent, then edit."` & `"8. Fix in place."` yang bukan bagian skill asli. Diperbaiki menjadi teks asli yang bersih. Frontmatter 5 skill konsisten (`name, description, version, author, license, platforms, metadata.hermes.tags`).
- `vg-cek-eod` & `vg-evaluasi-pola`: tidak diubah (sudah rapi).

### D. Source unity
- Installasi `~/.hermes/skills/` = repo source `deploy/hermes/skills/vektor-gauss/` + 3 edit yang disetujui.
- Drift = sengaja (opsimalisasi/cleanup), bukan kesalahan.

### E. Verifikasi
- `hermes skills list`: vg-* 5 simpan `local/enabled`; total `enabled` 47.
- Skills dir bukan repo git; hanya file biasa (tidak ada git hash).
- Baris 33 `vg-project` setelah perbaikan: teks asli + `Langkah tiap turn` tetap utuh.

## Keputusan
- `vg-cek-eod` & `vg-evaluasi-pola` dialihkan (sudah rapi, tidak dirapikan ulang).
- Biaya per alat `idx-edge` tidak ditabulasikan secara statis. Kontraktual:
  `laporan_keuangan(report_type=all) = 3`, `daftar harga = 1/kode`.
  Aturan: catat `_meta.biaya_kuota` setiap pemakaian; alat belum tercatat -> `"belum dijawab"`.

## Status
DONE: A, B, C, D, E. Disimpan this entry untuk konteks model berikutnya.
Prosedur terstruktur: lihat skill `vg-perapihan-skills` (opsional).
