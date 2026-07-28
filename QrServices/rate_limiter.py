import time
import logging
from threading import Lock

logger = logging.getLogger("qr_service.rate_limiter")


class TokenBucket:
    def __init__(self, capacity: int, refill_rate: float):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = float(capacity)
        self.last_refill_time = time.time()
        self.lock = Lock()

    def _refill(self):
        now = time.time()
        elapsed_seconds = now - self.last_refill_time
        tokens_to_add = elapsed_seconds * self.refill_rate
        if tokens_to_add > 0:
            self.tokens = min(self.capacity, self.tokens + tokens_to_add)
            self.last_refill_time = now

    def consume(self, tokens_needed: int = 1) -> bool:
        with self.lock:
            self._refill()
            if self.tokens >= tokens_needed:
                self.tokens -= tokens_needed
                return True
            return False

    def tokens_remaining(self) -> int:
        with self.lock:
            self._refill()
            return int(self.tokens)

    def seconds_until_next_token(self) -> float:
        with self.lock:
            self._refill()
            if self.tokens >= 1:
                return 0.0
            tokens_needed = 1 - self.tokens
            return tokens_needed / self.refill_rate


class RateLimiter:
    def __init__(self, capacity: int = 5, window_seconds: int = 60):
        self.capacity = capacity
        self.refill_rate = capacity / window_seconds
        self.buckets = {}
        self.lock = Lock()
        self.last_seen = {}

    def _get_bucket(self, client_ip: str) -> TokenBucket:
        with self.lock:
            if client_ip not in self.buckets:
                self.buckets[client_ip] = TokenBucket(self.capacity, self.refill_rate)
            self.last_seen[client_ip] = time.time()
            return self.buckets[client_ip]

    def allow_request(self, client_ip: str) -> bool:
        bucket = self._get_bucket(client_ip)
        return bucket.consume(1)

    def get_bucket_stats(self, client_ip: str):
        bucket = self._get_bucket(client_ip)
        return {
            "remaining": bucket.tokens_remaining(),
            "retry_after": bucket.seconds_until_next_token(),
        }

    def cleanup_stale_buckets(self, max_idle_seconds: int = 3600):
        now = time.time()
        with self.lock:
            stale_ips = [ip for ip, seen_at in self.last_seen.items() if now - seen_at > max_idle_seconds]
            for ip in stale_ips:
                self.buckets.pop(ip, None)
                self.last_seen.pop(ip, None)
