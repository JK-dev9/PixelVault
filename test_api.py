"""
test_api.py - tests for the Flask website API (Stage 2).

Run everything (Stage 1 + Stage 2) from the project folder:
    python -m unittest -v
"""

import io
import os
import tempfile
import time
import unittest

import cv2
import numpy as np

import app as pixelvault
import xor_model as xm

SAMPLES = ["Hello, World!", "\u0627\u0644\u0633\u0644\u0627\u0645 \u0639\u0644\u06cc\u06a9\u0645\u060c \u0622\u067e \u06a9\u06cc\u0633\u06d2 \u06c1\u06cc\u06ba\u061f",
           "\u0645\u0631\u062d\u0628\u0627", "\U0001F30D\U0001F510\u2705",
           "\U0001F468\u200D\U0001F469\u200D\U0001F467 \u4f60\u597d \u041f\u0440\u0438\u0432\u0435\u0442", "a\x00b", "   "]


def png_bytes(h=40, w=50, seed=0, ext=".png"):
    rng = np.random.RandomState(seed)
    ok, buf = cv2.imencode(ext, rng.randint(0, 256, (h, w, 3), dtype=np.uint8))
    assert ok
    return buf.tobytes()


class ApiCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.up = os.path.join(tmp.name, "uploads")
        self.out = os.path.join(tmp.name, "outputs")
        self.app = pixelvault.create_app({"TESTING": True, "UPLOAD_DIR": self.up, "OUTPUT_DIR": self.out})
        self.client = self.app.test_client()
        _get = self.client.get       # buffered=True: no unclosed-file warnings
        self.client.get = lambda *a, **k: _get(*a, buffered=True, **k)

    def post_image(self, action, data, password="42", name="pic.png"):
        form = {"password": password}
        if data is not None:
            form["image"] = (io.BytesIO(data), name)
        return self.client.post(f"/api/image/{action}", data=form, content_type="multipart/form-data")

    def post_text(self, action, text, password="42"):
        return self.client.post(f"/api/text/{action}", json={"text": text, "password": password})

    def decode(self, raw):
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


class PageTests(ApiCase):
    def test_pages_and_static_files(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        for word in ("PixelVault", "How It Works", "About", "not secure encryption", "Base64 is encoding"):
            self.assertIn(word, html)
        for path in ("/static/css/style.css", "/static/js/script.js"):
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_debug_is_off_by_default(self):
        self.assertFalse(self.app.debug)
        self.assertFalse(pixelvault.app.debug)

    def test_unknown_api_route_returns_json(self):
        r = self.client.get("/api/nope")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(r.get_json()["ok"])

    def test_get_on_post_endpoint_returns_json_405(self):
        r = self.client.get("/api/text/encrypt")
        self.assertEqual(r.status_code, 405)
        self.assertIn("error", r.get_json())


class ImageApiTests(ApiCase):
    def test_encrypt_then_decrypt_through_api_recovers_pixels(self):
        original = png_bytes(60, 80, seed=3)
        enc = self.post_image("encrypt", original, password="12345")
        self.assertEqual(enc.status_code, 200)
        info = enc.get_json()
        self.assertTrue(info["ok"])
        self.assertEqual((info["width"], info["height"]), (80, 60))
        encrypted = self.client.get(info["url"])
        self.assertEqual(encrypted.mimetype, "image/png")
        self.assertTrue(encrypted.data.startswith(b"\x89PNG"))
        self.assertFalse(np.array_equal(self.decode(encrypted.data), self.decode(original)))

        dec = self.post_image("decrypt", encrypted.data, password="12345")
        self.assertEqual(dec.status_code, 200)
        restored = self.client.get(dec.get_json()["url"])
        self.assertTrue(np.array_equal(self.decode(restored.data), self.decode(original)))

    def test_api_matches_the_xor_engine_exactly(self):
        original = png_bytes(30, 30, seed=9)
        info = self.post_image("encrypt", original, password="777").get_json()
        via_api = self.decode(self.client.get(info["url"]).data)
        src = os.path.join(self.up, "..", "direct_src.png")
        dst = os.path.join(self.up, "..", "direct_out.png")
        open(src, "wb").write(original)
        self.assertTrue(xm.hide_image_logic(src, "777", dst))
        self.assertTrue(np.array_equal(via_api, cv2.imread(dst)))

    def test_jpeg_bmp_webp_uploads_work(self):
        for ext in (".jpg", ".bmp", ".webp"):
            with self.subTest(ext=ext):
                r = self.post_image("encrypt", png_bytes(20, 25, ext=ext), name="x" + ext)
                self.assertEqual(r.status_code, 200, r.get_json())

    def test_wrong_password_gives_different_image_not_error(self):
        original = png_bytes(32, 32)
        enc = self.client.get(self.post_image("encrypt", original, "1").get_json()["url"]).data
        dec = self.post_image("decrypt", enc, "2")
        self.assertEqual(dec.status_code, 200)
        wrong = self.decode(self.client.get(dec.get_json()["url"]).data)
        self.assertFalse(np.array_equal(wrong, self.decode(original)))

    def test_uploads_are_deleted_and_outputs_use_uuid_names(self):
        names = set()
        for _ in range(3):
            info = self.post_image("encrypt", png_bytes()).get_json()
            names.add(info["url"])
        self.assertEqual(len(names), 3)                       # never overwritten
        self.assertEqual(os.listdir(self.up), [])             # temp uploads removed
        for url in names:
            self.assertRegex(url, r"^/outputs/[0-9a-f]{32}\.png$")

    def test_failed_requests_leave_no_files_behind(self):
        self.post_image("encrypt", b"this is not an image")
        self.post_image("encrypt", png_bytes(), password="abc")
        self.assertEqual(os.listdir(self.up), [])
        self.assertEqual(os.listdir(self.out), [])

    def test_download_link_sets_attachment(self):
        info = self.post_image("encrypt", png_bytes()).get_json()
        r = self.client.get(info["download_url"])
        self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertIn("pixelvault_result.png", r.headers["Content-Disposition"])

    def test_invalid_passwords_rejected(self):
        for bad in ["", "abc", "-1", "1.5", "4294967296", "1_000", " 5", "\u0663"]:
            with self.subTest(password=bad):
                r = self.post_image("encrypt", png_bytes(), password=bad)
                self.assertEqual(r.status_code, 400)
                self.assertIn("Password", r.get_json()["error"])

    def test_missing_file_and_bad_files(self):
        self.assertEqual(self.post_image("encrypt", None).status_code, 400)
        r = self.post_image("encrypt", png_bytes(), name="pic.gif")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Unsupported", r.get_json()["error"])
        r = self.post_image("decrypt", b"not an image at all", name="fake.png")
        self.assertEqual(r.status_code, 400)
        self.assertIn("could not be read", r.get_json()["error"])
        self.assertEqual(self.post_image("encrypt", b"", name="empty.png").status_code, 400)

    def test_oversized_upload_rejected(self):
        just_over = b"0" * (10 * 1024 * 1024 + 1)
        r = self.post_image("encrypt", just_over)
        self.assertEqual(r.status_code, 413)
        self.assertIn("10 MB", r.get_json()["error"])
        way_over = b"0" * (13 * 1024 * 1024)
        r = self.post_image("encrypt", way_over)
        self.assertEqual(r.status_code, 413)
        self.assertFalse(r.get_json()["ok"])

    def test_more_than_25_megapixels_rejected(self):
        ok, buf = cv2.imencode(".png", np.zeros((5100, 5100, 3), np.uint8))   # 26.01 MP, tiny file
        self.assertTrue(ok)
        self.assertLess(len(buf), 10 * 1024 * 1024)
        r = self.post_image("encrypt", buf.tobytes())
        self.assertEqual(r.status_code, 413)
        self.assertIn("25 megapixels", r.get_json()["error"])
        self.assertEqual(os.listdir(self.up), [])

    def test_output_route_rejects_bad_names_and_expires(self):
        for name in ["../app.py", "abc.png", "x" * 32 + ".png", "..%2fapp.py"]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get("/outputs/" + name).status_code, 404)
        info = self.post_image("encrypt", png_bytes()).get_json()
        path = os.path.join(self.out, os.path.basename(info["url"]))
        old = time.time() - 2 * 3600
        os.utime(path, (old, old))
        r = self.client.get(info["url"])
        self.assertEqual(r.status_code, 404)
        self.assertFalse(os.path.exists(path))          # cleanup removed it

    def test_fresh_outputs_survive_cleanup(self):
        info = self.post_image("encrypt", png_bytes()).get_json()
        self.post_text("encrypt", "trigger cleanup")
        self.assertEqual(self.client.get(info["url"]).status_code, 200)

    def test_check_paths_uses_normalised_absolute_paths(self):
        here = os.path.abspath("same.png")
        for variant in [here, os.path.join(os.path.dirname(here), ".", "same.png"),
                        os.path.join(os.path.dirname(here), "sub", "..", "same.png"), "same.png"]:
            with self.subTest(variant=variant):
                with self.assertRaises(ValueError):
                    xm._check_paths(here, variant)
        xm._check_paths("a.png", "b.png")   # different files: fine


class TextApiTests(ApiCase):
    def test_roundtrip_unicode_samples(self):
        for text in SAMPLES:
            with self.subTest(text=text):
                enc = self.post_text("encrypt", text, "2024")
                self.assertEqual(enc.status_code, 200)
                cipher = enc.get_json()["result"]
                self.assertEqual(cipher, xm.encrypt_text(text, 2024))
                dec = self.post_text("decrypt", cipher, "2024")
                self.assertEqual(dec.get_json()["result"], text)

    def test_known_answer(self):
        self.assertEqual(self.post_text("encrypt", "Hello", "42").get_json()["result"], "LrmNM9w=")
        self.assertEqual(self.post_text("decrypt", "LrmNM9w=", "42").get_json()["result"], "Hello")

    def test_numeric_json_password_and_messy_base64(self):
        r = self.client.post("/api/text/encrypt", json={"text": "Hello", "password": 42})
        self.assertEqual(r.get_json()["result"], "LrmNM9w=")
        r = self.post_text("decrypt", "  LrmN\nM9w=  ", "42")
        self.assertEqual(r.get_json()["result"], "Hello")

    def test_length_limit(self):
        self.assertEqual(self.post_text("encrypt", "x" * 100_000).status_code, 200)
        r = self.post_text("encrypt", "x" * 100_001)
        self.assertEqual(r.status_code, 413)
        self.assertIn("100,000", r.get_json()["error"])
        long_emoji = "\U0001F30D" * 100_000                         # worst case for Base64 size
        cipher = self.post_text("encrypt", long_emoji).get_json()["result"]
        self.assertEqual(self.post_text("decrypt", cipher).get_json()["result"], long_emoji)

    def test_invalid_input(self):
        cases = [
            ("encrypt", "", "42"), ("encrypt", "hi", ""), ("encrypt", "hi", "abc"),
            ("encrypt", "hi", "4294967296"), ("encrypt", "hi", True), ("encrypt", "hi", None),
            ("encrypt", 123, "42"), ("encrypt", None, "42"), ("encrypt", "bad \ud800 text", "42"),
            ("decrypt", "not base64!!", "42"), ("decrypt", "abc", "42"), ("decrypt", "", "42"),
            ("decrypt", "LrmNM9w=", "-1"),
        ]
        for action, text, pw in cases:
            with self.subTest(action=action, text=text, password=pw):
                r = self.post_text(action, text, pw)
                self.assertEqual(r.status_code, 400)
                self.assertFalse(r.get_json()["ok"])
                self.assertTrue(r.get_json()["error"])

    def test_non_json_and_wrong_shape_bodies(self):
        r = self.client.post("/api/text/encrypt", data="hello", content_type="text/plain")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/text/encrypt", json=["a", "list"])
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/text/encrypt", data="{broken", content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_wrong_password_usually_reports_an_error_never_the_original(self):
        text = "Hello world, this is a test message."
        cipher = self.post_text("encrypt", text, "42").get_json()["result"]
        for wrong in ("1", "2", "3", "99"):
            r = self.post_text("decrypt", cipher, wrong)
            if r.status_code == 200:
                self.assertNotEqual(r.get_json()["result"], text)
            else:
                self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
