---
name: vg-perapihan-skills
description: "Prosedur perapian skill vektor-gauss: A terminologi, B cross-reference, C frontmatter/struktur, D source unity, E verifikasi."
version: 1.0.0
author: vektor-gauss
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [vektor-gauss, skills, perapihan, housekeeping]
---

# vg-perapihan-skills

Gunakan saat pemilik minta perapian/pembersihan skill vektor-gauss.
Alur WAJIB: A -> B -> C -> D -> E. Jangan membalik urutan.

## A. Terminologi & gaya
- Satukan istilah: `pemilik` (bukan owner), `belum dijawab` (bukan belum terjawab/ belum dijawab).
- Satukan frasa langkah: `satu per langkah` (bukan `satu per kali`).

## B. Audit cross-reference
- Cari `skill `X`` dan `vg-*`/`idx-edge`/`vg-ops` di semua skill yang dimaksud.
- Pastikan setiap yang dikutip TERSEDIA di `~/.hermes/skills`.

## C. Frontmatter & struktur
- Semua skill wajib: `name`, `description`, `version`, `author`, `license`, `platforms`, `metadata.hermes.tags`.
- Jangan ada `TODO`, `FIXME`, `UPDATE:`, atau catatan berulang di bawah yang sama.
- Rawbetkan baris rusak (mis. `\n\n` literal/backslash-n yang camur, bukan line break).

## D. Source unity
- Instalasi `~/.hermes/skills/` = repo source (`deploy/hermes/skills/`) + edit yang disetujui.
- Drift karena cleanup/opsional bukan galat.

## E. Verifikasi
- `hermes skills list`: skill vg-* tetap `local/enabled`, 0 error.
- Baca ulang file terakhir; frontmatter sampai baris terakhir utuh.
- Catat setiap langkah di `catatan-perapihan-YYYYMMDD.md` (catatan harian).
