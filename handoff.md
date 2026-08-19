# Handoff — Project: Google Auto-Login (Banyak Akun)

> **Tujuan dokumen ini:** agar AI agent (atau siapa pun) yang melanjutkan proyek ini langsung paham — apa tujuannya, bagaimana arsitekturnya, keputusan teknis penting **beserta alasan & temuan empiris**, cara pakai, keterbatasan, dan riwayat perubahan.
>
> **ATURAN PENTING:** Setiap kali ada perubahan besar pada proyek ini (fitur baru, perombakan alur, perubahan dependensi, temuan baru tentang perilaku Google), **WAJIB perbarui file ini** (terutama bagian 4, 6, 9, dan 10).

---

## 1. Ringkasan Proyek

Skrip Python untuk **otomatis login ke banyak akun Google secara berurutan**. User memasukkan akun dengan format `email|password` (dipisah tanda `|`), lalu skrip:

1. Membuka satu **window Chrome incognito ASLI** per akun (bertema gelap + badge "Inkognito"),
2. Mengisi email → klik "Berikutnya" → isi password → klik "Berikutnya" secara otomatis (dengan delay acak ala manusia),
3. Mendeteksi hasil login (sukses / email tidak dikenal / password salah / butuh verifikasi manual),
4. Membiarkan window tetap terbuka setelah selesai agar user bisa lanjut memakai akunnya,
5. Mencatat hasil tiap akun ke `log.txt` dengan timestamp.

Stack: **Python 3.13 + Playwright 1.61** (Playwright hanya dipakai sebagai *driver CDP*; browser diluncurkan langsung lewat subprocess — lihat bagian 4.1).

---

## 2. Struktur File

| File | Peran |
|---|---|
| `login_google.py` | Skrip utama (satu-satunya kode). |
| `akun.txt` | Tempat menaruh daftar akun: satu baris = `email\|password`; baris `#`/kosong diabaikan. **Sudah di-gitignore** (berisi kredensial). |
| `akun.txt.example` | Contoh format akun.txt. |
| `README.md` | Panduan instalasi & penggunaan untuk user. |
| `.gitignore` | Mengabaikan `akun.txt`, `log.txt`, `venv/`, `__pycache__/`. |
| `handoff.md` | Dokumen ini. |
| `.freebuff/` | Data internal aplikasi Freebuff — jangan disentuh. |

---

## 3. Cara Kerja Skrip (Alur)

```
pilih_sumber()
 ├─ [1] baca_manual(): user mengetik email|password per baris, baris kosong = selesai
 └─ [2] baca_dari_file(): baca akun.txt (split("|", 1) → password boleh mengandung "|")

→ tampilkan daftar akun, konfirmasi (y/n)

untuk tiap akun (BERURUTAN):
    buka_chrome_incognito()          # subprocess chrome.exe --incognito ... port acak
    connect_over_cdp("http://127.0.0.1:<port>")
    login_akun(page, email, password):
        1. goto https://accounts.google.com
        2. isi #identifierId  → klik #identifierNext
        3. tunggu: field password visible ATAU [role="alert"] (error) ATAU challenge
        4. isi input[type="password"] (visible) → klik #passwordNext
        5. tunggu_hasil_login(): polling cek_status() s/d 90 detik
    jeda acak 3–7 detik antar akun

setelah semua selesai:
    "Tekan ENTER untuk menutup semua window" → lalu matikan_chrome() tiap proses
```

Status yang mungkin dari `cek_status()`: `sukses`, `salah` (password salah), `email-tidak-dikenal`, `challenge` (CAPTCHA/2FA/verifikasi perangkat), `error` (alert lain), `pending` (belum ada keputusan).

---

## 4. Keputusan Teknis & Temuan Penting (BACA DULU)

### 4.1 Mengapa window-nya "incognito ASLI" via subprocess + CDP?

Ini temuan paling penting di proyek ini (hasil uji empiris langsung di mesin, bukan asumsi):

- **`browser.new_context()` Playwright = TERISOLASI tapi BUKAN incognito visual.** Cookie memang tidak saling berbagi, tapi window tampil normal (terang, tanpa badge "Inkognito"). Bukti: screenshot `chrome://newtab`, rata-rata RGB = **putih (255,255,255)**.
- **Flag `--incognito` tidak berfungsi bila Chrome diluncurkan via `p.chromium.launch()` / `launch_persistent_context()`.** Command line memuat `--incognito`, tapi window tetap dibuat di profile `Default` (bukan `Incognito Profile`).
- **Solusi yang berhasil:** luncurkan `chrome.exe` sendiri lewat `subprocess.Popen` dengan `--incognito`, lalu Playwright menyambung via `p.chromium.connect_over_cdp()`. Bukti: NTP rata-rata RGB = **gelap (64,64,65)** dan `Target.getTargets` menunjukkan `browserContextId` **non-empty** (penanda context incognito sejati di level CDP).
- **Bonus anti-deteksi:** karena Chrome diluncurkan di luar mode automation (tanpa `--test-type=webdriver`/`--enable-automation`), jejak otomasinya lebih kecil → risiko deteksi bot lebih rendah.

**JANGAN kembali ke `browser.new_context()` untuk memenuhi permintaan "incognito" user.**

Detail flag launch (lihat `buka_chrome_incognito()`):
`--incognito`, `--user-data-dir=<folder temp unik per akun>`, `--remote-debugging-port=0` (port acak!), `--no-first-run`, `--no-default-browser-check`, `--disable-search-engine-choice-screen`, `--disable-blink-features=AutomationControlled`, `--start-maximized`, `about:blank`.

### 4.2 Google merombak UI login (valid per Agustus 2026)

Selector lama sudah TIDAK berlaku — ini sudah diverifikasi langsung:

- Input email: `input#identifierId` dengan `type="text"` (bukan lagi `input[type="email"]`).
- Tombol: `#identifierNext` dan `#passwordNext` — masih ada.
- `input[type="password"]` dengan `name="hiddenPassword"` SELALU ada di halaman tapi **tersembunyi** — jangan salah isi. Selector `input[type="password"]` + `is_visible()` sudah benar menangkap field password asli.
- Elemen error **tidak lagi** memakai id `#identifierError` / `#passwordError`. Sekarang dirender sebagai `[role="alert"]` dengan teks. Deteksi berbasis teks (EN + ID) di `cek_status()`.
- Halaman password normal ber-URL `.../v3/signin/challenge/password` — **jangan dianggap challenge**. Challenge = URL mengandung `recaptcha` / `approval` / `recovery`, atau `challenge/...` kecuali `challenge/password` dan `challenge/ipp`.

### 4.3 Google menampilkan CAPTCHA di langkah email

Saat diuji dengan email yang tidak dikenal, Google **terkadang** langsung menampilkan CAPTCHA (`.../signin/challenge/recaptcha`) di langkah email, dan **terkadang** menampilkan "Couldn't find this account". Keduanya sudah ditangani:

- CAPTCHA → `challenge` → skrip memberi tahu user, menunggu selesai manual (maks 5 menit) lewat `tunggu_verifikasi()` — yang juga memantau hasil akhir (sukses/error) setelah verifikasi selesai.
- "Couldn't find this account" → `[role="alert"]` → `email-tidak-dikenal` → log `GAGAL: email tidak dikenal`.

### 4.4 Auto-klik tombol konfirmasi pada layar verifikasi ringan (v2.3)

Dari run asli user (akun `erinkelley53@lamadah.com`): setelah skrip mengisi password, muncul layar verifikasi yang mengharuskan user **klik manual**. Solusi yang diimplementasikan:

- **`coba_konfirmasi_otomatis(page)`** — dipanggil di dalam loop `tunggu_hasil_login()` dan `tunggu_verifikasi()`. Mengklik tombol yang teksnya cocok persis dengan whitelist `TOMBOL_AMAN` (EN+ID: continue, next, lanjut, berikutnya, i understand, saya mengerti, confirm, konfirmasi, agree, setuju, accept, terima, got it, ok, oke, yes, ya, done, selesai).
- **Pengaman:** TIDAK mengklik jika (a) ada iframe CAPTCHA (`recaptcha`/`hcaptcha`), (b) ada input kode/telepon terlihat (`type=tel`, `type=number`, `one-time-code`, `name*=code/otp/pin`), (c) teks tombol mengandung kata berbahaya (`code`, `kode`, `sms`, `send`, `kirim`, `get`, `dapatkan`, `another way`, `cara lain`, `try another`, `verify`, `recovery`, `forgot`, dll.), atau (d) teks tombol > 24 karakter.
- **`diagnosa_layar(page)`** — saat challenge terdeteksi, skrip mencatat tombol yang terlihat + status captcha + URL ke log, agar jenis layar verifikasi bisa diidentifikasi dan diotomasi lebih lanjut bila perlu.
- Log setiap klik otomatis: `(otomatis) klik tombol konfirmasi: '...'`.
- **Keterbatasan yang jujur:** CAPTCHA sungguhan, kode SMS/2FA, dan menu "Try another way" TIDAK bisa (dan tidak boleh) diotomasi — skrip tetap menunggu user di kasus itu.

Diuji (halaman sintetis, 8 kasus, SEMUA PASS): Continue/Next/Lanjut/I understand → diklik; "Get verification code", "Try another way", input tel, iframe captcha, tombol teks panjang → tidak diklik.

**✅ TERKONFIRMASI DI RUN ASLI USER (2026-08-07):** halaman verifikasi yang sebelumnya butuh klik manual kini **otomatis dikerjakan skrip**. Alur password → verifikasi → login sukses berjalan tanpa intervensi.

### 4.5 Port debugging acak (DevToolsActivePort)

`--remote-debugging-port=0` membuat Chrome memilih port bebas, lalu menulisnya ke `<user-data-dir>/DevToolsActivePort` (baris pertama = port). Skrip mem-poll file ini (maks ±20 detik) lalu `connect_over_cdp`. Ini menghindari konflik port antar proses Chrome yang berurutan.

### 4.6 Cleanup proses & folder (Windows)

- `matikan_chrome()`: `taskkill /F /T /PID <pid>` (mematikan pohon proses Chrome) → tunggu proses mati → `shutil.rmtree(folder_temp, ignore_errors=True)`.
- Folder temp memakai prefix `google_ink_` di `%TEMP%` — berguna untuk identifikasi manual (lihat perintah pembersihan di bagian 10).
- Jika skrip dimatikan paksa (Ctrl+C di tengah, atau watchdog), proses Chrome bisa jadi orphan. Pembersihan manual via PowerShell (bagian 10).

### 4.7 Deteksi lokasi Chrome (`cari_chrome()`)

Cek berurutan: `%PROGRAMFILES%\Google\Chrome\Application\chrome.exe` → `%PROGRAMFILES(X86)%\...` → `%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe` → `shutil.which("chrome"/"google-chrome"/"chrome.exe")`. Di mesin dev: `C:\Program Files\Google\Chrome\Application\chrome.exe`.

### 4.8 Environment saat ini (mesin dev)

- Windows (bash via Git Bash), Python 3.13.0 di `D:\laragon\bin\python\python-3.13`.
- `playwright` 1.61.0 terinstall. `selenium` 4.46.0 terinstall tapi **tidak dipakai** (sempat diuji sebagai alternatif incognito — hasilnya tetap profile `Default`, jadi ditolak).
- Chrome asli terinstall di jalur standar.
- Tidak perlu `playwright install chromium` — skrip memakai Chrome asli lewat subprocess.

---

## 5. Cara Menjalankan

```bash
python login_google.py
```

1. Pilih `[1]` input manual atau `[2]` baca dari `akun.txt`.
2. Konfirmasi daftar akun (`y`).
3. Skrip membuka window incognito satu per satu dan login.
4. Saat ada verifikasi manual (CAPTCHA/2FA), selesaikan di window — skrip menunggu.
5. Setelah semua selesai, tekan **ENTER** di terminal untuk menutup semua window.

Detail selengkapnya di `README.md`.

---

## 6. Yang Sudah Diuji / Diverifikasi

- ✅ Parsing input dari file (komentar, baris kosong, baris tanpa `|`, password mengandung `|`, spasi).
- ✅ `python -m py_compile login_google.py` — syntax OK.
- ✅ Window incognito asli: tema gelap (analisis piksel NTP) + `browserContextId` non-empty (CDP).
- ✅ Port acak via `DevToolsActivePort` untuk 2 proses berurutan.
- ✅ Cleanup: `taskkill /T` + hapus folder temp.
- ✅ Alur penuh dengan akun palsu: window terbuka → isi email → klik Next → Google membalas CAPTCHA → skrip mendeteksi `challenge` dan menunggu verifikasi manual (diuji via watchdog, perilaku sesuai desain).
- ✅ Error "Couldn't find this account" terdeteksi via `[role="alert"]` (diuji dengan `test@gmail.com`, `support@google.com`).
- ✅ **Run asli user (5 akun):** akun 1 sukses login — menegaskan alur email→password→verifikasi→`myaccount` bekerja di dunia nyata. Sempat butuh klik manual di layar verifikasi (itu yang memicu fitur auto-klik v2.3).
- ✅ Auto-klik konfirmasi: 8 kasus uji sintetis SEMUA PASS (lihat 4.4).
- ✅ **KONFIRMASI USER (2026-08-07):** run asli berjalan lancar — layar verifikasi yang dulu butuh klik manual sekarang ditangani otomatis oleh skrip.

**BELUM diuji:** password salah (`salah`) dan 2FA/kode SMS — keduanya memang didesain menunggu manual (bukan bug, batas wajar).

---

## 7. Keterbatasan & Risiko yang Diketahui

- **CAPTCHA / 2FA / verifikasi perangkat tidak bisa dilewati otomatis** — skrip menunggu user manual (maks 5 menit per kejadian di `tunggu_verifikasi()`).
- **Google agresif mendeteksi banyak login dari satu perangkat** — akun berisiko kena security challenge atau pemblokiran sementara. Delay ala manusia membantu tapi tidak menjamin.
- Google bisa merombak UI login lagi kapan saja (terakhir kali dirombak dan sudah disesuaikan — lihat 4.2). Selector/status logic perlu re-verifikasi berkala.
- `log.txt` menyimpan hasil login; `akun.txt` menyimpan kredensial plaintext — keduanya sudah di-gitignore.
- Jika user menutup window Chrome secara manual sebelum skrip selesai, koneksi CDP putus → error ditangkap dan dicatat.

---

## 8. Ide Pengembangan Selanjutnya

1. **Resume otomatis setelah CAPTCHA di langkah email** — setelah user selesai captcha, deteksi form password dan isi ulang otomatis (tidak perlu manual). (Auto-klik tombol konfirmasi SUDAH jalan; yang belum: isi-ulang password setelah captcha di langkah email.)
2. **Verifikasi layar verifikasi lain via `diagnosa_layar`** — jika user masih menemukan layar yang butuh klik manual, lihat baris `layar: ...` di log untuk menambahkan tombol/pengecualian baru.
3. **Mode paralel sebagian** — proses 2–3 akun sekaligus (konfigurasi jumlah paralel), dikontrol dengan hati-hati karena risiko deteksi.
3. **Laporan ringkas akhir run** — total akun, sukses, gagal (email/password), butuh verifikasi manual; dicetak ke terminal & log.txt.
4. **Opsi simpan session** — persistent context per akun agar tidak login ulang di run berikutnya (perlu tetap memakai pendekatan incognito/subprocess).
5. **Verifikasi deteksi sukses** yang lebih kuat — cek indikator avatar/akun selain URL `myaccount.google.com`.

---

## 9. Riwayat Perubahan (Changelog)

| Tanggal | Perubahan |
|---|---|
| 2026-08-07 | **v1 (awal):** skrip Playwright dengan `browser.new_context()` (terisolasi, tapi ternyata BUKAN incognito visual), input manual + file, proses berurutan, deteksi `#identifierError`/`#passwordError` (selector lama), log.txt. |
| 2026-08-07 | **v2 (perombakan besar):** pindah ke **incognito asli** — Chrome diluncurkan via subprocess `--incognito` + `connect_over_cdp`; tiap akun proses terpisah; cleanup `taskkill /T` + `rmtree`. |
| 2026-08-07 | **v2.1:** perbaikan selector UI Google terbaru (`#identifierId`, `[role="alert"]` + teks EN/ID), pengecualian URL `challenge/password`, penanganan CAPTCHA di langkah email, `tunggu_verifikasi()` yang memantau hasil akhir. |
| 2026-08-07 | **v2.2:** tambah `handoff.md` (dokumen ini). |
| 2026-08-07 | **v2.3:** auto-klik tombol konfirmasi aman pada layar verifikasi ringan (`coba_konfirmasi_otomatis` + `TOMBOL_AMAN`/`TOMBOL_BERBAHAYA` + deteksi captcha/input kode) + `diagnosa_layar` untuk identifikasi layar verifikasi. Dipicu oleh run asli user yang masih butuh klik manual setelah password. **✅ Dikonfirmasi user: layar yang tadinya manual kini otomatis.** |

---

## 10. Panduan untuk AI Agent Berikutnya

1. **Baca file ini dulu** (terutama bagian 4) sebelum mengubah kode — banyak keputusan di sana hasil uji empiris, bukan tebakan.
2. **Jangan revert pendekatan incognito** — user eksplisit meminta window incognito asli; `new_context()` tidak memenuhi itu secara visual.
3. **Kalau mengubah selector / logika status login, uji ulang langsung ke Google** dengan akun palsu:
   - Email tak dikenal → harus menghasilkan `email-tidak-dikenal` atau `challenge` (Google acak antara keduanya).
   - Alur penuh dengan akun asli user → untuk `sukses` / `salah`.
4. **Smoke test cepat tanpa akun asli:** pipa stdin lalu watchdog agar tidak menggantung jika kena CAPTCHA, contoh:
   ```python
   # jalankan: python -c "..."
   import subprocess, sys
   proc = subprocess.Popen([sys.executable, "login_google.py"],
       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
   proc.stdin.write("1\nfoo@bar.com|rahasia\n\ny\n"); proc.stdin.flush()
   try:
       out, _ = proc.communicate(timeout=100)
   except subprocess.TimeoutExpired:
       proc.kill(); out, _ = proc.communicate()
   print(out[-2500:])
   ```
5. **Bersihkan Chrome orphan** (jika skrip dimatikan paksa) — jangan pernah `taskkill /F /IM chrome.exe` polos (bisa mematikan Chrome milik user). Gunakan filter folder temp:
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
     Where-Object { $_.CommandLine -match 'google_ink_' } |
     ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
   Get-ChildItem $env:TEMP -Directory -Filter 'google_ink_*' |
     ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
   ```
6. **Setelah selesai mengubah fitur:** perbarui bagian yang relevan di dokumen ini (terutama 4, 6, 9) + tambahkan baris changelog. Juga update `README.md` jika perilaku penggunaan berubah.
