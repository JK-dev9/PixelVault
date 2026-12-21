"""
app.py - the Flask backend of PixelVault.

It receives requests from the browser, validates them, calls the XOR engine
in xor_model.py, and sends JSON (or a PNG file) back.

PixelVault is an educational XOR demo. It is NOT secure encryption.
"""

import os
import re
import struct
import time
import uuid
import hmac
import secrets
from pathlib import Path

# Must be set before OpenCV is imported (xor_model also sets it).
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(25_000_000))

from flask import Flask, jsonify, render_template, request, send_from_directory, redirect, url_for, session, abort
from werkzeug.exceptions import HTTPException

import xor_model as xm
import admin_store

BASE_DIR = Path(__file__).resolve().parent

MAX_UPLOAD_BYTES = 25 * 1024 * 1024      # 10 MB per image
MAX_PIXELS = 25_000_000                  # 25 megapixels
MAX_TEXT_CHARS = 100_000                 # plain text length
MAX_CIPHER_CHARS = 600_000               # Base64 of 100,000 emoji-heavy chars fits
OUTPUT_TTL_SECONDS = 60 * 60             # outputs expire after about one hour
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
OUTPUT_NAME = re.compile(r"^[0-9a-f]{32}\.png$")


class ApiError(Exception):
    """An error that is shown to the user as JSON."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def peek_dimensions(data):
    """(width, height) read from a PNG / BMP / JPEG header without decoding, else None."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
            return struct.unpack(">II", data[16:24])
        if data[:2] == b"BM" and len(data) >= 26:
            w, h = struct.unpack("<ii", data[18:26])
            return abs(w), abs(h)
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker == 0xFF:
                    i += 1
                    continue
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except struct.error:
        pass
    return None


def cleanup_expired(app):
    """Delete output (and leftover upload) files older than the expiry time."""
    now = time.time()
    for folder in (app.config["OUTPUT_DIR"], app.config["UPLOAD_DIR"]):
        for path in Path(folder).glob("*"):
            if path.name.startswith(".") or not path.is_file():
                continue
            try:
                if now - path.stat().st_mtime > app.config["OUTPUT_TTL"]:
                    path.unlink()
            except OSError:
                pass


def remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        UPLOAD_DIR=BASE_DIR / "uploads",
        OUTPUT_DIR=BASE_DIR / "outputs",
        OUTPUT_TTL=OUTPUT_TTL_SECONDS,
        # A little headroom for multipart overhead; the exact 10 MB limit
        # for the image itself is checked again in process_image().
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES + 1024 * 1024,
        ADMIN_DB=Path(os.environ.get("PIXELVAULT_ADMIN_DB", BASE_DIR / "instance" / "pixelvault_admin.sqlite3")),
        SECRET_KEY=os.environ.get("PIXELVAULT_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("PIXELVAULT_HTTPS", "0") == "1",
    )
    if test_config:
        app.config.update(test_config)
    for key in ("UPLOAD_DIR", "OUTPUT_DIR"):
        app.config[key] = Path(app.config[key])
        app.config[key].mkdir(parents=True, exist_ok=True)
    cleanup_expired(app)
    admin_store.init_db(app.config["ADMIN_DB"])

    # ------------------------------------------------------------------ hooks

    @app.before_request
    def expire_old_files():
        if request.path.startswith(("/api/", "/outputs/")):
            cleanup_expired(app)

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; "
            "style-src 'self'; script-src 'self'; frame-ancestors 'none'"
        )
        if request.path.startswith(("/api/", "/outputs/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(ApiError)
    def handle_api_error(err):
        return jsonify(ok=False, error=err.message), err.status

    @app.errorhandler(HTTPException)
    def handle_http_error(err):
        if request.path.startswith(("/api/", "/outputs/")):
            messages = {
                413: "The upload is too large. The maximum size is 10 MB.",
                404: "Not found.",
                405: "That method is not allowed here.",
            }
            return jsonify(ok=False, error=messages.get(err.code, err.description)), err.code
        return err

    @app.errorhandler(Exception)
    def handle_unexpected(err):
        app.logger.exception("Unexpected error")
        return jsonify(ok=False, error="Something went wrong on the server."), 500

    # ----------------------------------------------------------------- pages

    @app.get("/")
    def index():
        admin_store.record(app.config["ADMIN_DB"], "visit")
        return render_template(
            "index.html", max_text=MAX_TEXT_CHARS, max_mb=MAX_UPLOAD_BYTES // (1024 * 1024)
        )

    @app.get("/outputs/<name>")
    def get_output(name):
        if not OUTPUT_NAME.match(name):
            raise ApiError("Not found.", 404)
        path = app.config["OUTPUT_DIR"] / name
        if not path.is_file() or time.time() - path.stat().st_mtime > app.config["OUTPUT_TTL"]:
            raise ApiError("This file has expired or does not exist. Process the image again.", 404)
        return send_from_directory(
            app.config["OUTPUT_DIR"], name, mimetype="image/png",
            as_attachment=request.args.get("download") == "1",
            download_name="pixelvault_result.png",
        )

    # ------------------------------------------------------------ image API

    def process_image(action):
        # 1. Validate the password first, so bad input never touches the disk.
        password = request.form.get("password", "")
        try:
            xm.validate_seed(password)
        except ValueError as err:
            raise ApiError(str(err))

        # 2. Validate the uploaded file.
        file = request.files.get("image")
        if file is None or file.filename == "":
            raise ApiError("Choose an image file first.")
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ApiError("Unsupported file type. Use PNG, JPG, BMP or WebP.")
        data = file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ApiError("The image is larger than 10 MB.", 413)
        if not data:
            raise ApiError("The uploaded file is empty.")
        size = peek_dimensions(data)
        if size and size[0] * size[1] > MAX_PIXELS:
            raise ApiError("The image is larger than 25 megapixels.", 413)

        # 3. Save with random UUID names, so nothing is ever overwritten.
        job = uuid.uuid4().hex
        upload_path = app.config["UPLOAD_DIR"] / f"{job}{ext}"
        output_path = app.config["OUTPUT_DIR"] / f"{job}.png"
        upload_path.write_bytes(data)

        # 4. Run the XOR engine; always delete the temporary upload.
        engine = xm.hide_image_logic if action == "encrypt" else xm.reveal_image_logic
        try:
            ok = engine(upload_path, password, output_path)
        except ValueError as err:
            remove_quietly(output_path)
            raise ApiError(str(err))
        finally:
            remove_quietly(upload_path)
        if not ok:
            remove_quietly(output_path)
            raise ApiError("This file could not be read as an image. It may be corrupt or too large.")

        out_size = peek_dimensions(output_path.read_bytes()[:32]) or (0, 0)
        if out_size[0] * out_size[1] > MAX_PIXELS:
            remove_quietly(output_path)
            raise ApiError("The image is larger than 25 megapixels.", 413)

        admin_store.record(app.config["ADMIN_DB"], f"image_{action}")
        return jsonify(
            ok=True, action=action, width=out_size[0], height=out_size[1],
            url=f"/outputs/{output_path.name}",
            download_url=f"/outputs/{output_path.name}?download=1",
            expires_in=app.config["OUTPUT_TTL"],
        )

    @app.post("/api/image/encrypt")
    def image_encrypt():
        return process_image("encrypt")

    @app.post("/api/image/decrypt")
    def image_decrypt():
        return process_image("decrypt")

    # ------------------------------------------------------------- text API

    def read_text_request(max_chars):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ApiError('Send a JSON body like {"text": "...", "password": "123"}.')
        try:
            password = xm.validate_seed(body.get("password"))
        except ValueError as err:
            raise ApiError(str(err))
        text = body.get("text")
        if not isinstance(text, str):
            raise ApiError("The text field must be a string.")
        if text == "":
            raise ApiError("Text must not be empty.")
        if len(text) > max_chars:
            raise ApiError(f"Text is too long. The maximum is {max_chars:,} characters.", 413)
        return text, password

    @app.post("/api/text/encrypt")
    def text_encrypt():
        text, password = read_text_request(MAX_TEXT_CHARS)
        try:
            result = xm.encrypt_text(text, password)
        except ValueError as err:
            raise ApiError(str(err))
        admin_store.record(app.config["ADMIN_DB"], "text_encrypt")
        return jsonify(ok=True, result=result, length=len(result))

    @app.post("/api/text/decrypt")
    def text_decrypt():
        text, password = read_text_request(MAX_CIPHER_CHARS)
        try:
            result = xm.decrypt_text(text, password)
        except ValueError as err:
            raise ApiError(str(err))
        admin_store.record(app.config["ADMIN_DB"], "text_decrypt")
        return jsonify(ok=True, result=result, length=len(result))

    # ----------------------------------------------------------- admin panel

    def admin_configured():
        return bool(os.environ.get("PIXELVAULT_ADMIN_PASSWORD"))

    def admin_csrf():
        token = session.get("admin_csrf")
        if not token:
            token = secrets.token_urlsafe(32)
            session["admin_csrf"] = token
        return token

    def require_admin():
        if not session.get("is_admin"):
            abort(401)

    @app.get("/admin/login")
    def admin_login():
        if session.get("is_admin"):
            return redirect(url_for("admin_dashboard"))
        return render_template("admin_login.html", csrf_token=admin_csrf(), configured=admin_configured(), error=None)

    @app.post("/admin/login")
    def admin_login_post():
        token = request.form.get("csrf_token", "")
        if not hmac.compare_digest(token, session.get("admin_csrf", "")):
            abort(400)
        expected = os.environ.get("PIXELVAULT_ADMIN_PASSWORD", "")
        supplied = request.form.get("password", "")
        if not expected:
            return render_template("admin_login.html", csrf_token=admin_csrf(), configured=False, error="Admin login is not configured on the server."), 503
        if not hmac.compare_digest(supplied, expected):
            return render_template("admin_login.html", csrf_token=admin_csrf(), configured=True, error="Incorrect password. Please try again."), 401
        session.clear()
        session["is_admin"] = True
        session["admin_csrf"] = secrets.token_urlsafe(32)
        return redirect(url_for("admin_dashboard"))

    @app.get("/admin")
    def admin_dashboard():
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return render_template("admin.html", csrf_token=admin_csrf())

    @app.get("/admin/api/stats")
    def admin_stats():
        require_admin()
        try:
            days = int(request.args.get("days", "7"))
        except ValueError:
            days = 7
        days = days if days in (7, 30, 90, 365) else 7
        return jsonify(ok=True, **admin_store.dashboard_data(app.config["ADMIN_DB"], days))

    @app.post("/admin/logout")
    def admin_logout():
        if not hmac.compare_digest(request.form.get("csrf_token", ""), session.get("admin_csrf", "")):
            abort(400)
        session.clear()
        return redirect(url_for("admin_login"))

    return app


app = create_app()

if __name__ == "__main__":
    # Debug mode is OFF unless you deliberately set PIXELVAULT_DEBUG=1.
    app.run(host="127.0.0.1", port=5000, debug=os.environ.get("PIXELVAULT_DEBUG") == "1")
