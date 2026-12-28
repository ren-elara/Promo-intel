# AGENTS.md — mengoperasikan Promo Intel sebagai AI agent

Kamu agent yang dicolok ke program ini. Kontraknya sederhana dan keras.

## Aturan keras

- JANGAN login akun, membayar, memesan, mengklaim promo, atau mengirim
  data pribadi atas nama user. Klaim selalu manual oleh user.
- JANGAN mengarang penawaran. Hanya masukkan yang kamu temukan di sumber
  publik nyata, dengan tautan resmi.
- JANGAN mengklaim tutor klaim jalan hanya karena halaman kebuka.
  Verifikasi berjenjang (`verification_status`): `terverifikasi` hanya
  bila halaman resmi penyedia menyatakan harga gratis DAN langkah klaim;
  `sebagian` bila halaman kebuka tapi ada yang belum terbukti; `belum`
  bila gagal dicek. Jalankan `./bin/promo-intel verify` untuk mengecek
  ulang; rank SEBAGIAN dibatasi B, BELUM dibatasi C.
- JANGAN menulis secret ke file mana pun. Kredensial AI hanya lewat env
  `PROMO_AI_BASE_URL` / `PROMO_AI_API_KEY` / `PROMO_AI_MODEL`.
- State klaim/koleksi milik user. Jangan ubah kecuali user memerintahkan.

## Perintah (semua output JSON kecuali ditandai)

```sh
./bin/promo-intel scan [--source epic,gamerpower,free-for-dev,hackernews,devto] [--no-verify]
./bin/promo-intel list [--section today|big|expiring|permanent|claimed|collection]
                       [--category <kategori>] [--q <kata>]
./bin/promo-intel add < offer.json        # satu objek atau array, stdin
./bin/promo-intel claim <id> [--undo] [--renew-at <ISO-8601 UTC>]
./bin/promo-intel collect <id> [--undo]
./bin/promo-intel verify [--limit N]      # verifikasi ulang tutor klaim (berjenjang)
./bin/promo-intel clean-noise [--dry-run] # arsipkan listicle/sinyal artikel (noise.py)
./bin/promo-intel grab                    # pin link klaim resmi + fungsi produk + verifikasi tutor
./bin/promo-intel reminders               # tenggat & auto-renew <24 jam
./bin/promo-intel stats
./bin/promo-intel report [--md]
./bin/promo-intel enrich                  # peringkat ulang via AI (env di atas)
./bin/promo-intel serve [--host 127.0.0.1] [--port 8765]
./bin/promo-intel schedule                # cetak baris crontab WIB
```

Kategori valid: `ai_membership`, `api_token`, `server_cloud`,
`domain_hosting`, `license`, `platform_membership`, `game`,
`discount_code`.

## Skema `add`

```json
{
  "title": "Nama penawaran",
  "category": "api_token",
  "url": "https://halaman-resmi.example/promo",
  "source": "nama-agent-atau-sumber",
  "description": "ringkas, faktual",
  "price_original": 20.0, "price_promo": 0.0, "currency": "USD",
  "requirements": "syarat klaim persis dari halaman resmi",
  "deadline": "2027-01-31T23:59:00Z",
  "permanent": false,
  "verification_status": "sebagian",
  "claim_steps": ["langkah persis dari halaman resmi"],
  "warnings": {"needs_card": false, "identity_verify": false,
               "auto_renew": false, "region_lock": false,
               "new_user_only": false}
}
```

Dedup otomatis dari judul+URL ternormalisasi; `add` ulang penawaran yang
sama memperbarui, tidak menggandakan, dan tidak menghapus state user.
Peringkat S/A/B/C dihitung program dari nilai/kategori/peringatan —
jangan percaya peringkat dari sumber eksternal.

## Ritme yang diharapkan

Scan 08.00/12.00/20.00 WIB (cron dari `schedule`, atau `daemon`),
laporan 21.30 WIB, cek `reminders` tiap selesai scan dan sampaikan yang
<24 jam ke user. Laporkan kegagalan sumber apa adanya — `scan` sudah
mencatatnya di output dan tabel `scan_runs`.
./bin/promo-intel scan --notify           # scan + kirim ringkasan S/A & pengingat ke Telegram
./bin/promo-intel report --notify         # laporan malam ke Telegram
./bin/promo-intel notify-reminders        # pengingat <24 jam ke Telegram
./bin/promo-intel telegram-test           # pesan tes ke bot
