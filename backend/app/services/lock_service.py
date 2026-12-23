from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

from app.config import get_settings

try:
    import redis as redis_lib
except ImportError:  # pragma: no cover
    redis_lib = None


class AccountLockManager:
    """
    Single-flight lock per account to prevent concurrent logins or duplicate UA1Goc appeals.
    Uses Redis distributed lock when REDIS_URL is configured and reachable; falls back to
    in-process threading.Lock otherwise.
    """

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._local_locks: dict[int, threading.Lock] = {}
        self._redis = None
        settings = get_settings()
        if settings.redis_url and redis_lib is not None:
            try:
                client = redis_lib.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2)
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    def _get_local_lock(self, account_id: int) -> threading.Lock:
        with self._guard:
            lock = self._local_locks.get(account_id)
            if lock is None:
                lock = threading.Lock()
                self._local_locks[account_id] = lock
            return lock

    @contextmanager
    def acquire(self, account_id: int, timeout_seconds: int = 900) -> Iterator[bool]:
        if self._redis is not None:
            rlock = self._redis.lock(f"antigravity:account_lock:{account_id}", timeout=timeout_seconds, blocking=False)
            acquired = bool(rlock.acquire(blocking=False))
            try:
                yield acquired
            finally:
                if acquired:
                    try:
                        rlock.release()
                    except Exception:
                        pass
            return

        local_lock = self._get_local_lock(account_id)
        acquired = local_lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                local_lock.release()


_lock_manager: AccountLockManager | None = None


def get_lock_manager() -> AccountLockManager:
    global _lock_manager
    if _lock_manager is None:
        _lock_manager = AccountLockManager()
    return _lock_manager
