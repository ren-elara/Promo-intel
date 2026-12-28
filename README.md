# Promo Intel

Program otomatisasi **intelijen promo gratis** pribadi: memindai sumber
publik 3× sehari, mengumpulkan penawaran gratis/diskon ke situs kartu
mobile-first, memberi peringkat S/A/B/C, mengingatkan sebelum tenggat dan
sebelum perpanjangan otomatis menagih. Bisa dicolok AI agent lewat CLI JSON
dan endpoint AI OpenAI-compatible; tanpa AI pun jalan penuh (deterministik).

Python 3.11+ **stdlib saja** — tidak ada dependency, tidak perlu install.

## Izin terkunci (hard rule)

Program ini **tidak pernah**: login ke akun mana pun, membayar/memesan,
mengirim data pribadi, atau memakai jalan pintas tidak resmi. Ia hanya
membaca halaman publik dan menyimpan hasilnya lokal. Klaim selalu manual
oleh kamu lewat tautan resmi di kartu.

## Verifikasi tutor klaim (berjenjang, jujur)

Halaman yang sekadar kebuka **bukan** bukti tutor klaim jalan. Tiap
penawaran dicek ke halaman klaimnya sendiri (redirect diikuti sampai
halaman penyedia), lalu digrade:

- **TERVERIFIKASI** — host resmi penyedia (bukan agregator/artikel),
  harga gratis/$0 dinyatakan di halaman itu, dan langkah klaim
  dinyatakan di halaman itu. Langkah + syarat yang terdeteksi dari teks
  resmi (kartu/identitas/auto-renew/region/pengguna baru) disimpan dan
  ditampilkan di kartu + Telegram. Pengecualian: Epic, API resmi Epic
  sendiri menyatakan diskon 100% + tenggat promo.
- **SEBAGIAN** — halaman kebuka, tapi host resmi / harga gratis /
  langkah klaim ada yang belum terbukti.
- **BELUM TERVERIFIKASI** — halaman gagal dicek.

Rank dibatasi bukti: SEBAGIAN maksimal B, BELUM maksimal C — nilai besar
saja tidak bisa menaikkan penawaran yang tutornya belum terverifikasi.
Verifikasi ulang kapan pun: `./bin/promo-intel verify`. Noise (listicle
"5 tools/AI/service", sinyal HN/dev.to tanpa penawaran konkret) ditolak
filter `promo_intel/noise.py` saat scan; yang sudah masuk diarsipkan
`./bin/promo-intel clean-noise`. `./bin/promo-intel grab` mem-pin link
klaim resmi + deskripsi fungsi produk lalu memverifikasi tutor klaim ke
halaman resmi — langkah tidak pernah dikarang, halaman gagal dicek
(mis. DNS fake-IP) dicatat sebagai evidence dan rank dibatasi C.

## Cepat mulai

```sh
cd promo-intel
./bin/promo-intel scan          # scan pertama, isi data nyata
./bin/promo-intel serve         # buka http://127.0.0.1:8765 (localhost saja;
                                # bind publik wajib PROMO_INTEL_TOKEN + header X-Promo-Token)
./bin/promo-intel report --md   # laporan harian
./bin/promo-intel schedule      # baris crontab 08.00/12.00/20.00 WIB
./bin/promo-intel daemon        # alternatif cron: jalan foreground
```

## Yang dipindai

8 kategori: membership AI gratis · API & token gratis · server/cloud PC
gratis · domain & hosting gratis · lisensi permanen software resmi ·
membership platform gratis terbatas · game gratis Steam/Epic · diskon
tersembunyi & kode redeem.

Sumber bawaan (semua publik, tanpa login): Epic Games free games API,
GamerPower giveaways, daftar free-for-dev di GitHub, Hacker News (Algolia),
dev.to. Sumber yang gagal dicatat apa adanya di tabel `scan_runs` — program
tidak mengarang penawaran pengganti.

Situs punya 6 bagian: tambahan hari ini, penawaran besar (S/A), segera
kedaluwarsa (<72 jam), gratis permanen, sudah diklaim, koleksi saya.
Cari + filter kategori, tombol Klaim resmi / Koleksi / Tandai klaim
(state tersimpan di SQLite lokal, tidak hilang saat rescan).

Tiap kartu: judul, kategori, harga asli → promo, syarat klaim, countdown
tenggat, tautan resmi, peringkat + alasan, update terakhir, dan 5 label
peringatan bila relevan: perlu kartu, verifikasi identitas, perpanjangan
otomatis, wilayah tertentu, khusus pengguna baru.

Peringkat: **S** = membership bernilai tinggi / lisensi permanen / server
gratis (atau hemat ≥$100 permanen), **A** ≥$30, **B** ≥$10 atau gratis
permanen, **C** sisanya. Label kartu/auto-renew/verifikasi identitas
menurunkan peringkat satu tingkat.

Pengingat (`./bin/promo-intel reminders`): tenggat <24 jam yang belum
diklaim, dan batalkan auto-renew <24 jam sebelum tanggal perpanjangan
(simpan tanggalnya saat menandai klaim: `claim <id> --renew-at 2027-01-15T00:00:00Z`).
Yang kedaluwarsa diarsip otomatis tiap scan.

## Colok AI agent

Dua jalur, dua-duanya terdokumentasi di `AGENTS.md`:

1. **CLI JSON** — agent lain menjalankan subcommand dan membaca JSON:
   `scan`, `list [--section|--category|--q]`, `add` (JSON via stdin),
   `claim`, `collect`, `reminders`, `stats`, `report`, `verify`. Agent bisa
   menyumbang penawaran temuannya sendiri lewat `add`.
2. **Endpoint AI OpenAI-compatible** untuk klasifikasi/peringkat ulang:
   set env (jangan hardcode secret di kode/config):

   ```sh
   export PROMO_AI_BASE_URL="https://api.example.com/v1"
   export PROMO_AI_API_KEY="…"          # dari secure storage, bukan chat
   export PROMO_AI_MODEL="nama-model"
   ./bin/promo-intel enrich
   ```

   Hanya field publik penawaran yang dikirim ke model, tidak ada data
   pribadi. Gagal AI = peringkat deterministik tetap berlaku.

## Struktur

```
promo_intel/  models · rank · store (SQLite) · scanner · verify · sources/ · ai
              report · server (stdlib http) · cli
web/          index.html · style.css · app.js   (tanpa framework)
tests/        unittest logika inti: dedup, peringkat, kedaluwarsa, state
data/         promo-intel.db (runtime, tidak ikut zip rilis)
bin/          promo-intel (launcher)
```

Test: `python3 -m unittest discover -s tests -v`
DB alternatif: `--db path` atau env `PROMO_INTEL_DB`.

## Desain

Anti-slop: tanpa gradient/neon/glassmorphism/emoji UI/metrik palsu.
Ramp netral 3 tingkat + hairline 1px, satu aksen interaktif, warna hanya
semantik (peringkat S/A/B/C + label peringatan), harga & countdown
tabular-nums/monospace, target sentuh ≥44px, dark mode mengikuti sistem.

## Telegram

Notifikasi dikirim lewat bot Telegram user melalui connector Muse
`custom.telegram-bot` (token tidak pernah disimpan di codebase ini).
Chat ID non-secret disimpan di `data/telegram.json` atau env
`PROMO_TELEGRAM_CHAT_ID`. Jadwal Muse cron: scan 08.00/12.00/20.00 WIB
(`scan --notify`), laporan malam 21.30 WIB (`report --notify` +
`notify-reminders`), server dihidupkan ulang oleh job yang sama bila mati.

Menu pencet (Home Hub): kirim `/start` atau `/menu` ke bot. Home
menampilkan ringkasan S/A, baru 24j, berakhir <24j, scan berikut, dengan
tombol [S/A], [Baru 24j][Segera Habis], [Kategori][Pengingat], [Sistem].
Kategori grid 2x4 + Pause per kategori; daftar maks 5/hal + picker angka
+ pagination; detail promo berisi fungsi, tutor resmi, CTA halaman klaim,
Ingatkan/Pause/Expired. Panel Sistem: Statistik, Scan sekarang
(cooldown 15 menit), Silent/Mode Pantau (notifikasi ditahan, menu tetap
jalan). Preferensi menu di `data/menu-prefs.json`. Pencet tombol mengedit
pesan yang sama. Poller-nya proses terpisah dari daemon scan:

```sh
./bin/promo-intel telegram-menu              # foreground long-poll
./bin/promo-intel telegram-menu --send-menu  # kirim menu sekali, lalu poll
nohup ./bin/promo-intel telegram-menu >> data/telegram-menu.log 2>&1 &
```

Hanya chat ID terkonfigurasi yang dilayani. Offset update persisten di
`data/telegram-offset.json`. VM restart membunuh poller — nyalakan lagi
dengan perintah nohup di atas.

Latency tap: answerCallbackQuery + editMessageText jalan paralel dalam
satu proses helper (`answer-edit`), teks+markup menu/kategori di-cache
di memori poller (invalidasi otomatis bila file DB berubah karena
scan/grab, dan sesudah scan dari menu), cache di-prewarm saat poller
start, poller mencoba `nice -5` bila diizinkan. Log poller mencatat
durasi ms per update.
