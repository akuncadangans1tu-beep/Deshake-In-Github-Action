# vendor/

Fallback kalau download otomatis gagal (URL berubah / situs mati / diblokir).
Taruh zip di sini lalu commit:

- `VirtualDub2.zip` — dari https://sourceforge.net/projects/virtualdub2/
  (atau build GitHub shekh/VirtualDub2). Nama file harus mengandung "virtualdub".
- `Deshaker.zip` — dari http://www.guthspot.se/video/deshaker.htm
  Nama file harus mengandung "deshaker". Ambil versi yang bitness-nya cocok
  (64-bit lebih cepat; kalau hanya ada 32-bit, script otomatis pakai VirtualDub 32-bit).

Catatan lisensi: VirtualDub GPLv2 (boleh didistribusikan). Deshaker freeware —
cek readme-nya sebelum me-redistribusi di repo publik. Kalau ragu: pakai repo privat,
atau jadikan zip sebagai asset di Release repo privatmu dan unduh pakai GITHUB_TOKEN.
