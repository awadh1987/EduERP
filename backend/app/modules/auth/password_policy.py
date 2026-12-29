"""Password Strength Policy, Anti-Enumeration Reset Tokens & Rate Limiting Helpers (Phase E7.1)."""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections import defaultdict
from typing import Any

DEFAULT_THEME_PREFERENCE = "obsidian-midnight"
ALLOWED_THEME_PREFERENCES: frozenset[str] = frozenset(
    {
        "obsidian-glass",
        "crystal-light-glass",
        "aurora-slate-glass",
        "pearl-sand-glass",
        "obsidian-midnight",
        "classic-light",
        "executive-slate",
        "warm-sand",
        "porcelain-daylight",
        "emerald-sanctuary",
        "high-contrast-slate",
        "system",
    }
)

PASSWORD_RESET_TTL_MINUTES = 15
FORGOT_PASSWORD_RATE_LIMIT_MAX = 5
FORGOT_PASSWORD_RATE_WINDOW_SECONDS = 15 * 60
LOGIN_RATE_LIMIT_MAX = 10
LOGIN_RATE_WINDOW_SECONDS = 5 * 60
DISCOVER_LOGIN_RATE_LIMIT_MAX = 10
DISCOVER_LOGIN_RATE_WINDOW_SECONDS = 5 * 60
RESET_OTP_RATE_LIMIT_MAX = 5
RESET_OTP_RATE_WINDOW_SECONDS = 15 * 60

DEFAULT_PASSWORD_MIN_LENGTH = 8
PLATFORM_ADMIN_PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128

_COMMON_WEAK_PASSWORDS: frozenset[str] = frozenset(
    {
        "password",
        "password123",
        "12345678",
        "123456789",
        "qwerty123",
        "admin123",
        "school123",
        "welcome1",
        "letmein1!",
    }
)

GENERIC_FORGOT_PASSWORD_MESSAGE_EN = (
    "If an active account matches that identifier, password reset instructions have been queued."
)
GENERIC_FORGOT_PASSWORD_MESSAGE_AR = (
    "إذا كان هناك حساب نشط يطابق المعرّف المدخل، فقد تم إرسال تعليمات إعادة تعيين كلمة المرور."
)


def resolve_password_locale(
    accept_language: str | None = None,
    locale: str | None = None,
    *,
    default: str = "en",
) -> str:
    """Resolves `'ar'` or `'en'` from an explicit `locale` param or HTTP `Accept-Language` header."""
    for candidate in (locale, accept_language):
        if not candidate or not isinstance(candidate, str):
            continue
        first_tag = candidate.split(",")[0].split(";")[0].strip().lower()
        if first_tag.startswith("ar"):
            return "ar"
        if first_tag.startswith("en"):
            return "en"
    return "ar" if (default or "en").strip().lower().startswith("ar") else "en"


def evaluate_password_rules(
    password: str,
    *,
    min_length: int = DEFAULT_PASSWORD_MIN_LENGTH,
) -> dict[str, bool]:
    """Returns per-rule boolean checks for strong password compliance."""
    is_str = isinstance(password, str)
    return {
        "min_length": is_str and len(password) >= min_length,
        "max_length": is_str and len(password) <= PASSWORD_MAX_LENGTH,
        "not_common": is_str and password.strip().lower() not in _COMMON_WEAK_PASSWORDS,
        "has_upper": is_str and bool(re.search(r"[A-Z]", password)),
        "has_lower": is_str and bool(re.search(r"[a-z]", password)),
        "has_digit": is_str and bool(re.search(r"[0-9]", password)),
        "has_symbol": is_str and bool(re.search(r"[^A-Za-z0-9\s]", password)),
    }


def validate_theme_preference(theme: str | None) -> str:
    """Validates `theme_preference` against the allowlist (defaults to `obsidian-midnight`)."""
    if theme is None:
        return DEFAULT_THEME_PREFERENCE
    cleaned = theme.strip().lower()
    if cleaned not in ALLOWED_THEME_PREFERENCES:
        raise ValueError(
            f"Unsupported theme_preference '{theme}'. Allowed: {sorted(ALLOWED_THEME_PREFERENCES)}"
        )
    return cleaned


def validate_strong_password(
    password: str,
    *,
    locale: str = "en",
    min_length: int = DEFAULT_PASSWORD_MIN_LENGTH,
) -> None:
    """Enforces strong password policy with localized Arabic/English error messages."""
    is_ar = resolve_password_locale(locale=locale, default="en") == "ar"

    if not isinstance(password, str) or len(password) < min_length:
        raise ValueError(
            f"يجب أن تتكون كلمة المرور من {min_length} أحرف على الأقل."
            if is_ar
            else f"Password must be at least {min_length} characters long."
        )
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(
            f"يجب ألا تتجاوز كلمة المرور {PASSWORD_MAX_LENGTH} حرفاً."
            if is_ar
            else f"Password must not exceed {PASSWORD_MAX_LENGTH} characters."
        )
    if password.strip().lower() in _COMMON_WEAK_PASSWORDS:
        raise ValueError(
            "كلمة المرور شائعة جداً. يرجى اختيار كلمة مرور أقوى."
            if is_ar
            else "Password is too common. Choose a stronger passphrase."
        )
    if not re.search(r"[A-Z]", password):
        raise ValueError(
            "يجب أن تحتوي كلمة المرور على حرف إنجليزي كبير واحد على الأقل (A-Z)."
            if is_ar
            else "Password must contain at least one uppercase letter (A-Z)."
        )
    if not re.search(r"[a-z]", password):
        raise ValueError(
            "يجب أن تحتوي كلمة المرور على حرف إنجليزي صغير واحد على الأقل (a-z)."
            if is_ar
            else "Password must contain at least one lowercase letter (a-z)."
        )
    if not re.search(r"[0-9]", password):
        raise ValueError(
            "يجب أن تحتوي كلمة المرور على رقم واحد على الأقل (0-9)."
            if is_ar
            else "Password must contain at least one digit (0-9)."
        )
    if not re.search(r"[^A-Za-z0-9\s]", password):
        raise ValueError(
            "يجب أن تحتوي كلمة المرور على رمز خاص واحد على الأقل (مثل !@#%$)."
            if is_ar
            else "Password must contain at least one special symbol."
        )


def hash_reset_secret(raw_value: str) -> str:
    """Returns deterministic SHA-256 hex digest for storing single-use reset tokens/OTPs."""
    return hashlib.sha256(raw_value.strip().encode("utf-8")).hexdigest()


def generate_reset_token_and_otp() -> tuple[str, str, str, str]:
    """Generates `(raw_token, token_hash, raw_otp_6_digits, otp_hash)` using CSPRNG."""
    raw_token = secrets.token_urlsafe(32)
    raw_otp = f"{secrets.randbelow(1_000_000):06d}"
    return raw_token, hash_reset_secret(raw_token), raw_otp, hash_reset_secret(raw_otp)


def build_generic_forgot_password_response(locale: str = "ar") -> dict[str, Any]:
    """Returns an identical HTTP 200 payload regardless of account existence (anti-enumeration)."""
    return {
        "status": "ok",
        "message": (
            GENERIC_FORGOT_PASSWORD_MESSAGE_EN
            if (locale or "ar").lower().startswith("en")
            else GENERIC_FORGOT_PASSWORD_MESSAGE_AR
        ),
        "expires_in_minutes": PASSWORD_RESET_TTL_MINUTES,
    }


def build_bilingual_reset_notification(
    *,
    locale: str,
    full_name_en: str,
    full_name_ar: str,
    raw_token: str,
    raw_otp: str,
    host_base_url: str,
    expires_minutes: int = PASSWORD_RESET_TTL_MINUTES,
) -> tuple[str, str]:
    """Builds bilingual `(subject, body)` with reset link & 6-digit OTP for `notification_outbox`."""
    reset_link = f"{host_base_url.rstrip('/')}/login?reset_token={raw_token}"
    if (locale or "ar").lower().startswith("en"):
        subject = "Password Reset Instructions"
        body = (
            f"Hello {full_name_en}, use the one-time verification code {raw_otp} or open "
            f"{reset_link} within {expires_minutes} minutes to reset your password."
        )
        return subject, body

    subject = "تعليمات إعادة تعيين كلمة المرور"
    body = (
        f"مرحباً {full_name_ar}، استخدم رمز التحقق لمرة واحدة {raw_otp} أو افتح الرابط "
        f"{reset_link} خلال {expires_minutes} دقيقة لإعادة تعيين كلمة المرور."
    )
    return subject, body


class SlidingWindowRateLimiter:
    """In-process sliding window rate limiter (complementing Redis in production)."""

    def __init__(
        self,
        max_requests: int = FORGOT_PASSWORD_RATE_LIMIT_MAX,
        window_seconds: int = FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def check_and_record(self, key: str, now_ts: float | None = None) -> tuple[bool, int]:
        """Returns `(allowed, remaining_attempts)` for `key`."""
        now = time.time() if now_ts is None else now_ts
        cutoff = now - self.window_seconds
        bucket = [ts for ts in self._hits[key] if ts > cutoff]
        if len(bucket) >= self.max_requests:
            self._hits[key] = bucket
            return False, 0
        bucket.append(now)
        self._hits[key] = bucket
        return True, max(0, self.max_requests - len(bucket))

    def reset(self) -> None:
        self._hits.clear()


async def check_redis_rate_limit(
    redis_client: Any,
    key: str,
    max_requests: int,
    window_seconds: int,
    fallback_limiter: SlidingWindowRateLimiter | None = None,
) -> tuple[bool, int]:
    """Atomic Redis fixed-window rate limiter with in-process fallback when Redis is unavailable."""
    namespaced_key = f"rl:{key}"
    try:
        count = int(await redis_client.incr(namespaced_key))
        if count == 1:
            await redis_client.expire(namespaced_key, int(window_seconds))
        if count > max_requests:
            return False, 0
        return True, max(0, max_requests - count)
    except Exception:
        if fallback_limiter is not None:
            return fallback_limiter.check_and_record(key)
        return True, max_requests
