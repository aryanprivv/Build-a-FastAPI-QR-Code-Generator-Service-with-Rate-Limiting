import io
import time
import hashlib
import logging
from threading import Lock
from urllib.parse import urlparse

import qrcode
from qrcode.constants import ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q, ERROR_CORRECT_H

logger = logging.getLogger("qr_service.utils")

ERROR_CORRECTION_MAP = {
    "L": ERROR_CORRECT_L,
    "M": ERROR_CORRECT_M,
    "Q": ERROR_CORRECT_Q,
    "H": ERROR_CORRECT_H,
}


def is_valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        if not parsed.netloc:
            return False
        if len(url) > 2048:
            return False
        return True
    except Exception:
        return False


def generate_qr_code(
    url: str,
    box_size: int = 10,
    border: int = 4,
    fill_color: str = "black",
    back_color: str = "white",
    error_correction: str = "L",
) -> bytes:
    correction_level = ERROR_CORRECTION_MAP.get(error_correction.upper(), ERROR_CORRECT_L)

    qr = qrcode.QRCode(
        version=1,
        error_correction=correction_level,
        box_size=box_size,
        border=border,
    )
    qr.add_data(url)
    qr.make(fit=True)

    image = qr.make_image(fill_color=fill_color, back_color=back_color)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def build_cache_key(url: str, box_size: int, border: int, fill_color: str,
                     back_color: str, error_correction: str) -> str:
    raw_key = f"{url}|{box_size}|{border}|{fill_color}|{back_color}|{error_correction}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class TTLCache:
    def __init__(self, ttl_seconds: int = 600):
        self.ttl_seconds = ttl_seconds
        self.store = {}
        self.lock = Lock()

    def get(self, key: str):
        with self.lock:
            entry = self.store.get(key)
            if entry is None:
                return None
            value, stored_at = entry
            if time.time() - stored_at > self.ttl_seconds:
                del self.store[key]
                return None
            return value

    def set(self, key: str, value):
        with self.lock:
            self.store[key] = (value, time.time())

    def cleanup_expired(self):
        now = time.time()
        with self.lock:
            expired_keys = [key for key, (value, stored_at) in self.store.items() if now - stored_at > self.ttl_seconds]
            for key in expired_keys:
                del self.store[key]

    def size(self) -> int:
        with self.lock:
            return len(self.store)
