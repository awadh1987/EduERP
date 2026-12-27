"""Dual-Mode Live Virtual Classroom VideoProviderAdapter.

Supports BOTH:
1. Self-hosted Jitsi (`JITSI_SELF_HOSTED`) hosted on `meet.<BASE_DOMAIN>` read
   strictly from environment configuration (never hardcoded), returning embedded
   iframe configuration for in-portal classrooms.
2. External HTTPS conferencing providers (`ZOOM`, `GOOGLE_MEET`, `MS_TEAMS`,
   `CUSTOM_URL`, plus legacy aliases `JITSI`, `TEAMS`, `BIGBLUEBUTTON`, `CUSTOM_WEBRTC`),
   validating URLs against strict HTTPS & provider host allowlists while rejecting
   `javascript:`, `data:`, `file:`, credentials, and loopback/private/metadata targets.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

SUPPORTED_VIDEO_PROVIDERS: frozenset[str] = frozenset(
    {
        "JITSI_EMBED",
        "JITSI_SELF_HOSTED",
        "JITSI",
        "ZOOM",
        "GOOGLE_MEET",
        "MS_TEAMS",
        "TEAMS",
        "BIGBLUEBUTTON",
        "CUSTOM_WEBRTC",
        "CUSTOM_URL",
    }
)

EXTERNAL_PROVIDER_HOST_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "ZOOM": ("zoom.us",),
    "GOOGLE_MEET": ("meet.google.com",),
    "MS_TEAMS": ("teams.microsoft.com", "teams.live.com"),
    "TEAMS": ("teams.microsoft.com", "teams.live.com"),
}

_SAFE_ROOM_TOKEN_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
DEFAULT_PUBLIC_JITSI_DOMAIN = "meet.jit.si"


@dataclass(frozen=True)
class LiveSessionJoinPayload:
    mode: str  # EMBED | EXTERNAL_LINK
    provider: str
    launch_url: str
    embed_config: dict[str, Any] | None


def _host_matches_allowlist(host: str, allowed_domains: tuple[str, ...]) -> bool:
    norm = host.lower().rstrip(".")
    for domain in allowed_domains:
        if norm == domain or norm.endswith(f".{domain}"):
            return True
    return False


def _extract_valid_public_host(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    if "://" in cleaned:
        cleaned = urlparse(cleaned).hostname or ""
    cleaned = cleaned.strip("/").lstrip(".")
    if not cleaned or not _DOMAIN_RE.match(cleaned):
        raise ValueError(
            "Jitsi domain must be a valid public hostname (e.g. meet.jit.si or meet.example.edu)."
        )
    if cleaned in {"localhost", "localhost.localdomain"} or cleaned.endswith((".local", ".internal")):
        raise ValueError("Jitsi domain cannot be localhost or an internal domain.")
    return cleaned


class VideoProviderAdapter:
    """Stateless adapter resolving launch URLs & embed configs for live classrooms."""

    @staticmethod
    def resolve_jitsi_domain(base_domain: str | None = None) -> str:
        # 1. Explicit base_domain argument (used by unit tests & explicit caller overrides)
        if base_domain is not None:
            raw_domain = _extract_valid_public_host(base_domain)
            return raw_domain if raw_domain.startswith("meet.") else f"meet.{raw_domain}"

        # 2. Explicit self-hosted Jitsi host configured via JITSI_BASE_URL or JITSI_DOMAIN
        configured_jitsi = (
            os.getenv("JITSI_BASE_URL", "").strip()
            or os.getenv("JITSI_DOMAIN", "").strip()
        )
        if configured_jitsi:
            return _extract_valid_public_host(configured_jitsi)

        # 3. Safe public Jitsi fallback when no dedicated self-hosted Jitsi server is configured
        #    (prevents routing iframes to wildcard Next.js `meet.<BASE_DOMAIN>` 404 pages).
        fallback = os.getenv("DEFAULT_PUBLIC_JITSI_DOMAIN", DEFAULT_PUBLIC_JITSI_DOMAIN).strip()
        return _extract_valid_public_host(fallback or DEFAULT_PUBLIC_JITSI_DOMAIN)

    @classmethod
    def build_jitsi_self_hosted_url(
        cls,
        *,
        tenant_slug: str,
        room_key: str,
        base_domain: str | None = None,
    ) -> tuple[str, str, str]:
        """Returns `(jitsi_domain, room_name, launch_url)` for `https://<jitsi_domain>/<room>`."""
        jitsi_domain = cls.resolve_jitsi_domain(base_domain)
        safe_slug = _SAFE_ROOM_TOKEN_RE.sub("-", tenant_slug.strip().lower()).strip("-") or "school"
        safe_room = _SAFE_ROOM_TOKEN_RE.sub("-", room_key.strip().lower()).strip("-")
        if not safe_room:
            raise ValueError("room_key must contain at least one alphanumeric character.")
        room_name = f"{safe_slug}-{safe_room}"[:120]
        return jitsi_domain, room_name, f"https://{jitsi_domain}/{room_name}"

    @classmethod
    def validate_external_url(cls, provider: str, raw_url: str) -> str:
        """Strictly validates external meeting URLs (HTTPS-only, anti-XSS, anti-SSRF, host allowlist)."""
        norm_provider = (provider or "").strip().upper()
        if norm_provider not in SUPPORTED_VIDEO_PROVIDERS:
            raise ValueError(f"Unsupported video provider: {provider!r}")

        url = (raw_url or "").strip()
        lower_url = url.lower()
        if not url or lower_url.startswith(("javascript:", "data:", "vbscript:", "file:", "blob:")):
            raise ValueError("Unsafe URL scheme rejected; only https:// meeting links are permitted.")
        if any(ch in url for ch in ("\x00", "\r", "\n")):
            raise ValueError("Meeting URL contains forbidden control characters.")

        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("External meeting URL must use https:// with a valid hostname.")
        if parsed.username or parsed.password:
            raise ValueError("Meeting URL must not embed credentials.")

        host = parsed.hostname.lower().rstrip(".")
        if (
            host in {"localhost", "localhost.localdomain", "169.254.169.254", "metadata.google.internal"}
            or host.endswith(".local")
            or host.endswith(".internal")
        ):
            raise ValueError("Loopback, metadata, and internal hostnames are forbidden.")

        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError("Private, loopback, and reserved IP addresses are forbidden.")
        except ValueError as exc:
            if "forbidden" in str(exc):
                raise

        allowed_domains = EXTERNAL_PROVIDER_HOST_ALLOWLIST.get(norm_provider)
        if allowed_domains and not _host_matches_allowlist(host, allowed_domains):
            raise ValueError(
                f"Provider {norm_provider} requires an HTTPS URL hosted on {', '.join(allowed_domains)}."
            )

        return url

    @classmethod
    def prepare_session_url(
        cls,
        *,
        provider: str,
        meeting_url: str | None,
        tenant_slug: str,
        room_key: str,
        base_domain: str | None = None,
    ) -> str:
        """Resolves and validates the canonical meeting URL stored on `lms_live_sessions`."""
        norm_provider = (provider or "").strip().upper()
        if norm_provider not in SUPPORTED_VIDEO_PROVIDERS:
            raise ValueError(f"Unsupported video provider: {provider!r}")

        if norm_provider in {"JITSI_SELF_HOSTED", "JITSI_EMBED"}:
            has_explicit_jitsi_env = bool(
                os.getenv("JITSI_BASE_URL", "").strip() or os.getenv("JITSI_DOMAIN", "").strip()
            )
            if base_domain is None and not has_explicit_jitsi_env and meeting_url and meeting_url.strip().startswith("https://"):
                validated = cls.validate_external_url("CUSTOM_URL", meeting_url)
                host = (urlparse(validated).hostname or "").lower()
                app_base = (os.getenv("BASE_DOMAIN", "").strip().lower().lstrip("."))
                if not app_base or (host != app_base and not host.endswith(f".{app_base}")):
                    return validated
            _, _, generated_url = cls.build_jitsi_self_hosted_url(
                tenant_slug=tenant_slug,
                room_key=room_key,
                base_domain=base_domain,
            )
            return generated_url

        if not meeting_url:
            raise ValueError(f"meeting_url is required for external provider {norm_provider}.")
        return cls.validate_external_url(norm_provider, meeting_url)

    @classmethod
    def build_join_payload(
        cls,
        *,
        provider: str,
        meeting_url: str,
        tenant_slug: str,
        session_id: str,
        title_en: str,
        title_ar: str,
        user_display_name: str,
        is_moderator: bool,
        base_domain: str | None = None,
        host_controls: dict[str, Any] | None = None,
    ) -> LiveSessionJoinPayload:
        """Builds the structured join response returned by `GET/POST /api/v1/lms/live-sessions/{id}/join`."""
        norm_provider = (provider or "").strip().upper()
        controls = host_controls or {}
        if norm_provider in {"JITSI_SELF_HOSTED", "JITSI_EMBED", "JITSI"}:
            parsed = urlparse(meeting_url or "")
            raw_room = (parsed.path or "").lstrip("/").split("#")[0].strip()
            room_name = raw_room or f"{tenant_slug}-{session_id[:12]}"

            has_explicit_jitsi_env = bool(
                os.getenv("JITSI_BASE_URL", "").strip() or os.getenv("JITSI_DOMAIN", "").strip()
            )
            app_base = os.getenv("BASE_DOMAIN", "").strip().lower().lstrip(".")

            if base_domain is not None:
                jitsi_domain = cls.resolve_jitsi_domain(base_domain)
            elif has_explicit_jitsi_env:
                jitsi_domain = cls.resolve_jitsi_domain(None)
            elif parsed.scheme == "https" and parsed.hostname:
                cand_host = parsed.hostname.lower().rstrip(".")
                is_app_wildcard = bool(app_base) and (
                    cand_host == app_base or cand_host.endswith(f".{app_base}")
                )
                if not is_app_wildcard:
                    try:
                        jitsi_domain = _extract_valid_public_host(cand_host)
                    except ValueError:
                        jitsi_domain = cls.resolve_jitsi_domain(None)
                else:
                    jitsi_domain = cls.resolve_jitsi_domain(None)
            else:
                jitsi_domain = cls.resolve_jitsi_domain(None)

            external_open_url = f"https://{jitsi_domain}/{room_name}"
            mute_on_entry = bool(controls.get("mute_on_entry", True))
            allow_chat = bool(controls.get("allow_chat", True))
            allow_screen_share = bool(controls.get("allow_screen_share", True))
            lobby_enabled = bool(controls.get("lobby", False))
            record_session = bool(controls.get("record_session", False))
            start_audio_muted = (not is_moderator) and mute_on_entry
            embed_url = (
                f"{external_open_url}"
                f"#config.prejoinPageEnabled={'true' if lobby_enabled else 'false'}"
                f"&config.startWithAudioMuted={'true' if start_audio_muted else 'false'}"
                f"&config.disableDeepLinking=true"
            )
            toolbar_buttons = ["microphone", "camera", "raisehand", "tileview", "fullscreen", "hangup"]
            if allow_chat:
                toolbar_buttons.append("chat")
            if allow_screen_share or is_moderator:
                toolbar_buttons.append("desktop")
            if is_moderator:
                toolbar_buttons.extend(["participants-pane", "security", "mute-everyone"])
                if record_session:
                    toolbar_buttons.append("recording")
            return LiveSessionJoinPayload(
                mode="EMBED",
                provider=norm_provider,
                launch_url=embed_url,
                embed_config={
                    "domain": jitsi_domain,
                    "room_name": room_name,
                    "embed_url": embed_url,
                    "external_open_url": external_open_url,
                    "subject_en": title_en,
                    "subject_ar": title_ar,
                    "user_display_name": user_display_name,
                    "is_moderator": is_moderator,
                    "host_controls": {
                        "lobby": lobby_enabled,
                        "mute_on_entry": mute_on_entry,
                        "allow_screen_share": allow_screen_share,
                        "allow_chat": allow_chat,
                        "record_session": record_session,
                    },
                    "config_overwrite": {
                        "startWithAudioMuted": start_audio_muted,
                        "startWithVideoMuted": not is_moderator,
                        "disableDeepLinking": True,
                        "prejoinPageEnabled": lobby_enabled,
                        "toolbarButtons": toolbar_buttons,
                    },
                    "iframe_allow": "camera; microphone; fullscreen; display-capture; autoplay; clipboard-write",
                },
            )

        validated_url = cls.validate_external_url(norm_provider, meeting_url)
        return LiveSessionJoinPayload(
            mode="EXTERNAL_LINK",
            provider=norm_provider,
            launch_url=validated_url,
            embed_config=None,
        )
