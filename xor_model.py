"""
xor_model.py - the XOR engine of PixelVault.

Part 1 - IMAGE: your original hide_image_logic / reveal_image_logic.
         The algorithm is unchanged: seed -> random key array the same shape
         as the image -> XOR. Every line I changed or added is marked
         with "NEW" or "was:" so you can compare with your original app.py.

Part 2 - TEXT: a NEW feature (it was not in the original project).
         It reuses the same idea: seed -> random bytes -> XOR.

IMPORTANT: this is an educational demo. XOR with a seeded random generator
is NOT secure encryption.
"""

import base64
import binascii
import os

# NEW: ask OpenCV to refuse images above 25 megapixels. This must be set
# before cv2 is imported; it protects the website from "decompression bombs".
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(25_000_000))

import cv2
import numpy as np

MAX_SEED = 2**32 - 1  # 4294967295, the largest seed NumPy accepts


# ---------------------------------------------------------------------------
# Shared helpers (NEW)
# ---------------------------------------------------------------------------

def validate_seed(pas):
    """Return the password as an int from 0 to 2**32-1, or raise ValueError.

    Your original code did int(pas), which also accepts things like "1_000",
    " 5 " or Arabic-Indic digits, and crashed on negative or huge numbers.
    Here only plain ASCII digits (or an int) are accepted.
    """
    message = "Password must be a whole number from 0 to 4294967295 (digits only)."
    if isinstance(pas, bool) or not isinstance(pas, (str, int)):
        raise ValueError(message)
    if isinstance(pas, str):
        # isascii() rejects digits from other scripts; the length check stops
        # absurdly long digit strings before we try to convert them.
        if not (pas.isascii() and pas.isdigit()) or len(pas) > 10:
            raise ValueError(message)
        pas = int(pas)
    if not 0 <= pas <= MAX_SEED:
        raise ValueError(message)
    return pas


def _check_paths(input_path, output_path):
    """Output must be a .png and must never be the input file itself."""
    if not os.fspath(output_path).lower().endswith(".png"):
        raise ValueError("Output file must end with .png (PNG is lossless).")
    # NEW: normcase() makes the comparison case-insensitive on Windows
    # (C:\\A.png == c:\\a.png); on Linux/macOS it leaves the path unchanged.
    same = (os.path.normcase(os.path.abspath(os.fspath(input_path)))
            == os.path.normcase(os.path.abspath(os.fspath(output_path))))
    if same:
        raise ValueError("Output file must not be the same as the input file.")


# ---------------------------------------------------------------------------
# Part 1 - IMAGE (your original model, minimally adapted)
# ---------------------------------------------------------------------------

def hide_image_logic(img_path, pas, output_path):
    pas = validate_seed(pas)                        # NEW: check the password first
    _check_paths(img_path, output_path)             # NEW: PNG output, never overwrite input
    img = cv2.imread(os.fspath(img_path))
    if img is None:
        return False

    rng = np.random.RandomState(pas)                # was: np.random.seed(int(pas))
    key = rng.randint(0, 256, img.shape, dtype=np.uint8)   # was: np.random.randint(...)
    hidden = img ^ key

    return bool(cv2.imwrite(os.fspath(output_path), hidden))  # was: imwrite(...); return True


def reveal_image_logic(filename, pas, output_path):
    pas = validate_seed(pas)                        # NEW
    _check_paths(filename, output_path)             # NEW
    hidden = cv2.imread(os.fspath(filename))
    if hidden is None:
        return False

    original_shape = hidden.shape
    rng = np.random.RandomState(pas)                # was: np.random.seed(int(pas))
    key = rng.randint(0, 256, original_shape, dtype=np.uint8)  # was: np.random.randint(...)

    revealed = hidden ^ key
    return bool(cv2.imwrite(os.fspath(output_path), revealed))  # was: imwrite(...); return True


# ---------------------------------------------------------------------------
# Part 2 - TEXT (NEW feature, same seeded-XOR idea)
# ---------------------------------------------------------------------------

def make_text_key(pas, length):
    """`length` pseudo-random bytes (dtype uint8) from the numeric seed."""
    rng = np.random.RandomState(validate_seed(pas))
    return rng.randint(0, 256, length, dtype=np.uint8)


def encrypt_text(text, pas):
    """text -> UTF-8 bytes -> XOR with key bytes -> Base64 string."""
    pas = validate_seed(pas)
    if not isinstance(text, str) or text == "":
        raise ValueError("Text must not be empty.")
    try:
        data = np.frombuffer(text.encode("utf-8"), dtype=np.uint8)
    except UnicodeEncodeError:
        raise ValueError("Text contains characters that cannot be encoded as UTF-8.") from None

    key = make_text_key(pas, data.size)
    cipher = data ^ key
    return base64.b64encode(cipher.tobytes()).decode("ascii")


def decrypt_text(cipher_b64, pas):
    """Base64 string -> bytes -> XOR with the same key bytes -> UTF-8 text."""
    pas = validate_seed(pas)
    if not isinstance(cipher_b64, str):
        raise ValueError("Encrypted text must be a string.")

    # Copy-pasted Base64 often contains spaces or line breaks; drop them.
    cleaned = "".join(cipher_b64.split())
    if cleaned == "":
        raise ValueError("Encrypted text must not be empty.")
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Encrypted text is not valid Base64.") from None

    data = np.frombuffer(raw, dtype=np.uint8)
    key = make_text_key(pas, data.size)
    plain = (data ^ key).tobytes()
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError:
        # XOR cannot tell us for sure that the key was wrong, but a wrong key
        # usually produces bytes that are not valid UTF-8.
        raise ValueError(
            "Could not turn the result into text. The password may be wrong, "
            "or this is not text encrypted by PixelVault."
        ) from None
