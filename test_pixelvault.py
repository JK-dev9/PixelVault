"""
test_pixelvault.py - tests for PixelVault.

Stage 1 covers xor_model.py only (the Flask API is tested in Stage 2).

Run from the project folder (PowerShell or any terminal):
    python -m unittest -v

What "image recovered" means in these tests
-------------------------------------------
We compare the decrypted image ARRAY with the original image AS LOADED BY
OPENCV (cv2.imread), using np.array_equal, i.e. every pixel value must match
exactly. This is NOT the same as getting the original FILE back byte for
byte. For example a JPEG is lossy and is decoded to pixels when loaded; the
decrypted result is a PNG with exactly those pixels, not the original JPEG
file. cv2.imread also converts grayscale to 3 channels, drops transparency,
and reduces 16-bit images to 8-bit.
"""

import base64
import os
import tempfile
import unittest

import cv2
import numpy as np

import xor_model as xm


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def original_key(seed, shape):
    """The key array made EXACTLY like your original app.py (global seed)."""
    np.random.seed(seed)
    return np.random.randint(0, 256, shape, dtype=np.uint8)


def random_image(height, width, channels=3, seed=0):
    """A noisy test image. Uses its own RandomState, so the global seed is untouched."""
    rng = np.random.RandomState(seed)
    shape = (height, width, channels) if channels else (height, width)
    return rng.randint(0, 256, shape, dtype=np.uint8)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def rng_state_snapshot():
    state = np.random.get_state()
    return state[1].copy(), state[2]


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class TempDirCase(unittest.TestCase):
    """Gives every test its own temporary folder that is deleted afterwards."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self._counter = 0

    def path(self, name):
        self._counter += 1
        return os.path.join(self.tmp, f"{self._counter}_{name}")

    def save(self, array, name):
        p = self.path(name)
        self.assertTrue(cv2.imwrite(p, array), f"test setup: could not write {name}")
        return p


# ---------------------------------------------------------------------------
# Password / seed validation
# ---------------------------------------------------------------------------

class SeedValidationTests(unittest.TestCase):
    def test_valid_seeds(self):
        cases = [("0", 0), ("42", 42), ("4294967295", 4294967295),
                 ("007", 7), ("0000000005", 5),
                 (0, 0), (123, 123), (2**32 - 1, 2**32 - 1)]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(xm.validate_seed(value), expected)

    def test_invalid_seeds(self):
        bad = [None, "", " ", "-1", "4294967296", "9999999999", "12345678901",
               "1.5", "abc", "1_000", " 5", "5 ", "5\n", "\u0663", "\u0661\u0662\u0663",
               -1, 2**32, 1.5, True, False, [], b"5"]
        for value in bad:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    xm.validate_seed(value)


# ---------------------------------------------------------------------------
# Image tests
# ---------------------------------------------------------------------------

class ImageTests(TempDirCase):

    def roundtrip(self, src_path, seed):
        """hide then reveal; returns (original_loaded, encrypted_loaded, recovered_loaded)."""
        enc = self.path("enc.png")
        dec = self.path("dec.png")
        self.assertTrue(xm.hide_image_logic(src_path, seed, enc))
        self.assertTrue(xm.reveal_image_logic(enc, seed, dec))
        return cv2.imread(src_path), cv2.imread(enc), cv2.imread(dec)

    def assert_exact(self, original, recovered):
        self.assertEqual(original.shape, recovered.shape)
        self.assertEqual(original.dtype, recovered.dtype)
        self.assertTrue(np.array_equal(original, recovered))

    # --- exact recovery -----------------------------------------------------

    def test_roundtrip_exact_many_seeds_and_sizes(self):
        sizes = [(1, 1), (7, 5), (37, 53), (480, 640)]
        seeds = [0, 1, 42, 12345, 2**31, 2**32 - 1, "42", "4294967295"]
        for (h, w) in sizes:
            src = self.save(random_image(h, w), f"src_{h}x{w}.png")
            for seed in seeds:
                with self.subTest(size=(h, w), seed=seed):
                    original, _, recovered = self.roundtrip(src, seed)
                    self.assert_exact(original, recovered)

    def test_encrypted_equals_original_algorithm(self):
        """Encrypted pixels == image XOR the key made by YOUR original seeding code."""
        for seed in [0, 42, 2**32 - 1]:
            with self.subTest(seed=seed):
                src = self.save(random_image(60, 80, seed=seed % 1000), "src.png")
                original, encrypted, _ = self.roundtrip(src, seed)
                expected = original ^ original_key(seed, original.shape)
                self.assertTrue(np.array_equal(encrypted, expected))

    def test_reveal_matches_original_algorithm(self):
        """reveal on a given encrypted PNG == encrypted XOR the original-style key."""
        src = self.save(random_image(50, 40), "enc_input.png")
        out = self.path("revealed.png")
        self.assertTrue(xm.reveal_image_logic(src, 777, out))
        loaded = cv2.imread(src)
        self.assertTrue(np.array_equal(cv2.imread(out), loaded ^ original_key(777, loaded.shape)))

    def test_encrypted_file_is_a_png_and_looks_different(self):
        src = self.save(random_image(64, 64), "src.png")
        enc = self.path("enc.png")
        self.assertTrue(xm.hide_image_logic(src, 5, enc))
        self.assertTrue(read_bytes(enc).startswith(PNG_SIGNATURE))
        self.assertFalse(np.array_equal(cv2.imread(src), cv2.imread(enc)))

    # --- other input formats ------------------------------------------------

    def test_jpeg_input_recovers_pixels_but_not_the_jpeg_file(self):
        source = random_image(90, 120)
        jpg = self.path("photo.jpg")
        self.assertTrue(cv2.imwrite(jpg, source, [cv2.IMWRITE_JPEG_QUALITY, 90]))

        loaded, _, recovered = self.roundtrip(jpg, 2024)

        # Exact match with the image AS LOADED BY OPENCV:
        self.assert_exact(loaded, recovered)
        # ...but JPEG is lossy, so those pixels are not the pre-JPEG pixels:
        self.assertFalse(np.array_equal(source, loaded))
        # ...and the recovered file is a PNG, not the original JPEG bytes:
        dec = self.path("dec2.png")
        enc = self.path("enc2.png")
        xm.hide_image_logic(jpg, 2024, enc)
        xm.reveal_image_logic(enc, 2024, dec)
        self.assertNotEqual(read_bytes(jpg), read_bytes(dec))
        self.assertTrue(read_bytes(dec).startswith(PNG_SIGNATURE))

    def test_bmp_input(self):
        src = self.save(random_image(30, 31), "src.bmp")
        original, _, recovered = self.roundtrip(src, 9)
        self.assert_exact(original, recovered)

    def test_grayscale_input_becomes_three_channels(self):
        src = self.save(random_image(40, 50, channels=None), "gray.png")
        original, _, recovered = self.roundtrip(src, 11)
        self.assertEqual(original.shape, (40, 50, 3))
        self.assert_exact(original, recovered)

    def test_transparent_input_loses_alpha_but_roundtrips(self):
        src = self.save(random_image(40, 50, channels=4), "rgba.png")
        original, _, recovered = self.roundtrip(src, 12)
        self.assertEqual(original.shape, (40, 50, 3))   # alpha dropped by cv2.imread
        self.assert_exact(original, recovered)

    def test_16bit_input_is_reduced_to_8bit_and_roundtrips(self):
        rng = np.random.RandomState(3)
        sixteen = rng.randint(0, 65536, (30, 30, 3), dtype=np.uint16)
        src = self.save(sixteen, "sixteen.png")
        original, _, recovered = self.roundtrip(src, 13)
        self.assertEqual(original.dtype, np.uint8)
        self.assert_exact(original, recovered)

    # --- wrong key and safety -----------------------------------------------

    def test_wrong_key_gives_different_image_without_error(self):
        src = self.save(random_image(64, 64), "src.png")
        enc = self.path("enc.png")
        dec = self.path("dec.png")
        xm.hide_image_logic(src, 100, enc)
        self.assertTrue(xm.reveal_image_logic(enc, 101, dec))   # XOR cannot detect it
        original, recovered = cv2.imread(src), cv2.imread(dec)
        self.assertEqual(original.shape, recovered.shape)
        self.assertFalse(np.array_equal(original, recovered))

    def test_invalid_password_raises_before_touching_files(self):
        src = self.save(random_image(10, 10), "src.png")
        before = read_bytes(src)
        for bad in ["", "-1", "abc", "4294967296", None, "1_0"]:
            with self.subTest(password=bad):
                out = self.path("out.png")
                with self.assertRaises(ValueError):
                    xm.hide_image_logic(src, bad, out)
                with self.assertRaises(ValueError):
                    xm.reveal_image_logic(src, bad, out)
                self.assertFalse(os.path.exists(out))
        self.assertEqual(read_bytes(src), before)

    def test_output_must_be_png(self):
        src = self.save(random_image(10, 10), "src.png")
        for name in ["out.jpg", "out.bmp", "out"]:
            with self.subTest(name=name):
                out = self.path(name)
                with self.assertRaises(ValueError):
                    xm.hide_image_logic(src, 1, out)
                self.assertFalse(os.path.exists(out))

    def test_output_cannot_overwrite_input(self):
        src = self.save(random_image(10, 10), "src.png")
        before = read_bytes(src)
        with self.assertRaises(ValueError):
            xm.hide_image_logic(src, 1, src)
        with self.assertRaises(ValueError):
            xm.reveal_image_logic(src, 1, src)
        self.assertEqual(read_bytes(src), before)

    def test_input_file_is_never_modified(self):
        src = self.save(random_image(20, 20), "src.png")
        before = read_bytes(src)
        self.roundtrip(src, 8)
        self.assertEqual(read_bytes(src), before)

    def test_missing_or_corrupt_input_returns_false(self):
        out = self.path("out.png")
        self.assertFalse(xm.hide_image_logic(os.path.join(self.tmp, "nope.png"), 1, out))
        self.assertFalse(xm.reveal_image_logic(os.path.join(self.tmp, "nope.png"), 1, out))
        fake = self.path("fake.png")
        with open(fake, "wb") as f:
            f.write(b"this is not an image")
        self.assertFalse(xm.hide_image_logic(fake, 1, out))
        self.assertFalse(xm.reveal_image_logic(fake, 1, out))
        self.assertFalse(os.path.exists(out))

    def test_global_random_state_is_not_touched(self):
        src = self.save(random_image(20, 20), "src.png")
        np.random.seed(999)
        before = rng_state_snapshot()
        self.roundtrip(src, 5)
        after = rng_state_snapshot()
        self.assertTrue(np.array_equal(before[0], after[0]))
        self.assertEqual(before[1], after[1])


# ---------------------------------------------------------------------------
# Text tests
# ---------------------------------------------------------------------------

SAMPLES = {
    "english": "Hello, World!",
    "arabic": "\u0645\u0631\u062d\u0628\u0627 \u0628\u0627\u0644\u0639\u0627\u0644\u0645",
    "urdu": "\u0627\u0644\u0633\u0644\u0627\u0645 \u0639\u0644\u06cc\u06a9\u0645\u060c \u0622\u067e \u06a9\u06cc\u0633\u06d2 \u06c1\u06cc\u06ba\u061f",
    "chinese": "\u4f60\u597d\uff0c\u4e16\u754c",
    "japanese": "\u3053\u3093\u306b\u3061\u306f\u4e16\u754c",
    "korean": "\uc548\ub155\ud558\uc138\uc694 \uc138\uacc4",
    "russian": "\u041f\u0440\u0438\u0432\u0435\u0442, \u043c\u0438\u0440!",
    "hindi": "\u0928\u092e\u0938\u094d\u0924\u0947 \u0926\u0941\u0928\u093f\u092f\u093e",
    "greek": "\u0393\u03b5\u03b9\u03ac \u03c3\u03bf\u03c5 \u039a\u03cc\u03c3\u03bc\u03b5",
    "emoji": "\U0001F30D\U0001F510\u2705",
    "emoji_zwj_and_skin_tone": "\U0001F468\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466 \U0001F3F3\uFE0F\u200D\U0001F308 \U0001F44D\U0001F3FD",
    "combining_marks": "e\u0301 vs \u00e9",
    "whitespace": "line1\nline2\r\n\ttabbed   spaces ",
    "null_character": "a\x00b",
    "single_char": "x",
    "mixed": "PixelVault \U0001F510: \u0645\u0631\u062d\u0628\u0627, \u4f60\u597d, \u041f\u0440\u0438\u0432\u0435\u0442, \u3053\u3093\u306b\u3061\u306f!",
}


class TextTests(unittest.TestCase):

    # --- key bytes ----------------------------------------------------------

    def test_key_is_uint8_with_requested_length_and_deterministic(self):
        for n in [1, 2, 3, 100, 100001]:
            with self.subTest(length=n):
                key = xm.make_text_key(42, n)
                self.assertEqual(key.dtype, np.uint8)
                self.assertEqual(key.shape, (n,))
                self.assertTrue(np.array_equal(key, xm.make_text_key(42, n)))

    def test_key_matches_original_style_seeding(self):
        for seed in [0, 1, 42, 12345, 2**31, 2**32 - 1]:
            with self.subTest(seed=seed):
                self.assertTrue(np.array_equal(xm.make_text_key(seed, 1000),
                                               original_key(seed, 1000)))

    def test_known_answer_values_guard_against_numpy_changes(self):
        """If a future NumPy changed the generator, old ciphertexts would break; this would fail."""
        self.assertEqual(xm.make_text_key(42, 8).tolist(), [102, 220, 225, 95, 179, 61, 234, 203])
        self.assertEqual(xm.make_text_key(0, 8).tolist(), [172, 10, 127, 140, 47, 170, 196, 151])
        self.assertEqual(xm.make_text_key(2**32 - 1, 8).tolist(), [163, 105, 254, 24, 34, 65, 146, 28])
        self.assertEqual(xm.encrypt_text("Hello", 42), "LrmNM9w=")
        self.assertEqual(xm.decrypt_text("LrmNM9w=", 42), "Hello")
        self.assertEqual(xm.encrypt_text("Hi \U0001F30D", 7), "55mo41tovw==")

    # --- exact recovery -----------------------------------------------------

    def test_roundtrip_exact_unicode_samples(self):
        for name, text in SAMPLES.items():
            for seed in [0, 42, 2**32 - 1]:
                with self.subTest(sample=name, seed=seed):
                    cipher = xm.encrypt_text(text, seed)
                    recovered = xm.decrypt_text(cipher, seed)
                    self.assertEqual(recovered, text)
                    self.assertEqual(recovered.encode("utf-8"), text.encode("utf-8"))

    def test_no_unicode_normalisation(self):
        composed, decomposed = "\u00e9", "e\u0301"
        self.assertNotEqual(composed, decomposed)
        self.assertEqual(xm.decrypt_text(xm.encrypt_text(composed, 3), 3), composed)
        self.assertEqual(xm.decrypt_text(xm.encrypt_text(decomposed, 3), 3), decomposed)

    def test_roundtrip_long_text(self):
        for text in ["x" * 100_000,
                     "The quick brown fox \U0001F98A \u062c\u0645\u0644\u0629 \u0637\u0648\u064a\u0644\u0629 \u65e5\u672c\u8a9e\n" * 30_000]:
            with self.subTest(chars=len(text)):
                self.assertEqual(xm.decrypt_text(xm.encrypt_text(text, 2**32 - 1), 2**32 - 1), text)

    def test_ciphertext_format_and_independent_reference(self):
        """Compare with a from-scratch calculation: UTF-8 bytes XOR original-style key, Base64."""
        for name, text in SAMPLES.items():
            with self.subTest(sample=name):
                seed = 31337
                data = text.encode("utf-8")
                key = original_key(seed, len(data)).tolist()
                expected = base64.b64encode(bytes(d ^ k for d, k in zip(data, key))).decode("ascii")
                cipher = xm.encrypt_text(text, seed)
                self.assertEqual(cipher, expected)
                self.assertTrue(cipher.isascii())
                self.assertEqual(len(base64.b64decode(cipher, validate=True)), len(data))

    def test_same_input_same_output_different_seed_different_output(self):
        self.assertEqual(xm.encrypt_text("Hello world", 1), xm.encrypt_text("Hello world", 1))
        self.assertNotEqual(xm.encrypt_text("Hello world", 1), xm.encrypt_text("Hello world", 2))

    def test_pasted_base64_with_spaces_and_newlines_works(self):
        cipher = xm.encrypt_text(SAMPLES["mixed"], 77)
        messy = "  " + "\n".join(cipher[i:i + 8] for i in range(0, len(cipher), 8)) + " \r\n"
        self.assertEqual(xm.decrypt_text(messy, 77), SAMPLES["mixed"])

    # --- wrong key and bad input -------------------------------------------

    def test_wrong_key_never_returns_the_original(self):
        text = "Hello world, this is a test message."
        cipher = xm.encrypt_text(text, 42)
        for wrong in range(0, 300):
            if wrong == 42:
                continue
            with self.subTest(wrong_seed=wrong):
                try:
                    result = xm.decrypt_text(cipher, wrong)
                except ValueError:
                    continue            # usual case: not valid UTF-8
                self.assertNotEqual(result, text)   # rare case: readable-looking garbage

    def test_invalid_password_rejected(self):
        for bad in ["", "-1", "abc", "4294967296", None, "1_0", True]:
            with self.subTest(password=bad):
                with self.assertRaises(ValueError):
                    xm.encrypt_text("hello", bad)
                with self.assertRaises(ValueError):
                    xm.decrypt_text("LrmNM9w=", bad)

    def test_empty_and_non_string_text_rejected(self):
        for bad in ["", None, 123, b"bytes", ["a"]]:
            with self.subTest(text=bad):
                with self.assertRaises(ValueError):
                    xm.encrypt_text(bad, 1)

    def test_lone_surrogate_rejected(self):
        with self.assertRaises(ValueError):
            xm.encrypt_text("bad \ud800 text", 1)

    def test_invalid_base64_rejected(self):
        for bad in ["not base64!!", "abc", "", "   ", "\n", None, 123, "LrmNM9w=$"]:
            with self.subTest(cipher=bad):
                with self.assertRaises(ValueError):
                    xm.decrypt_text(bad, 42)

    def test_global_random_state_is_not_touched(self):
        np.random.seed(999)
        before = rng_state_snapshot()
        xm.decrypt_text(xm.encrypt_text("hello \U0001F30D", 5), 5)
        after = rng_state_snapshot()
        self.assertTrue(np.array_equal(before[0], after[0]))
        self.assertEqual(before[1], after[1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
