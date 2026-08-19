# -*- coding: utf-8 -*-
"""
Google Auto-Login (banyak akun) — Playwright + Chrome incognito ASLI
====================================================================
- Input akun: manual (ketik email|password) atau baca dari file akun.txt
- Setiap akun dibuka di window Chrome **incognito asli** (bertema gelap + badge
  "Inkognito"), diluncurkan langsung via subprocess dengan flag --incognito,
  lalu Playwright menyambung lewat CDP (connect_over_cdp)
- Tiap akun = proses Chrome terpisah, jadi cookie antar akun tidak saling berbagi
- Diproses SATU PER SATU (berurutan)
- Setelah login berhasil, window tetap terbuka agar user bisa lanjut manual
- Hasil login dicatat di log.txt
"""

import asyncio
import os
import random
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright

# ---------------------------------------------------------------------------
# Konfigurasi
# ---------------------------------------------------------------------------
AKUN_FILE = Path(__file__).parent / "akun.txt"
LOG_FILE = Path(__file__).parent / "log.txt"
MAX_WAIT = 20000          # ms, batas tunggu elemen muncul
PASSWORD_TIMEOUT = 30000  # ms, tunggu field password setelah email
LOGIN_TIMEOUT = 90000     # ms, tunggu hasil login setelah submit password

# Delay acak ala manusia (detik)
DELAY_KETIK_MIN, DELAY_KETIK_MAX = 0.05, 0.15   # antar karakter
DELAY_ANTAR_LANGKAH_MIN, DELAY_ANTAR_LANGKAH_MAX = 0.6, 1.8
DELAY_ANTAR_AKUN_MIN, DELAY_ANTAR_AKUN_MAX = 3.0, 7.0

URL_LOGIN = "https://accounts.google.com"
URL_SUKSES = "https://myaccount.google.com"

# Tombol konfirmasi yang AMAN untuk diklik otomatis (EN + ID).
# Dipakai pada layar verifikasi ringan, mis. "This device isn't recognized" -> Continue.
TOMBOL_AMAN = [
    "continue", "next", "lanjut", "berikutnya", "understand", "i understand",
    "mengerti", "saya mengerti", "confirm", "konfirmasi", "agree", "setuju",
    "accept", "terima", "got it", "ok", "oke", "yes", "ya", "done", "selesai",
]
# Teks tombol yang JANGAN pernah diklik otomatis (biasanya memicu kirim kode/verifikasi aktif).
TOMBOL_BERBAHAYA = [
    "code", "kode", "sms", "phone", "telepon", "send", "kirim", "get", "dapatkan",
    "another way", "cara lain", "try another", "coba cara", "verify", "verifikasi",
    "recovery", "pemulihan", "forgot", "lupa",
]


def cari_chrome() -> str:
    """Lokasi chrome.exe: cek jalur instalasi umum dulu, lalu PATH."""
    kandidat = [
        Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for p in kandidat:
        if p.exists():
            return str(p)
    ditemukan = shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chrome.exe")
    return ditemukan


CHROME_PATH = cari_chrome()


def log(msg: str) -> None:
    """Tulis pesan ke terminal dan log.txt."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------------------
# Input akun
# ---------------------------------------------------------------------------
def baca_dari_file() -> list:
    """Baca akun dari file: satu baris = email|password. Baris '#' / kosong diabaikan."""
    if not AKUN_FILE.exists():
        log(f"File '{AKUN_FILE.name}' tidak ditemukan.")
        return []
    akun = []
    for nomor, baris in enumerate(AKUN_FILE.read_text(encoding="utf-8").splitlines(), 1):
        baris = baris.strip()
        if not baris or baris.startswith("#"):
            continue
        if "|" not in baris:
            log(f"[PERINGATAN] Baris {nomor} dilewati (tidak ada '|'): {baris!r}")
            continue
        email, password = baris.split("|", 1)
        email, password = email.strip(), password.strip()
        if not email or not password:
            log(f"[PERINGATAN] Baris {nomor} dilewati (email/password kosong).")
            continue
        akun.append((email, password))
    return akun


def baca_manual() -> list:
    """User mengetik akun satu per satu, format email|password. Baris kosong = selesai."""
    print("Masukkan akun satu per satu dengan format: email|password")
    print("(contoh: budi@gmail.com|rahasia123) — kosongkan baris untuk selesai\n")
    akun = []
    while True:
        try:
            baris = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not baris:
            break
        if "|" not in baris:
            print("  [!] Format salah, harus email|password. Coba lagi.")
            continue
        email, password = baris.split("|", 1)
        email, password = email.strip(), password.strip()
        if not email or not password:
            print("  [!] Email/password kosong. Coba lagi.")
            continue
        akun.append((email, password))
    return akun


def pilih_sumber() -> list:
    print("=" * 60)
    print(" GOOGLE AUTO-LOGIN (banyak akun)")
    print("=" * 60)
    print("[1] Input manual (ketik email|password)")
    print("[2] Baca dari file akun.txt")
    while True:
        pilihan = input("Pilih (1/2): ").strip()
        if pilihan == "1":
            return baca_manual()
        if pilihan == "2":
            return baca_dari_file()
        print("  [!] Ketik 1 atau 2.")


# ---------------------------------------------------------------------------
# Helper anti-deteksi
# ---------------------------------------------------------------------------
async def tidur(a: float, b: float) -> None:
    await asyncio.sleep(random.uniform(a, b))


async def ketik_seperti_manusia(page, locator, teks: str) -> None:
    """Ketik karakter demi karakter dengan delay acak."""
    await locator.click()
    await tidur(0.2, 0.5)
    await locator.press_sequentially(
        teks, delay=random.randint(int(DELAY_KETIK_MIN * 1000), int(DELAY_KETIK_MAX * 1000))
    )


async def tunggu_salah_satu(page, selectors: list, timeout_ms: int):
    """Tunggu sampai salah satu selector terlihat. Kembalikan selector yang muncul, atau None."""
    batas = datetime.now().timestamp() + timeout_ms / 1000
    while datetime.now().timestamp() < batas:
        for s in selectors:
            try:
                if await page.locator(s).is_visible():
                    return s
            except Exception:
                pass
        await asyncio.sleep(0.25)
    return None


# ---------------------------------------------------------------------------
# Meluncurkan Chrome incognito asli
# ---------------------------------------------------------------------------
async def buka_chrome_incognito():
    """
    Luncurkan Chrome dengan flag --incognito lewat subprocess, lalu baca port
    debugging acak dari file DevToolsActivePort. Kembalikan (folder_profil, proc, port).
    """
    if not CHROME_PATH:
        raise RuntimeError("chrome.exe tidak ditemukan di sistem ini.")
    dir_profil = tempfile.mkdtemp(prefix="google_ink_")
    proc = subprocess.Popen(
        [
            CHROME_PATH,
            "--incognito",
            f"--user-data-dir={dir_profil}",
            "--remote-debugging-port=0",          # port acak, dibaca dari file
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-search-engine-choice-screen",
            "--disable-blink-features=AutomationControlled",
            "--start-maximized",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Tunggu Chrome menulis port debugging
    port_file = Path(dir_profil) / "DevToolsActivePort"
    for _ in range(100):  # maks ~20 detik
        if port_file.exists() or proc.poll() is not None:
            break
        await asyncio.sleep(0.2)
    if not port_file.exists():
        raise RuntimeError("Chrome tidak menulis DevToolsActivePort (gagal start?).")
    port = int(port_file.read_text(encoding="utf-8").splitlines()[0].strip())
    return dir_profil, proc, port


def matikan_chrome(proc, dir_profil: str) -> None:
    """Tutup paksa proses Chrome (beserta anaknya) dan hapus folder profil sementara."""
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True, timeout=10,
        )
    except Exception:
        pass
    for _ in range(20):
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    shutil.rmtree(dir_profil, ignore_errors=True)


# ---------------------------------------------------------------------------
# Alur login satu akun
# ---------------------------------------------------------------------------
async def login_akun(page, email: str, password: str) -> None:
    try:
        await page.goto(URL_LOGIN, wait_until="domcontentloaded")
        await tidur(1.0, 2.0)

        # --- Langkah 1: isi email ---
        # Catatan: UI Google terbaru memakai input type="text" id=identifierId
        input_email = page.locator("#identifierId")
        await input_email.wait_for(state="visible", timeout=MAX_WAIT)
        await ketik_seperti_manusia(page, input_email, email)
        await tidur(DELAY_ANTAR_LANGKAH_MIN, DELAY_ANTAR_LANGKAH_MAX)
        await page.click("#identifierNext")

        # Tunggu hasil submit email: field password muncul, atau error (role=alert)
        muncul = await tunggu_salah_satu(
            page, ['input[type="password"]', '[role="alert"]'], PASSWORD_TIMEOUT
        )
        if muncul == '[role="alert"]':
            status = await cek_status(page)
            if status == "email-tidak-dikenal":
                log(f"{email} -> GAGAL: email tidak dikenal")
            else:
                log(f"{email} -> GAGAL di langkah email (status: {status})")
            return
        if muncul != 'input[type="password"]':
            # Kemungkinan layar verifikasi/challenge (CAPTCHA dll) muncul sebelum field password
            status = await cek_status(page)
            if status == "challenge":
                log(f"{email} -> PERLU VERIFIKASI MANUAL (CAPTCHA/perangkat): "
                    f"selesaikan di window — jika diminta password, isi manual juga. Script menunggu...")
                log(f"    layar: {await diagnosa_layar(page)}")
                await tunggu_verifikasi(page, email)
            else:
                log(f"{email} -> GAGAL: field password tidak muncul (status: {status})")
            return

        # --- Langkah 2: isi password ---
        # hiddenPassword selalu ada di halaman tapi tersembunyi; locator ini
        # hanya cocok dengan field password yang benar-benar terlihat.
        input_password = page.locator('input[type="password"]')
        await ketik_seperti_manusia(page, input_password, password)
        await tidur(DELAY_ANTAR_LANGKAH_MIN, DELAY_ANTAR_LANGKAH_MAX)
        await page.click("#passwordNext")

        # --- Tunggu hasil login ---
        hasil = await tunggu_hasil_login(page)
        if hasil == "sukses":
            log(f"{email} -> SUKSES login. Window incognito dibiarkan terbuka.")
        elif hasil == "salah":
            log(f"{email} -> GAGAL: password salah.")
        elif hasil == "challenge":
            log(f"{email} -> PERLU VERIFIKASI MANUAL: selesaikan di window, script menunggu...")
            log(f"    layar: {await diagnosa_layar(page)}")
            await tunggu_verifikasi(page, email)
        else:
            log(f"{email} -> TIDAK PASTI: status akhir '{hasil}'. Window dibiarkan terbuka.")

    except Exception as e:
        log(f"{email} -> ERROR: {e}")
    # Catatan: window sengaja TIDAK ditutup — biar tetap terbuka untuk user.


async def teks_alert(page) -> str:
    """Ambil teks elemen error pertama yang terlihat (role=alert). Kosong jika tidak ada."""
    try:
        alert = page.locator('[role="alert"]')
        for i in range(await alert.count()):
            if await alert.nth(i).is_visible():
                return (await alert.nth(i).inner_text()).strip()
    except Exception:
        pass
    return ""


async def cek_status(page) -> str:
    """Cek kondisi halaman saat ini: sukses / salah / email-tidak-dikenal / challenge / pending."""
    url = page.url
    if URL_SUKSES.split("//")[1] in url:
        return "sukses"
    # Challenge/verifikasi — tapi halaman password normal juga ber-URL .../challenge/password,
    # jadi jangan salah tangkap itu sebagai challenge.
    if "recaptcha" in url or "approval" in url or "recovery" in url:
        return "challenge"
    if "challenge" in url and "challenge/password" not in url and "challenge/ipp" not in url:
        return "challenge"
    # Error berbasis teks (UI Google terbaru tidak lagi pakai #passwordError/#identifierError)
    teks = (await teks_alert(page)).lower()
    if teks:
        if any(k in teks for k in ["wrong password", "kata sandi salah", "sandi yang salah", "password salah", "incorrect"]):
            return "salah"
        if any(k in teks for k in ["find", "menemukan", "tidak ditemukan", "dikenal", "doesn't exist", "no account", "tidak ada akun"]):
            return "email-tidak-dikenal"
        return "error"
    return "pending"


async def ada_captcha(page) -> bool:
    """Deteksi iframe CAPTCHA (recaptcha/hcaptcha) di halaman."""
    try:
        for sel in [
            'iframe[src*="recaptcha"]',
            'iframe[src*="hcaptcha"]',
            'iframe[src*="captcha"]',
            'iframe[title*="captcha" i]',
        ]:
            if await page.locator(sel).count() > 0:
                return True
    except Exception:
        pass
    return False


async def tombol_teks(page) -> list:
    """Daftar teks tombol yang terlihat (button + role=button)."""
    hasil = []
    try:
        for sel in ("button", '[role="button"]'):
            els = page.locator(sel)
            for i in range(await els.count()):
                try:
                    if await els.nth(i).is_visible():
                        t = (await els.nth(i).inner_text()).strip()
                        if t:
                            hasil.append(" ".join(t.split()))
                except Exception:
                    pass
    except Exception:
        pass
    return hasil


async def coba_konfirmasi_otomatis(page) -> bool:
    """
    Klik otomatis tombol konfirmasi yang AMAN (mis. "Continue" / "Lanjut") pada
    layar verifikasi ringan. Tidak menyentuh CAPTCHA, input kode/telepon, atau
    tombol berbahaya. Kembalikan True jika ada yang diklik.
    """
    if await ada_captcha(page):
        return False
    # Ada input kode/telepon terlihat? Itu butuh manusia — jangan klik apa pun.
    for sel in [
        'input[type="tel"]',
        'input[type="number"]',
        'input[autocomplete="one-time-code"]',
        'input[name*="code" i]',
        'input[name*="otp" i]',
        'input[name*="pin" i]',
    ]:
        try:
            if await page.locator(sel).count() > 0 and await page.locator(sel).first.is_visible():
                return False
        except Exception:
            pass
    for t in await tombol_teks(page):
        tl = " ".join(t.lower().split())
        if not tl or len(tl) > 24:
            continue
        if any(b in tl for b in TOMBOL_BERBAHAYA):
            continue
        if tl in TOMBOL_AMAN:
            for sel in ("button", '[role="button"]'):
                els = page.locator(sel)
                for i in range(await els.count()):
                    try:
                        if await els.nth(i).is_visible():
                            teks_el = " ".join((await els.nth(i).inner_text()).split()).lower()
                            if teks_el == tl:
                                log(f"  (otomatis) klik tombol konfirmasi: '{t}'")
                                await els.nth(i).click()
                                return True
                    except Exception:
                        pass
    return False


async def diagnosa_layar(page) -> str:
    """Ringkasan layar saat challenge (untuk debugging / identifikasi jenis verifikasi)."""
    info = []
    try:
        btns = await tombol_teks(page)
        if btns:
            info.append("tombol: " + ", ".join(btns[:8]))
        info.append("captcha: " + str(await ada_captcha(page)))
        try:
            info.append("url: " + page.url[:100])
        except Exception:
            pass
    except Exception:
        pass
    return " | ".join(info)


async def tunggu_hasil_login(page) -> str:
    """
    Polling hasil login hingga timeout. Sambil menunggu, coba klik otomatis
    tombol konfirmasi aman pada layar verifikasi ringan.
    """
    mulai = datetime.now()
    while (datetime.now() - mulai).total_seconds() * 1000 < LOGIN_TIMEOUT:
        status = await cek_status(page)
        if status != "pending":
            return status
        if await coba_konfirmasi_otomatis(page):
            await asyncio.sleep(1.5)
            continue
        await asyncio.sleep(1.0)
    return "pending"


async def tunggu_verifikasi(page, email: str) -> None:
    """
    Pantau halaman selama verifikasi (CAPTCHA/2FA/perangkat) hingga flow selesai:
    sukses login, error (email/password salah), atau timeout 5 menit.
    Layar verifikasi ringan dikonfirmasi otomatis; yang butuh manusia (CAPTCHA,
    kode SMS, menu "Try another way") tetap menunggu user.
    """
    batas = datetime.now().timestamp() + 300  # 5 menit maksimal
    while datetime.now().timestamp() < batas:
        status = await cek_status(page)
        if status == "sukses":
            log(f"{email} -> SUKSES login (setelah verifikasi).")
            return
        if status in ("email-tidak-dikenal", "salah", "error"):
            log(f"{email} -> GAGAL setelah verifikasi (status: {status}).")
            return
        if await coba_konfirmasi_otomatis(page):
            await asyncio.sleep(1.5)
            continue
        # "pending" = masih di halaman perantara — user lanjut manual
        await asyncio.sleep(1.0)
    log(f"{email} -> Verifikasi belum selesai / timeout 5 menit. Window tetap terbuka.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def main() -> None:
    akun = pilih_sumber()
    if not akun:
        log("Tidak ada akun yang dimasukkan. Selesai.")
        return

    if not CHROME_PATH:
        log("chrome.exe tidak ditemukan. Pasang Google Chrome lalu jalankan ulang.")
        return

    print()
    log(f"Total {len(akun)} akun akan diproses secara berurutan:")
    for i, (email, _) in enumerate(akun, 1):
        print(f"  {i}. {email}")

    konfirmasi = input("\nLanjut? (y/n): ").strip().lower()
    if konfirmasi != "y":
        print("Dibatalkan.")
        return

    dibuka = []  # (proc, dir_profil) — window yang dibiarkan terbuka
    try:
        async with async_playwright() as p:
            for i, (email, password) in enumerate(akun, 1):
                print()
                log(f"[{i}/{len(akun)}] Membuka window Chrome incognito untuk {email} ...")
                dir_profil, proc, port = await buka_chrome_incognito()
                browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                dibuka.append((proc, dir_profil))
                ctx = browser.contexts[0]
                page = ctx.pages[0] if ctx.pages else await ctx.new_page()

                log(f"[{i}/{len(akun)}] Memproses {email} ...")
                await login_akun(page, email, password)

                if i < len(akun):
                    detik = random.uniform(DELAY_ANTAR_AKUN_MIN, DELAY_ANTAR_AKUN_MAX)
                    log(f"Menunggu {detik:.1f} detik sebelum akun berikutnya...")
                    await asyncio.sleep(detik)

        # Keluar dari blok playwright: koneksi CDP tertutup, tapi proses Chrome
        # tetap hidup — jadi window incognito tetap terbuka untuk dipakai user.
        print()
        log("Semua akun selesai diproses. Window incognito tetap terbuka.")
        log("Tekan ENTER di terminal ini untuk menutup semua window dan keluar.")
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, input, "")
        except (EOFError, KeyboardInterrupt):
            pass
    finally:
        # Semua proses Chrome dimatikan saat skrip berakhir (sukses/error/Ctrl+C)
        for proc, dir_profil in dibuka:
            matikan_chrome(proc, dir_profil)

    log("Selesai.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nDibatalkan oleh user.")
