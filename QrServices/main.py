import os
import logging
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, JSONResponse
from pydantic import BaseModel, Field

from rate_limiter import RateLimiter
from utils import is_valid_url, generate_qr_code, build_cache_key, TTLCache

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("qr_service.main")

RATE_LIMIT_CAPACITY = int(os.getenv("RATE_LIMIT_CAPACITY", "5"))
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "600"))
CLEANUP_INTERVAL_SECONDS = int(os.getenv("CLEANUP_INTERVAL_SECONDS", "120"))
DEFAULT_BOX_SIZE = int(os.getenv("QR_DEFAULT_BOX_SIZE", "10"))
DEFAULT_BORDER = int(os.getenv("QR_DEFAULT_BORDER", "4"))

app = FastAPI(
    title="Marketing Platform QR Code Service",
    description="Generates PNG QR codes from urls, with rate limiting and caching.",
    version="2.0.0",
)

rate_limiter = RateLimiter(capacity=RATE_LIMIT_CAPACITY, window_seconds=RATE_LIMIT_WINDOW_SECONDS)
qr_cache = TTLCache(ttl_seconds=CACHE_TTL_SECONDS)


class QRRequest(BaseModel):
    url: str = Field(...)
    box_size: int = Field(default=DEFAULT_BOX_SIZE, ge=1, le=50)
    border: int = Field(default=DEFAULT_BORDER, ge=0, le=20)
    fill_color: str = Field(default="black")
    back_color: str = Field(default="white")
    error_correction: str = Field(default="L", pattern="^(L|M|Q|H)$")


def get_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        first_ip = forwarded_for.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client:
        return request.client.host
    return "unknown"


@app.on_event("startup")
def start_background_cleanup():
    def cleanup_loop():
        while True:
            time.sleep(CLEANUP_INTERVAL_SECONDS)
            try:
                qr_cache.cleanup_expired()
                rate_limiter.cleanup_stale_buckets()
            except Exception as exc:
                logger.error("Background cleanup failed: %s", exc)

    thread = threading.Thread(target=cleanup_loop, daemon=True)
    thread.start()


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "cache_size": qr_cache.size(),
        "active_rate_limit_buckets": len(rate_limiter.buckets),
    }


@app.post("/generate")
def generate_qr(payload: QRRequest, request: Request):
    client_ip = get_client_ip(request)

    if not rate_limiter.allow_request(client_ip):
        stats = rate_limiter.get_bucket_stats(client_ip)
        retry_after_seconds = max(1, int(stats["retry_after"]))
        return JSONResponse(
            status_code=429,
            content={
                "error": "rate_limit_exceeded",
                "message": "Too many requests. Please slow down and try again later.",
                "retry_after_seconds": retry_after_seconds,
            },
            headers={"Retry-After": str(retry_after_seconds)},
        )

    url = payload.url

    if not is_valid_url(url):
        raise HTTPException(
            status_code=400,
            detail="Invalid URL provided. URL must start with http:// or https:// and include a valid host.",
        )

    cache_key = build_cache_key(
        url=url,
        box_size=payload.box_size,
        border=payload.border,
        fill_color=payload.fill_color,
        back_color=payload.back_color,
        error_correction=payload.error_correction,
    )

    cached_png = qr_cache.get(cache_key)
    if cached_png is not None:
        return Response(content=cached_png, media_type="image/png")

    try:
        png_bytes = generate_qr_code(
            url=url,
            box_size=payload.box_size,
            border=payload.border,
            fill_color=payload.fill_color,
            back_color=payload.back_color,
            error_correction=payload.error_correction,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to generate QR code.")

    qr_cache.set(cache_key, png_bytes)
    stats = rate_limiter.get_bucket_stats(client_ip)

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"X-RateLimit-Remaining": str(stats["remaining"])},
    )
