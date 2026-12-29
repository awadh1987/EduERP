"""Server-Side Bilingual Neural TTS Engine (`ar-YE` / `ar-SA` / `en-US`) — Phase P17.1.

Provides a resilient multi-provider neural speech synthesis cascade:
  - Speech Text Normalizer & mandatory Pre-Egress PII Scrubber (`prepare_text_for_tts`)
  - Dialect-aware voice selection (`ar-YE`, `ar-SA`, `en-US`; FEMALE/MALE)
  - Tier 1: `edge-tts` authentic neural voices (`audio/mpeg`)
  - Tier 2: Gemini Native Audio TTS (`gemini-2.5-flash-preview-tts`, PCM16 -> RIFF `audio/wav`)
  - Strict `EDGE_OLLAMA_ONLY` air-gap guardrail (blocks external cloud TTS egress)
  - Redis binary audio cache (`ai:tts:v1:{voice_id}:{sha256(normalized_text)}`, TTL 3600s)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import wave
from dataclasses import dataclass, field
from typing import Literal

from app.core.tenancy import redis_client
from app.modules.ai.privacy_and_guardrails import redact_pii_before_egress
from app.modules.ai.providers import AIRoutingPolicy

logger = logging.getLogger("eduerp.ai.tts")

# Public alias expected by callers/tests
redact_pii = redact_pii_before_egress

TTS_CACHE_TTL_SECONDS = 3600
TTS_MAX_CHARS = 1600
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts").strip() or "gemini-2.5-flash-preview-tts"

EDGE_TTS_VOICES: dict[tuple[str, str], str] = {
    ("ar-YE", "FEMALE"): "ar-YE-MaryamNeural",
    ("ar-YE", "MALE"): "ar-YE-SalehNeural",
    ("ar-SA", "FEMALE"): "ar-SA-ZariyahNeural",
    ("ar-SA", "MALE"): "ar-SA-HamedNeural",
    ("en-US", "FEMALE"): "en-US-AriaNeural",
    ("en-US", "MALE"): "en-US-GuyNeural",
}

GEMINI_TTS_VOICES: dict[str, str] = {
    "FEMALE": "Aoede",
    "MALE": "Puck",
}

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.|/)[^\)]+\)")
_RAW_URL_RE = re.compile(r"(?:https?://\S+|www\.\S+)", re.IGNORECASE)
_TABLE_SEP_LINE_RE = re.compile(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$", re.MULTILINE)
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•▪▸►◆◇]|\d+[.)])\s+", re.MULTILINE)
_EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]"
)
_REDACTED_TOKEN_RE = re.compile(r"\[REDACTED_[A-Z_]+\]")
_PCM_RATE_RE = re.compile(r"rate=(\d+)", re.IGNORECASE)


@dataclass(frozen=True)
class PreparedTTSText:
    text: str
    detected_language: Literal["ar", "en"]
    pii_redacted_count: int
    redacted_categories: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TTSResult:
    audio_bytes: bytes
    mime_type: str
    provider: str
    voice: str
    dialect: str
    cache_status: Literal["HIT", "MISS"]
    normalized_text: str
    pii_redacted_count: int


class TTSEdgeOnlyError(PermissionError):
    """Raised when tenant routing policy EDGE_OLLAMA_ONLY forbids external cloud TTS egress."""


class TTSSynthesisError(RuntimeError):
    """Raised when all server-side neural TTS providers fail."""


def _detect_language(text: str, locale_hint: str | None = None) -> Literal["ar", "en"]:
    ar_count = len(_ARABIC_CHAR_RE.findall(text))
    lat_count = len(_LATIN_CHAR_RE.findall(text))
    if ar_count >= 2 or (ar_count > 0 and lat_count == 0):
        return "ar"
    if lat_count > 0:
        return "en"
    if locale_hint and locale_hint.lower().startswith("ar"):
        return "ar"
    return "en"


def _truncate_at_sentence_boundary(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    window = text[:max_chars]
    min_cut = int(max_chars * 0.55)
    best_idx = -1
    for sep in (".", "!", "?", "؟", "؛", "،"):
        idx = window.rfind(sep)
        if idx >= min_cut and idx > best_idx:
            best_idx = idx
    if best_idx != -1:
        return window[: best_idx + 1].strip()
    space_idx = window.rfind(" ")
    if space_idx >= min_cut:
        return window[:space_idx].strip()
    return window.strip()


def prepare_text_for_tts(
    raw_text: str,
    *,
    locale_hint: str | None = None,
    enforce_pii_redaction: bool = True,
    max_chars: int = TTS_MAX_CHARS,
) -> PreparedTTSText:
    """Scrubs PII, strips Markdown/symbols/URLs, normalizes abbreviations, and caps length."""
    if not raw_text:
        return PreparedTTSText(text="", detected_language="en", pii_redacted_count=0, redacted_categories=[])

    # 1. Mandatory PII redaction BEFORE stripping URLs or Markdown so emails/phones/IDs are always caught
    redaction_count = 0
    redacted_categories: list[str] = []
    text = raw_text
    if enforce_pii_redaction:
        pii_res = redact_pii(text)
        text = pii_res.sanitized_text
        redaction_count = pii_res.redaction_count
        redacted_categories = list(pii_res.redacted_categories)

    # 2. Strip Markdown blocks, links, raw URLs, table borders, headings, bullets & emojis
    text = _FENCED_CODE_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _RAW_URL_RE.sub(" ", text)
    text = _TABLE_SEP_LINE_RE.sub(" ", text)
    text = _HEADING_RE.sub("", text)
    text = _BLOCKQUOTE_RE.sub("", text)
    text = _BULLET_PREFIX_RE.sub("", text)
    text = _EMOJI_RE.sub(" ", text)

    # Strip emphasis / inline code markers without reading symbol names aloud
    for token in ("**", "__", "~~", "`", "*"):
        text = text.replace(token, "")

    # 3. Detect script language after noise cleanup
    lang = _detect_language(text, locale_hint=locale_hint)

    # 4. Replace redaction placeholders with natural spoken wording
    placeholder_spoken = "بيانات محمية" if lang == "ar" else "redacted"
    text = _REDACTED_TOKEN_RE.sub(placeholder_spoken, text)

    # 5. Convert markdown table pipes into natural pauses
    pipe_sep = "، " if lang == "ar" else ", "
    text = re.sub(r"\s*\|\s*", pipe_sep, text)

    # 6. Expand common domain abbreviations & currencies naturally
    if lang == "ar":
        text = re.sub(r"\bP(\d+)\s*[–\-]\s*P(\d+)\b", r"المراحل من \1 إلى \2", text)
        text = re.sub(r"\bP(\d+(?:\.\d+)?)\b", r"المرحلة \1", text)
        text = re.sub(r"\bUSD\b", "دولار أمريكي", text, flags=re.IGNORECASE)
        text = re.sub(r"\bYER\b", "ريال يمني", text, flags=re.IGNORECASE)
        text = re.sub(r"\bSAR\b", "ريال سعودي", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"\1 بالمئة", text)
        text = text.replace("%", " بالمئة ")
        text = re.sub(r"\bKPIs?\b", "مؤشرات الأداء", text, flags=re.IGNORECASE)
        text = re.sub(r"\bGPA\b", "المعدل التراكمي", text, flags=re.IGNORECASE)
        text = re.sub(r"\bERP\b", "نظام الإدارة", text, flags=re.IGNORECASE)
        text = re.sub(r"\bPDF\b", "ملف بي دي إف", text, flags=re.IGNORECASE)
        text = re.sub(r"\bPII\b", "البيانات الشخصية", text, flags=re.IGNORECASE)
        text = re.sub(r"\bRBAC\b", "الصلاحيات", text, flags=re.IGNORECASE)
        text = re.sub(r"\bLMS\b", "نظام التعلم الإلكتروني", text, flags=re.IGNORECASE)
    else:
        text = re.sub(r"\bP(\d+)\s*[–\-]\s*P(\d+)\b", r"phases \1 to \2", text)
        text = re.sub(r"\bP(\d+(?:\.\d+)?)\b", r"phase \1", text)
        text = re.sub(r"\bUSD\b", "US dollars", text, flags=re.IGNORECASE)
        text = re.sub(r"\bYER\b", "Yemeni rials", text, flags=re.IGNORECASE)
        text = re.sub(r"\bSAR\b", "Saudi riyals", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"\1 percent", text)
        text = text.replace("%", " percent ")

    # 7. Clean stray UI characters & collapse newlines into natural pauses
    text = text.replace("↗", " ").replace("•", "، " if lang == "ar" else ", ")
    line_sep = "، " if lang == "ar" else ". "
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            continue
        if lines and not lines[-1].endswith((".", "!", "?", "؟", "؛", "،", ",", ":")):
            lines[-1] = lines[-1] + line_sep
        lines.append(line)
    text = " ".join(lines)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?:،\s*){2,}", "، ", text)
    text = re.sub(r"(?:,\s*){2,}", ", ", text)
    text = re.sub(r"^\s*[،,.:;]+\s*", "", text).strip()

    # 8. Cap cleanly at sentence boundary
    safe_cap = max(64, int(max_chars))
    text = _truncate_at_sentence_boundary(text, safe_cap)

    return PreparedTTSText(
        text=text,
        detected_language=lang,
        pii_redacted_count=redaction_count,
        redacted_categories=redacted_categories,
    )


def resolve_tts_dialect(text: str, dialect: str | None = None) -> Literal["ar-YE", "ar-SA", "en-US"]:
    """Auto-detects Arabic vs English script and honors caller dialect preference safely."""
    ar_count = len(_ARABIC_CHAR_RE.findall(text or ""))
    lat_count = len(_LATIN_CHAR_RE.findall(text or ""))
    has_arabic = ar_count > 0
    pure_english = not has_arabic and lat_count >= 2

    if dialect is None:
        return "ar-YE" if has_arabic else "en-US"

    norm = dialect.strip()
    if norm in ("ar-YE", "ar-SA"):
        if pure_english:
            return "en-US"
        return norm  # type: ignore[return-value]
    if norm == "en-US":
        # Prevent edge-tts en-US voices from failing with NoAudioReceived on Arabic script
        if ar_count >= 2 or (has_arabic and ar_count >= lat_count):
            return "ar-YE"
        return "en-US"
    return "ar-YE" if has_arabic else "en-US"


def _is_valid_mp3(data: bytes) -> bool:
    if len(data) < 512:
        return False
    if data[:3] == b"ID3":
        return True
    return data[0] == 0xFF and (data[1] & 0xE0) == 0xE0


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """Wraps raw 16-bit signed linear PCM audio in a standard RIFF/WAVE header."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


async def _synthesize_edge_tts(text: str, voice: str, timeout_sec: float = 12.0) -> tuple[bytes, str, str, str]:
    import edge_tts

    async def _collect() -> bytes:
        comm = edge_tts.Communicate(text=text, voice=voice)
        audio_buf = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                audio_buf.extend(chunk["data"])
        return bytes(audio_buf)

    audio_bytes = await asyncio.wait_for(_collect(), timeout=timeout_sec)
    if not _is_valid_mp3(audio_bytes):
        raise RuntimeError(f"edge-tts returned invalid/short audio ({len(audio_bytes)} bytes) for voice {voice}")
    return audio_bytes, "audio/mpeg", "edge-tts", voice


def _gemini_tts_sync(text: str, voice_name: str, api_key: str) -> tuple[bytes, str]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=GEMINI_TTS_MODEL,
        contents=text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                )
            ),
        ),
    )
    candidates = getattr(resp, "candidates", None) or []
    for cand in candidates:
        content = getattr(cand, "content", None)
        for part in getattr(content, "parts", None) or []:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                raw_data = inline.data
                if isinstance(raw_data, str):
                    raw_data = base64.b64decode(raw_data)
                mime_raw = str(getattr(inline, "mime_type", "") or "audio/L16;rate=24000")
                mime_lower = mime_raw.lower()
                if "audio/l16" in mime_lower or "audio/pcm" in mime_lower:
                    rate_match = _PCM_RATE_RE.search(mime_raw)
                    sample_rate = int(rate_match.group(1)) if rate_match else 24000
                    return _pcm16_to_wav(bytes(raw_data), sample_rate=sample_rate, channels=1), "audio/wav"
                base_mime = mime_raw.split(";", 1)[0].strip() or "audio/wav"
                return bytes(raw_data), base_mime
    raise RuntimeError("Gemini TTS returned no inline audio data.")


async def _synthesize_gemini_tts(text: str, voice_gender: str, timeout_sec: float = 22.0) -> tuple[bytes, str, str, str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured for Gemini TTS fallback.")
    voice_name = GEMINI_TTS_VOICES.get(voice_gender, "Aoede")
    audio_bytes, mime_type = await asyncio.wait_for(
        asyncio.to_thread(_gemini_tts_sync, text, voice_name, api_key),
        timeout=timeout_sec,
    )
    if len(audio_bytes) < 512:
        raise RuntimeError(f"Gemini TTS returned short audio ({len(audio_bytes)} bytes).")
    return audio_bytes, mime_type, "gemini-tts", voice_name


def build_tts_cache_key(voice_id: str, normalized_text: str, tenant_id: str = "global") -> str:
    safe_tenant = (tenant_id or "global").strip().lower()
    digest = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
    return f"ai:tts:v1:{safe_tenant}:{voice_id}:{digest}"


async def synthesize_speech(
    *,
    text: str,
    dialect: str | None = None,
    voice_gender: str = "FEMALE",
    routing_policy: AIRoutingPolicy | str | None = None,
    enforce_pii_redaction: bool = True,
    tenant_id: str = "global",
) -> TTSResult:
    """Synthesizes bilingual neural audio with air-gap enforcement, PII redaction, Redis cache & cascade."""
    policy_str = str(getattr(routing_policy, "value", routing_policy) or "").strip().upper()
    if policy_str == AIRoutingPolicy.EDGE_OLLAMA_ONLY.value:
        raise TTSEdgeOnlyError("EDGE_LOCAL_TTS_ONLY")

    prepared = prepare_text_for_tts(
        text,
        locale_hint=dialect,
        enforce_pii_redaction=enforce_pii_redaction,
        max_chars=TTS_MAX_CHARS,
    )
    if not prepared.text:
        raise ValueError("No speakable text provided.")

    resolved_dialect = resolve_tts_dialect(prepared.text, dialect=dialect)
    resolved_gender = "MALE" if (voice_gender or "").strip().upper() == "MALE" else "FEMALE"
    voice_id = EDGE_TTS_VOICES[(resolved_dialect, resolved_gender)]
    cache_key = build_tts_cache_key(voice_id, prepared.text, tenant_id=tenant_id)

    # Redis Binary Audio Cache (base64 JSON envelope because redis_client uses decode_responses=True)
    try:
        cached_raw = await redis_client.get(cache_key)
        if cached_raw:
            envelope = json.loads(cached_raw)
            audio_b64 = envelope.get("audio_b64")
            if isinstance(audio_b64, str) and audio_b64:
                audio_bytes = base64.b64decode(audio_b64)
                if len(audio_bytes) >= 512:
                    return TTSResult(
                        audio_bytes=audio_bytes,
                        mime_type=str(envelope.get("mime_type") or "audio/mpeg"),
                        provider=str(envelope.get("provider") or "edge-tts"),
                        voice=str(envelope.get("voice") or voice_id),
                        dialect=str(envelope.get("dialect") or resolved_dialect),
                        cache_status="HIT",
                        normalized_text=prepared.text,
                        pii_redacted_count=prepared.pii_redacted_count,
                    )
    except Exception as exc:
        logger.warning("TTS Redis cache read failed (continuing to live synthesis): %s", exc)

    # Multi-Provider Cascade: Tier 1 (edge-tts) -> Tier 2 (Gemini Native Audio TTS)
    errors: list[str] = []
    synth_tuple: tuple[bytes, str, str, str] | None = None

    try:
        synth_tuple = await _synthesize_edge_tts(prepared.text, voice_id)
    except Exception as exc:
        errors.append(f"edge-tts: {exc}")
        logger.warning("Tier 1 edge-tts failed (%s); falling back to Gemini TTS.", exc)

    if synth_tuple is None:
        try:
            synth_tuple = await _synthesize_gemini_tts(prepared.text, resolved_gender)
        except Exception as exc:
            errors.append(f"gemini-tts: {exc}")
            logger.error("Tier 2 Gemini TTS failed: %s", exc)

    if synth_tuple is None:
        raise TTSSynthesisError("All neural TTS providers failed: " + " | ".join(errors))

    audio_bytes, mime_type, provider_name, actual_voice = synth_tuple

    # Persist into Redis cache (TTL 3600s)
    try:
        envelope = {
            "mime_type": mime_type,
            "provider": provider_name,
            "voice": actual_voice,
            "dialect": resolved_dialect,
            "audio_b64": base64.b64encode(audio_bytes).decode("ascii"),
        }
        await redis_client.setex(cache_key, TTS_CACHE_TTL_SECONDS, json.dumps(envelope))
    except Exception as exc:
        logger.warning("TTS Redis cache write failed: %s", exc)

    return TTSResult(
        audio_bytes=audio_bytes,
        mime_type=mime_type,
        provider=provider_name,
        voice=actual_voice,
        dialect=resolved_dialect,
        cache_status="MISS",
        normalized_text=prepared.text,
        pii_redacted_count=prepared.pii_redacted_count,
    )
