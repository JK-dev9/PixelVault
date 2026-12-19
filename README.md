# PixelVault

A small Flask website that demonstrates **XOR "encryption" of images and text** using a numeric password as the seed of a random number generator.

> **PixelVault is an educational demonstration. It is NOT secure encryption. Do not use it to protect anything private or important.**
>
> - XOR with a seeded random generator is **not cryptographically secure** (NumPy's `RandomState` is predictable, and the whole key is determined by a number of at most 32 bits, so it can be brute-forced quickly).
> - **Reusing the same seed** for several files is a known weakness: XOR-ing two results together cancels the key and leaks information about both originals.
> - **Wrong passwords cannot reliably be detected.** A wrong number simply gives a different image or garbage text (text sometimes fails with an error because the bytes are not valid UTF-8, but that is luck, not a check).
> - **Base64 is encoding, not encryption.** It only turns bytes into printable characters.

## Features

- **Image mode:** drag-and-drop or choose a PNG/JPG/BMP/WebP, preview, encrypt or decrypt, side-by-side result, PNG download.
- **Text mode:** encrypt text to Base64 and decrypt it back. Urdu, Arabic, emoji and any other Unicode text work (text is converted to UTF-8 bytes). Copy, Download and Clear buttons.
- Light and dark theme, responsive layout, keyboard accessible.
- Limits: 10 MB per image, 25 megapixels, 100,000 characters of text. Results expire after about one hour.

## Setup on Windows (PowerShell)

Requires Python 3.10 or newer from python.org (tick "Add python.exe to PATH" while installing).

```powershell
cd path\to\PixelVault

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell says that running scripts is disabled, run this once and activate again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

## Run the website

```powershell
python app.py
```

Open <http://127.0.0.1:5000> in your browser. Stop the server with `Ctrl+C`.
The server only listens on your own computer, and Flask debug mode is off. (To turn debug on while developing: `$env:PIXELVAULT_DEBUG = "1"; python app.py`.)

## Run the tests

```powershell
python -m unittest -v
```

`test_pixelvault.py` holds the 33 original XOR engine tests; `test_api.py` tests the website API (25 tests: image and text round trips through the API, invalid input, oversized uploads, 25-megapixel limit, file cleanup and expiry).

## Project structure

```
PixelVault/
    app.py              Flask backend (routes, validation, file handling)
    xor_model.py        the XOR engine (your original image algorithm + text XOR)
    test_pixelvault.py  Stage 1 tests of the engine (unchanged)
    test_api.py         Stage 2 tests of the website API
    requirements.txt
    templates/index.html
    static/css/style.css
    static/js/script.js
    uploads/            temporary uploads (deleted right after processing)
    outputs/            result PNGs (deleted after about one hour)
```

## How the three parts talk to each other

```
Browser (HTML/CSS/JS)  --HTTP-->  Flask (app.py)  --function call-->  XOR engine (xor_model.py)
        ^                                |                                     |
        +----------- JSON / PNG ---------+<------------ result --------------+
```

1. **Frontend → Flask.** `script.js` uses `fetch()`. For images it sends a `multipart/form-data` request with the fields `image` and `password`. For text it sends JSON: `{"text": "...", "password": "42"}`.
2. **Flask validates.** `app.py` checks the password (`validate_seed`), file type, the 10 MB and 25-megapixel limits, and text length. Errors are sent back as JSON `{"ok": false, "error": "..."}` with a useful message and HTTP status (400 or 413).
3. **Flask → XOR engine.** For an image, Flask saves the upload under a random UUID name in `uploads/`, calls `hide_image_logic` / `reveal_image_logic` to write `outputs/<uuid>.png`, and deletes the upload. For text, Flask calls `encrypt_text` / `decrypt_text` directly in memory.
4. **Flask → frontend.** Images: JSON with a URL such as `/outputs/<uuid>.png`, which the page shows in an `<img>` and offers as a download (`?download=1`). Text: JSON `{"ok": true, "result": "..."}`, shown in the result box.
5. **Cleanup.** On every API request, files in `outputs/` (and any leftover in `uploads/`) older than one hour are deleted, and an expired output URL returns a 404.

## API

| Endpoint | Request | Success response |
|---|---|---|
| `POST /api/image/encrypt` | form: `image` (file), `password` | `{ok, url, download_url, width, height, expires_in}` |
| `POST /api/image/decrypt` | form: `image` (file), `password` | same as above |
| `POST /api/text/encrypt` | JSON: `text`, `password` | `{ok, result}` (Base64) |
| `POST /api/text/decrypt` | JSON: `text` (Base64), `password` | `{ok, result}` (plain text) |
| `GET /outputs/<uuid>.png` | | PNG file (`?download=1` for attachment) |

## Notes on your original algorithm

The image algorithm is unchanged: seed → random key array of the same shape as the image → XOR. `_check_paths()` now compares `os.path.normcase(os.path.abspath(...))` of both paths, so `C:\A.png` and `c:\a.png` count as the same file on Windows. Because OpenCV loads images as 8-bit BGR, transparency is dropped and the result is always a PNG with exactly the decoded pixels, not the original file bytes.

## Admin dashboard

PixelVault now includes a private admin dashboard at `/admin` with anonymous usage analytics, recent activity, a responsive Google-inspired colour palette, and a light/dark theme switcher. The dashboard records only event type and timestamp. It does **not** store uploaded files, passwords, XOR seeds, plaintext, or ciphertext. Since this version has no user accounts, the Users section explains that registered-user counts are not available.

### Configure admin access (Windows PowerShell)

Set a strong admin password and a long random Flask session secret before starting the app:

```powershell
$env:PIXELVAULT_ADMIN_PASSWORD = "replace-this-with-a-long-unique-password"
$env:PIXELVAULT_SECRET_KEY = "replace-this-with-a-long-random-secret"
python app.py
```

Then open <http://127.0.0.1:5000/admin/login>. If `PIXELVAULT_ADMIN_PASSWORD` is not set, admin sign-in remains disabled. Do not commit these values to GitHub. For a public HTTPS deployment, also set `PIXELVAULT_HTTPS=1` so the session cookie is marked Secure.

The analytics database is stored at `instance/pixelvault_admin.sqlite3`. On a hosting service with an ephemeral filesystem, attach persistent storage and place the database there by setting `PIXELVAULT_ADMIN_DB` to a path on that persistent disk before deployment. Back up this database as appropriate. The dashboard's estimated earnings remain `$0.00` until a real advertising or payment provider is integrated; no revenue is fabricated.

### Admin dashboard routes

- `GET /admin/login` and `POST /admin/login` — admin sign-in.
- `GET /admin` — protected dashboard.
- `GET /admin/api/stats?days=7|30|90|365` — protected aggregate analytics API.
- `POST /admin/logout` — sign out.

The dashboard is an operational overview, not a full security monitor: the status panel reports that the app and its local analytics database are responding, not that the service has passed a security audit.
