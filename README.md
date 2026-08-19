# Google Auto-Login (Banyak Akun)

Skrip Python + Playwright untuk otomatis login ke **banyak akun Google secara berurutan**.

## Persiapkan

1. **Download project** ini ke folder mana saja di laptop kamu.
2. **Buka terminal / command prompt**, lalu masuk ke folder project:
   ```bash
   cd lokasi/folder/project/kamu
   ```
3. **Buat virtual environment**:
   ```bash
   python -m venv venv
   ```
4. **Install Playwright**:
   ```bash
   pip install playwright
   ```

## Cara Pakai

- **Gampang:** Klik `run.bat` (Windows) atau jalankan `./run.sh` (Git Bash).
- **Manual:** Setiap kali mau pakai:
  ```bash
  cd lokasi/folder/project/kamu
  venv\Scripts\activate  # Windows
  python login_google.py
  ```

> **Ingat:** Kalau tidak aktifkan `venv`, skrip akan gagal dengan error
> `ModuleNotFoundError: No module named 'playwright'`.

## File Penting

- `login_google.py` - skrip utama
- `akun.txt` - daftar akun (`email|password` per baris)
- `run.bat` / `run.sh` - launcher otomatis
- `venv/` - virtual environment (berisi `playwright`)

Skrip ini untuk **keperluan pribadi**. Gunakan hanya untuk akun milik sendiri.
