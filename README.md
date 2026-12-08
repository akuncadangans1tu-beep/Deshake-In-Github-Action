# video-stabilizer-actions

Stabilisasi video lewat **GitHub Actions**, tanpa self-hosted runner, tanpa GPU.
Pilih engine saat menjalankan workflow:

- **`vidstab`** — FFmpeg + libvidstab (2-pass), jalan di `ubuntu-latest`.
- **`deshaker`** — Deshaker (plugin VirtualDub), jalan di `windows-latest`.

Hasilnya MP4 (H.264 + audio asli) yang diunggah sebagai artifact, lengkap dengan
laporan parameter di Step Summary.

---

## Daftar isi

1. [Perbandingan engine](#perbandingan-engine)
2. [Cara kerja](#cara-kerja)
3. [Struktur repo](#struktur-repo)
4. [Prasyarat](#prasyarat)
5. [Quick start](#quick-start)
6. [Cara memasukkan video](#cara-memasukkan-video)
7. [Daftar input lengkap](#daftar-input-lengkap)
8. [Output & artifact](#output--artifact)
9. [Engine: vid.stab](#engine-vidstab)
10. [Engine: Deshaker](#engine-deshaker)
11. [Folder vendor/](#folder-vendor)
12. [Batasan runner, waktu, dan biaya](#batasan-runner-waktu-dan-biaya)
13. [Troubleshooting](#troubleshooting)
14. [FAQ](#faq)
15. [Kustomisasi](#kustomisasi)
16. [Keamanan](#keamanan)
17. [Status verifikasi](#status-verifikasi)
18. [Kredit & lisensi](#kredit--lisensi)

---

## Perbandingan engine

| Aspek | `vidstab` | `deshaker` |
|---|---|---|
| Runner | `ubuntu-latest` | `windows-latest` |
| Teknologi | Analisis gerak piksel (optical flow) + transformasi 2D | Motion vector block-based, 2 pass, log gerak |
| Kekuatan | Cepat, stabil, tanpa setup tambahan | Sangat kuat untuk guncangan besar, banyak opsi |
| Kelemahan | Bisa muncul border hitam / zoom adaptif | Perlu export config sekali, lebih lambat, menit Windows ×2 |
| Setup awal | Tidak ada | Isi `config/deshaker/default.pass2.txt` (5 menit, sekali) |
| Biaya (repo privat) | Menit Linux ×1 | Menit Windows ×2 |
| Cocok untuk | Pemakaian harian, klip umum | Klip yang gagal ditangani vid.stab |

**Saran:** mulai dari `vidstab`. Kalau hasilnya masih goyang atau terlalu banyak
crop, baru coba `deshaker`.

---

## Cara kerja

```
input (path repo / URL)
        │
        ▼
  fetch_source()            scripts/common.py
        │
        ▼
  normalize()               CFR, yuv420p, trim (limit_seconds), scale (max_height)
        │                   → work/source.mp4  (x264 CRF 12, veryfast)
        │                   → work/audio.m4a   (copy kalau AAC, else AAC 192k)
        ▼
  ┌─────────────────────────┬──────────────────────────────────┐
  │ vidstab (Linux)         │ deshaker (Windows)               │
  │ vidstabdetect           │ VirtualDub console + Deshaker    │
  │   → transforms.trf      │   Pass 1 → motion log            │
  │ vidstabtransform        │   Pass 2 → work/stabilized.avi   │
  │   + unsharp             │   (FFV1 → UtVideo → uncompressed)│
  │   → video-only MP4      │                                  │
  └─────────────────────────┴──────────────────────────────────┘
        │
        ▼
  encode / mux + audio asli → output/stabilized_<engine>.mp4
        │
        ▼
  report.json + Step Summary + upload artifact
```

Catatan kualitas: tahap `normalize` melakukan satu kali encode antara (CRF 12,
praktis tidak terlihat bedanya) supaya kedua engine bekerja pada sumber CFR yang
identik dan audio tidak melenceng. Ini menukar sedikit kualitas dengan kestabilan
sinkronisasi.

---

## Struktur repo

```
.
├── .github/workflows/
│   └── stabilize.yml            # satu workflow, dua job (dipilih lewat input engine)
├── scripts/
│   ├── common.py                # fetch, ffprobe, normalize, mux, encode, report
│   ├── vidstab.py               # engine vid.stab + preset light/medium/strong
│   └── deshaker.py              # driver VirtualDub headless + retry/fallback
├── config/deshaker/
│   ├── default.pass1.txt        # DEFAULT = setelan pabrik Deshaker (Pass 1)
│   ├── default.pass2.txt        # <- isi dengan string Config() hasil export-mu
│   ├── experimental.pass2.txt   # tebakan best-effort, hanya untuk percobaan
│   └── filter_name.txt          # opsional: nama filter persis dari VirtualDub
├── tools/
│   └── get-deps.ps1             # unduh VirtualDub2 + Deshaker + FFmpeg (Windows)
├── vendor/
│   └── README.md                # tempat taruh zip manual kalau download gagal
├── input/                       # opsional: klip kecil (<100 MB) di-commit ke sini
├── .gitignore
└── README.md
```

Folder `work/`, `output/`, dan `.tools/` dibuat saat runtime dan di-ignore.

---

## Prasyarat

- Repo GitHub (publik atau privat). **Tidak perlu** self-hosted runner, GPU, atau secret apa pun.
- Video sumber: file di repo, atau direct URL ke file video.
- Untuk engine Deshaker: sekali export config dari VirtualDub di PC Windows
  (lihat [Engine: Deshaker](#engine-deshaker)). Bisa juga langsung coba mode
  `allow_experimental`, tapi hasilnya belum terjamin.

---

## Quick start

### Lewat UI GitHub

1. Push repo ini ke GitHub (workflow harus ada di **default branch**, kalau tidak
   tombol *Run workflow* tidak muncul).
2. Masukkan video: commit ke `input/clip.mp4`, atau siapkan URL langsung.
3. Buka tab **Actions** → pilih **Stabilize video** → **Run workflow**.
4. Isi `engine`, `source`, dan parameter lain → **Run workflow**.
5. Setelah selesai, unduh artifact `stabilized-vidstab` / `stabilized-deshaker`
   di halaman run tersebut.

### Lewat GitHub CLI

```bash
# vid.stab, preset medium, 60 detik pertama
gh workflow run stabilize.yml \
  -f engine=vidstab -f source=input/clip.mp4 -f preset=medium

# vid.stab, full clip, resolusi asli, kualitas tinggi
gh workflow run stabilize.yml \
  -f engine=vidstab -f source=https://contoh.com/klip.mp4 \
  -f preset=strong -f limit_seconds=0 -f max_height=0 -f crf=16

# Deshaker
gh workflow run stabilize.yml \
  -f engine=deshaker -f source=input/clip.mp4 -f deshaker_profile=default

# pantau & unduh hasil
gh run watch
gh run download --name stabilized-vidstab
```

---

## Cara memasukkan video

| Cara | Batas | Catatan |
|---|---|---|
| Commit ke `input/` | 100 MB per file (GitHub hard limit) | Paling simpel untuk klip pendek |
| Asset di GitHub Release | ~2 GB per asset | Repo publik: URL-nya bisa langsung dipakai |
| URL eksternal (S3, CDN, presigned) | — | Harus **direct link ke file video**, bukan halaman HTML |
| Git LFS | Sesuai kuota plan | Bisa, tapi kuota LFS kecil di plan Free |

Yang **tidak** bisa: link halaman YouTube/Instagram/TikTok, link Google Drive
biasa, atau URL yang butuh login. Script hanya mengunduh byte mentah; kalau
respons yang didapat bukan file media, job gagal dengan pesan
`downloaded file is suspiciously small`.

Untuk repo privat, URL asset Release privat butuh token — lebih mudah commit
klipnya ke `input/` atau pakai presigned URL sementara.

---

## Daftar input lengkap

| Input | Tipe | Default | Berlaku untuk | Penjelasan |
|---|---|---|---|---|
| `engine` | choice | `vidstab` | semua | `vidstab` atau `deshaker`. Job yang tidak dipilih akan berstatus *skipped* (tidak makan menit). |
| `source` | string | `input/clip.mp4` | semua | Path relatif di repo, path absolut, atau direct http(s) URL. |
| `preset` | choice | `medium` | vidstab | `light` / `medium` / `strong`. Lihat tabel preset di bawah. |
| `deshaker_profile` | string | `default` | deshaker | Nama pasangan file `config/deshaker/<profile>.pass1.txt` + `.pass2.txt`. |
| `allow_experimental` | boolean | `false` | deshaker | Kalau `true`, pakai `experimental.pass2.txt` saat profile kosong. Hasil **belum terverifikasi**. |
| `limit_seconds` | string (angka) | `60` | semua | Potong video ke N detik. `0` = full. Audio ikut terpotong. |
| `max_height` | string (angka) | `1080` | semua | Downscale kalau tinggi sumber lebih besar. `0` = resolusi asli. Lebar menyesuaikan, selalu genap. |
| `crf` | string (angka) | `18` | semua | Kualitas x264 output. 16 = lebih bagus & besar, 23 = lebih kecil. |
| `x264_preset` | choice | `medium` | semua | Trade-off kecepatan encode vs efisiensi kompresi. `veryfast` untuk uji cepat. |

Semua input diteruskan lewat `env:` (bukan interpolasi langsung ke shell), jadi
nilai input tidak bisa menyuntikkan perintah.

---

## Output & artifact

| Engine | Nama artifact | Isi |
|---|---|---|
| vidstab | `stabilized-vidstab` | `output/stabilized_vidstab.mp4`, `output/report.json`, `work/transforms.trf` |
| deshaker | `stabilized-deshaker` | `output/stabilized_deshaker.mp4`, `output/report.json`, `work/*.jobs`, `work/*.console.txt`, `work/*.log` |

- Retention artifact: **7 hari** (ubah `retention-days` di workflow).
- `compression-level: 0` supaya MP4 tidak dikompres ulang (lebih cepat).
- `report.json` berisi parameter yang benar-benar dipakai, durasi, resolusi,
  waktu proses, ukuran output, dan sisa disk. Isi yang sama tampil di
  **Step Summary** halaman run.
- Untuk Deshaker, file `.jobs` (script VirtualDub) dan `.console.txt` (output
  VirtualDub) selalu diunggah walaupun job gagal — ini bahan debug utama.
- Video hasil **tidak** di-commit ke repo.

---

## Engine: vid.stab

Dua pass, sesuai praktik standar libvidstab:

```bash
# pass 1: analisis
ffmpeg -i source.mp4 -vf vidstabdetect=shakiness=..:accuracy=15:result=transforms.trf -f null -
# pass 2: transformasi + penajaman ringan
ffmpeg -i source.mp4 -vf vidstabtransform=input=transforms.trf:smoothing=..,unsharp=... out.mp4
```

### Preset

| Parameter | light | medium | strong |
|---|---|---|---|
| `shakiness` | 4 | 6 | 10 |
| `accuracy` | 15 | 15 | 15 |
| `stepsize` | 6 | 6 | 6 |
| `mincontrast` | 0.25 | 0.25 | 0.20 |
| `smoothing` | 10 | 30 | 60 |
| `optzoom` | 1 (statis) | 1 (statis) | 2 (adaptif) |
| `zoomspeed` | 0.25 | 0.25 | 0.50 |
| `crop` | black | black | black |
| `interpol` | bicubic | bicubic | bicubic |
| `unsharp` | 5:5:0.4:3:3:0.2 | 5:5:0.6:3:3:0.3 | 5:5:0.8:3:3:0.4 |

Arti singkat:
- **shakiness**: seberapa agresif mendeteksi guncangan. Naikkan untuk klip sangat goyang.
- **smoothing**: jumlah frame untuk penghalusan gerak (`2×smoothing+1`). Makin besar
  makin "mulus" tapi gerakan sengaja (panning) bisa ikut tertahan.
- **optzoom**: 1 = zoom statis optimal, 2 = zoom adaptif (border hitam hilang, tapi
  skala bisa berubah-ubah).
- **crop=black**: area kosong diisi hitam. Ganti ke `keep` di `scripts/vidstab.py`
  kalau ingin mengisi dari frame tetangga.

Override cepat tanpa edit file: `scripts/vidstab.py` menerima `--shakiness`,
`--smoothing`, dan `--optzoom`.

---

## Engine: Deshaker

Deshaker adalah filter VirtualDub (Windows), jadi job-nya di `windows-latest` dan
dijalankan headless lewat `vdub64.exe /s script.jobs` (Sylia script).

Alur:
1. `work/source.mp4` dibuka VirtualDub. Kalau ditolak, otomatis dibuat
   `work/source.avi` (FFV1) dan diulang.
2. Nama filter dicari otomatis dari daftar kandidat + `filter_name.txt`.
3. **Pass 1** dijalankan sebagai *null video pass* → menghasilkan log gerak.
   Kalau tidak ada file `.log` baru, dianggap gagal dan coba kandidat berikutnya.
4. **Pass 2** membaca log itu → `work/stabilized.avi`. Kompresi dicoba berurutan:
   FFV1 → UtVideo YUV420 → uncompressed (yang terakhir dilewati kalau disk tidak cukup).
5. FFmpeg meng-encode AVI ke MP4 dan menggabungkan audio asli.

### Setup sekali (wajib untuk hasil yang benar)

String `Config("...")` Deshaker adalah daftar angka internal yang bergantung versi
plugin, jadi repo ini **tidak menebaknya**.

1. Di PC Windows: pasang VirtualDub2, taruh `Deshaker.vdf` di `plugins64`
   (atau `plugins32` untuk versi 32-bit).
2. Buka klip apa saja → **Video → Filters → Add → deshaker**.
3. Pilih **Pass 2**, atur setting sesuai selera → OK.
4. **File → Save processing settings...** → simpan `my.vdscript`.
5. Buka file itu, cari baris:
   ```
   VirtualDub.video.filters.instance[0].Config("16 1 30 1 ...");
   ```
   Salin **isi di dalam kutip** ke `config/deshaker/default.pass2.txt`
   (satu baris, tanpa kutip). Commit.
6. Kalau nama filter di daftar VirtualDub-mu berbeda dari kandidat bawaan,
   tulis nama persisnya di baris pertama `config/deshaker/filter_name.txt`.

Aturan penting:
- Setting **log file** di Pass 1 dan Pass 2 harus sama, kalau tidak Pass 2 tidak
  menemukan data gerak.
- Pass 1 bawaan pakai `DEFAULT` (setelan pabrik = Pass 1). Kalau ingin Pass 1
  kustom, export juga dan taruh di `default.pass1.txt`.
- Jangan pakai hasil mode `allow_experimental` untuk output final — string itu
  bisa diterima tapi ternyata bukan konfigurasi Pass 2.

### Membuat profile lain

Salin pasangan file dengan nama baru, lalu pilih lewat input `deshaker_profile`:

```
config/deshaker/halus.pass1.txt
config/deshaker/halus.pass2.txt
```

---

## Folder vendor/

Kalau download otomatis gagal (URL berubah, situs mati, diblokir jaringan runner),
taruh zip manual di `vendor/` lalu commit:

| File | Sumber | Syarat nama |
|---|---|---|
| `VirtualDub2.zip` | https://sourceforge.net/projects/virtualdub2/ | mengandung `virtualdub` |
| `Deshaker.zip` | http://www.guthspot.se/video/deshaker.htm | mengandung `deshaker` |

`tools/get-deps.ps1` mencoba berurutan: cache → zip di `vendor/` → GitHub release
API → SourceForge `latest/download` → scrape halaman resmi Deshaker.Kalau semua
gagal, job berhenti dengan pesan yang menyebutkan `vendor/`.

Lisensi: VirtualDub GPLv2 (boleh didistribusikan). Deshaker freeware — cek
readme-nya sebelum me-redistribusi di repo publik. Kalau ragu, pakai repo privat
atau jadikan zip sebagai asset Release privat.

---

## Batasan runner, waktu, dan biaya

| Hal | Nilai |
|---|---|
| GPU | Tidak ada. Semua proses CPU. |
| CPU/RAM runner standar | ~2–4 vCPU, 8–16 GB RAM |
| Disk | Anggap ~14 GB aman untuk perhitungan |
| Batas waktu job | 6 jam (workflow ini di-set 330 menit) |
| Repo publik | Menit runner standar gratis |
| Repo privat Free | 2.000 menit/bulan; Linux ×1, **Windows ×2** |
| Cache | 10 GB per repo, entri tak dipakai 7 hari dihapus |
| Artifact storage (privat, Free) | 500 MB, dipakai bersama Packages |

Perkiraan kasar (1080p, 60 detik, runner standar — sangat bergantung isi video):

| Engine | Perkiraan total |
|---|---|
| vidstab preset medium | ~3–8 menit |
| vidstab preset strong | ~5–12 menit |
| deshaker | ~8–25 menit |

Tips menekan waktu/biaya: pakai `limit_seconds` dan `max_height` saat uji coba,
`x264_preset=veryfast` untuk iterasi, dan `crf` lebih tinggi untuk file kecil.
Klip 4K full durasi berisiko habis disk atau melewati batas 6 jam.

**Kebijakan:** gunakan Actions untuk otomasi yang terkait repo ini, bukan sebagai
layanan compute gratis untuk workload yang tidak berhubungan.

---

## Troubleshooting

| Gejala | Sebab | Solusi |
|---|---|---|
| Tombol *Run workflow* tidak ada | Workflow belum di default branch | Merge ke `main` |
| `input not found` | Path salah / file tidak ter-commit | Cek ejaan path, atau pakai direct URL |
| `downloaded file is suspiciously small` | URL bukan file media (halaman HTML, redirect login) | Pakai direct link / presigned URL |
| `This FFmpeg build has no libvidstab` | FFmpeg distro tanpa libvidstab | Workflow otomatis ambil static build BtbN; kalau tetap gagal, lihat step "Verify filters" |
| `Could not download VirtualDub/Deshaker` | URL mati / diblokir | Taruh zip di `vendor/` |
| `Bitness mismatch` | Plugin 32-bit dipasangkan ke VirtualDub 64-bit | Sediakan `.vdf` yang sesuai, atau pakai VirtualDub 32-bit |
| `filter name rejected: ...` | Nama filter beda versi | Tulis nama persis di `config/deshaker/filter_name.txt` |
| `Deshaker PASS 1 failed` | Nama filter salah, atau config bukan Pass 1 | Biarkan `default.pass1.txt` berisi `DEFAULT`; baca `work/pass1.console.txt` |
| `Deshaker PASS 2 failed` | `default.pass2.txt` kosong / string salah | Export config dari VirtualDub (langkah di atas) |
| Hasil Deshaker tidak terstabilisasi | Config yang dipakai sebenarnya Pass 1 | Jangan pakai mode experimental; pakai export sendiri |
| `skip uncompressed: needs ~X GB` | Disk tidak cukup untuk AVI mentah | Turunkan `limit_seconds` / `max_height`, atau pastikan FFV1 tersedia |
| Job mati di ~330 menit | Klip terlalu panjang/berat | Potong klip, turunkan resolusi, pakai preset encode cepat |
| Artifact kosong / tidak ada | Job gagal sebelum encode | Unduh artifact log (`*.console.txt`, `*.jobs`) dan baca errornya |
| Audio hilang | Sumber memang tanpa track audio | Normal; `report.json` menampilkan `audio: none` |
| Audio tidak sinkron | Sumber VFR parah | Normalize sudah memaksa CFR; kalau masih melenceng, coba engine lain atau preprocess manual |
| `git push` ditolak (>100 MB) | Klip terlalu besar untuk git | Pakai Release asset / URL eksternal |
| Kuota artifact penuh | Artifact menumpuk | Hapus artifact lama; usage dihitung ulang tiap 6–12 jam |

---

## FAQ

**Kenapa tidak ada engine GaVS / metode deep learning?**
GaVS (SIGGRAPH 2025) butuh CUDA, `xformers`, dan extension Gaussian rasterizer yang
tidak punya jalur CPU. Runner GitHub-hosted standar tidak punya GPU, sedangkan GPU
larger runner berbayar dan butuh plan Team/Enterprise. Jadi tidak dimasukkan.

**Bisa self-hosted?**
Bisa, tinggal ganti `runs-on`. Tapi seluruh desain ini sengaja untuk GitHub-hosted.

**Bisa jalan otomatis tiap hari?**
Sekarang hanya `workflow_dispatch`. Bisa ditambah trigger `schedule` (pakai nilai
default input) atau dipanggil lewat API/`gh workflow run` dari sistem lain.

**Bisa banyak klip sekaligus?**
Belum. Bisa ditambahkan job `strategy.matrix` per klip — tiap klip jadi satu job paralel.

**Audio dipertahankan?**
Ya. Audio dipisah saat normalize lalu di-mux kembali (`-c:a copy`). Kalau codec
sumber bukan AAC, di-encode ulang ke AAC 192k.

**Apakah video saya disimpan di repo?**
Tidak. Semua hasil hanya jadi artifact (7 hari). Folder kerja di-ignore git.

**Ada watermark?**
Tidak ada.

**Bisa output selain MP4?**
Bisa, ubah ekstensi `--out` dan parameter encode di `scripts/common.py`.

**Berapa lama hasilnya bisa diambil?**
Artifact aktif 7 hari sejak run selesai. Unduh sebelum kedaluwarsa.

---

## Kustomisasi

| Ingin | Ubah |
|---|---|
| Preset vid.stab baru | Dict `PRESETS` di `scripts/vidstab.py`, lalu tambahkan ke `options` input `preset` |
| Border diisi, bukan hitam | `crop="keep"` di preset |
| Profil Deshaker tambahan | Duplikat `config/deshaker/default.pass*.txt` dengan nama baru |
| Kualitas output | Input `crf` dan `x264_preset` |
| Durasi artifact | `retention-days` di `stabilize.yml` |
| Batas waktu job | `timeout-minutes` di `stabilize.yml` |
| Sumber FFmpeg lain | Step "Install FFmpeg" (Linux) / `tools/get-deps.ps1` (Windows) |

---

## Keamanan

- Semua input workflow diteruskan lewat `env:`, tidak diinterpolasi ke dalam
  perintah shell → aman dari script injection.
- `permissions: contents: read` saja; tidak ada akses tulis ke repo.
- `workflow_dispatch` hanya bisa dijalankan oleh orang dengan akses write ke repo.
- Jangan menjalankan URL dari pihak tak dipercaya: file media diproses oleh
  FFmpeg/VirtualDub di runner.
- Tidak ada secret yang perlu dibuat. `GITHUB_TOKEN` bawaan hanya dipakai untuk
  membaca daftar release saat mencari VirtualDub.

---

## Status verifikasi

| Bagian | Status |
|---|---|
| vid.stab (detect → transform → mux) | Deterministik, langsung jalan |
| Deshaker: nama filter, bitness, fallback MP4→AVI, kompresi output | Otomatis + retry |
| Deshaker: string `Config()` Pass 2 | **Perlu export sekali dari VirtualDub-mu** |
| URL unduhan VirtualDub2 / Deshaker | Multi-kandidat + fallback `vendor/` |

Kalau Pass 2 gagal, job berhenti dengan instruksi eksplisit, bukan menghasilkan
video yang diam-diam tidak terstabilisasi.

---

## Kredit & lisensi

- [FFmpeg](https://ffmpeg.org/) — LGPL/GPL sesuai build.
- [vid.stab](https://github.com/georgmartius/vid.stab) — GPLv2.
- [VirtualDub](https://sourceforge.net/projects/virtualdub/) / [VirtualDub2](https://sourceforge.net/projects/virtualdub2/) — GPLv2.
- [Deshaker](http://www.guthspot.se/video/deshaker.htm) oleh Gunnar Thalin — freeware.
- Static FFmpeg build: [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds).

Kode di repo ini (workflow + script Python/PowerShell) bebas kamu pakai dan ubah.
Binary pihak ketiga yang diunduh saat runtime tetap mengikuti lisensi masing-masing.
