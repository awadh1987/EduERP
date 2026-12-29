"""Dual-Engine AI Provider Abstraction: Gemini (google-genai) & Self-Hosted Ollama (Phase E5).

Implements:
  - BaseAIProvider interface
  - GeminiAdapter (google-genai SDK, env-sourced GEMINI_API_KEY / Vertex config, multimodal OCR, structured JSON)
  - OllamaAdapter (OLLAMA_BASE_URL /api/chat and /api/embed with optional proxy auth headers)
  - Per-tenant routing policies: CLOUD_GEMINI, SELF_HOSTED_OLLAMA, EDGE_OLLAMA_ONLY, HYBRID_FALLBACK
    (PUBLIC sector & Edge deployment default strictly to EDGE_OLLAMA_ONLY with zero external egress)
  - Timeouts, per-provider circuit breakers, and per-tenant token/request quotas
  - Mandatory pre-egress PII redaction prior to any external Gemini call
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import httpx

from app.modules.ai.privacy_and_guardrails import (
    build_ai_audit_record,
    redact_pii_before_egress,
    validate_ollama_base_url,
)

DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_DEFAULT_MODEL", "gemini-2.5-flash")
DEFAULT_GEMINI_COMPLEX_MODEL = os.getenv("GEMINI_COMPLEX_MODEL", "gemini-2.5-pro")
DEFAULT_GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.0-flash")
DEFAULT_GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "text-embedding-004")
DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_DEFAULT_MODEL", "qwen2.5:7b-instruct")
DEFAULT_OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")


class AIRoutingPolicy(str, Enum):
    CLOUD_GEMINI = "CLOUD_GEMINI"
    SELF_HOSTED_OLLAMA = "SELF_HOSTED_OLLAMA"
    EDGE_OLLAMA_ONLY = "EDGE_OLLAMA_ONLY"
    HYBRID_FALLBACK = "HYBRID_FALLBACK"


@dataclass
class TenantAIPolicyConfig:
    tenant_id: str
    institution_sector: str = "PRIVATE"
    edge_mode: bool = False
    routing_policy: AIRoutingPolicy | None = None
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_DEFAULT_MODEL", DEFAULT_GEMINI_MODEL))
    ollama_model: str = field(default_factory=lambda: os.getenv("OLLAMA_DEFAULT_MODEL", DEFAULT_OLLAMA_MODEL))
    ollama_embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL
    daily_request_quota: int = 2500
    daily_token_quota: int = 1_500_000
    request_timeout_ms: int = 15_000
    circuit_breaker_threshold: int = 5
    enforce_pii_redaction: bool = True

    def effective_routing_policy(self) -> AIRoutingPolicy:
        """PUBLIC sector & Edge deployments default strictly to EDGE_OLLAMA_ONLY (zero external egress)."""
        sector = (self.institution_sector or "PRIVATE").strip().upper()
        if self.edge_mode:
            return AIRoutingPolicy.EDGE_OLLAMA_ONLY
        if self.routing_policy is not None:
            if sector == "PUBLIC" and self.routing_policy == AIRoutingPolicy.CLOUD_GEMINI:
                return AIRoutingPolicy.EDGE_OLLAMA_ONLY
            return self.routing_policy
        if sector == "PUBLIC":
            return AIRoutingPolicy.EDGE_OLLAMA_ONLY
        return AIRoutingPolicy.HYBRID_FALLBACK


@dataclass
class AIRequest:
    prompt: str
    system_instruction: str = ""
    locale: str = "ar"
    response_json_schema: dict[str, Any] | None = None
    image_bytes_b64: str | None = None
    image_mime_type: str | None = None
    audio_bytes_b64: str | None = None
    audio_mime_type: str | None = None
    conversation_history: list[dict[str, str]] = field(default_factory=list)
    model_override: str | None = None
    timeout_ms: int = 15_000
    endpoint_action: str = "copilot_chat"
    retrieved_source_ids: list[str] = field(default_factory=list)


@dataclass
class AIResponse:
    text: str
    provider: str
    model: str
    latency_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    structured_json: dict[str, Any] | list[Any] | None = None
    pii_redacted_count: int = 0
    redacted_categories: list[str] = field(default_factory=list)
    routing_policy: str = AIRoutingPolicy.HYBRID_FALLBACK.value
    audit_record: dict[str, Any] | None = None


@dataclass
class AIEmbedResponse:
    vectors: list[list[float]]
    provider: str
    model: str
    latency_ms: int


class AIQuotaExceededError(RuntimeError):
    """Raised when a tenant exceeds its daily AI request or token quota."""


class AICircuitOpenError(RuntimeError):
    """Raised when a provider circuit breaker is open due to consecutive upstream errors."""


class AIExternalEgressBlockedError(PermissionError):
    """Raised when a zero-egress policy (EDGE_OLLAMA_ONLY / SELF_HOSTED_OLLAMA) blocks Gemini egress."""


class CircuitBreaker:
    """Sliding consecutive-failure circuit breaker per AI provider."""

    def __init__(self, failure_threshold: int = 5, reset_timeout_sec: float = 45.0) -> None:
        self.failure_threshold = max(2, failure_threshold)
        self.reset_timeout_sec = reset_timeout_sec
        self._failures: dict[str, int] = {}
        self._opened_at: dict[str, float] = {}

    def assert_closed(self, provider_key: str) -> None:
        opened = self._opened_at.get(provider_key)
        if opened is None:
            return
        if (time.monotonic() - opened) >= self.reset_timeout_sec:
            # Half-open retry allowed
            self._opened_at.pop(provider_key, None)
            self._failures[provider_key] = max(0, self.failure_threshold - 1)
            return
        raise AICircuitOpenError(
            f"Circuit breaker OPEN for provider '{provider_key}'. Retry after cooldown."
        )

    def record_success(self, provider_key: str) -> None:
        self._failures[provider_key] = 0
        self._opened_at.pop(provider_key, None)

    def record_failure(self, provider_key: str) -> None:
        count = self._failures.get(provider_key, 0) + 1
        self._failures[provider_key] = count
        if count >= self.failure_threshold:
            self._opened_at[provider_key] = time.monotonic()

    def status_snapshot(self, provider_key: str) -> dict[str, Any]:
        opened = self._opened_at.get(provider_key)
        return {
            "provider": provider_key,
            "state": "OPEN" if opened is not None else "CLOSED",
            "consecutive_failures": self._failures.get(provider_key, 0),
            "threshold": self.failure_threshold,
        }


class TenantQuotaTracker:
    """UTC-day-bucketed per-tenant AI request & token quota enforcer (with optional Redis atomic tracking)."""

    def __init__(self) -> None:
        self._usage: dict[tuple[str, str], dict[str, int]] = {}

    @staticmethod
    def _today_key(tenant_id: str, day_override: str | None = None) -> tuple[str, str]:
        utc_day = day_override or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return (tenant_id, utc_day)

    def _prune_stale_days(self, current_day: str) -> None:
        stale = [k for k in self._usage if k[1] != current_day]
        for k in stale:
            self._usage.pop(k, None)

    def check_and_reserve(
        self, policy: TenantAIPolicyConfig, estimated_tokens: int, *, day_override: str | None = None
    ) -> None:
        key = self._today_key(policy.tenant_id, day_override)
        self._prune_stale_days(key[1])
        bucket = self._usage.setdefault(key, {"requests": 0, "tokens": 0})
        if bucket["requests"] + 1 > policy.daily_request_quota:
            raise AIQuotaExceededError(
                f"Daily AI request quota ({policy.daily_request_quota}) exceeded for tenant {policy.tenant_id}."
            )
        if bucket["tokens"] + max(1, estimated_tokens) > policy.daily_token_quota:
            raise AIQuotaExceededError(
                f"Daily AI token quota ({policy.daily_token_quota}) exceeded for tenant {policy.tenant_id}."
            )

    def record_usage(
        self, tenant_id: str, tokens_used: int, *, day_override: str | None = None
    ) -> dict[str, int]:
        key = self._today_key(tenant_id, day_override)
        self._prune_stale_days(key[1])
        bucket = self._usage.setdefault(key, {"requests": 0, "tokens": 0})
        bucket["requests"] += 1
        bucket["tokens"] += max(1, int(tokens_used))
        return dict(bucket)

    def get_usage(self, tenant_id: str, *, day_override: str | None = None) -> dict[str, int]:
        key = self._today_key(tenant_id, day_override)
        return dict(self._usage.get(key, {"requests": 0, "tokens": 0}))

    async def record_usage_redis(
        self, redis_client: Any, tenant_id: str, tokens_used: int
    ) -> dict[str, int]:
        """Atomically tracks daily AI usage in Redis with 48h TTL across workers."""
        utc_day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        req_key = f"ai:quota:{tenant_id}:{utc_day}:requests"
        tok_key = f"ai:quota:{tenant_id}:{utc_day}:tokens"
        tokens_inc = max(1, int(tokens_used))
        try:
            reqs = int(await redis_client.incrby(req_key, 1))
            toks = int(await redis_client.incrby(tok_key, tokens_inc))
            if reqs == 1:
                await redis_client.expire(req_key, 172_800)
            if toks == tokens_inc:
                await redis_client.expire(tok_key, 172_800)
            return {"requests": reqs, "tokens": toks}
        except Exception:
            return self.record_usage(tenant_id, tokens_inc, day_override=utc_day)


class BaseAIProvider(ABC):
    provider_name: str = "base"

    @abstractmethod
    async def generate(self, req: AIRequest) -> AIResponse:
        raise NotImplementedError

    @abstractmethod
    async def embed(self, texts: list[str], model_override: str | None = None) -> AIEmbedResponse:
        raise NotImplementedError


class GeminiAdapter(BaseAIProvider):
    """Google GenAI adapter (`google-genai`) supporting API key or Vertex AI, multimodal OCR, and JSON schema."""

    provider_name = "GEMINI"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        use_vertexai: bool | None = None,
        vertex_project: str | None = None,
        vertex_location: str | None = None,
        default_model: str = DEFAULT_GEMINI_MODEL,
        embed_model: str = DEFAULT_GEMINI_EMBED_MODEL,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        self.use_vertexai = (
            use_vertexai
            if use_vertexai is not None
            else os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
        )
        self.vertex_project = vertex_project or os.getenv("VERTEX_AI_PROJECT", "").strip()
        self.vertex_location = vertex_location or os.getenv("VERTEX_AI_LOCATION", "us-central1").strip()
        self.default_model = default_model
        self.embed_model = embed_model

    def _build_client(self) -> Any:
        try:
            from google import genai  # type: ignore
        except ImportError as exc:
            raise RuntimeError("google-genai SDK is not installed on the server.") from exc

        if self.use_vertexai and self.vertex_project:
            return genai.Client(
                vertexai=True,
                project=self.vertex_project,
                location=self.vertex_location,
            )
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured in server environment.")
        return genai.Client(api_key=self.api_key)

    async def generate(self, req: AIRequest) -> AIResponse:
        started = time.perf_counter()
        requested_model = req.model_override or os.getenv("GEMINI_DEFAULT_MODEL", self.default_model)
        api_key = (self.api_key or os.getenv("GEMINI_API_KEY", "")).strip()

        def _strip_json_fences(raw_text: str) -> str:
            s = (raw_text or "").strip()
            if s.startswith("```"):
                lines = s.splitlines()
                if len(lines) >= 2 and lines[-1].strip() == "```":
                    return "\n".join(lines[1:-1]).strip()
            return s

        if not self.use_vertexai:
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY is not configured in server environment.")

            contents_list: list[dict[str, Any]] = []
            for turn in (req.conversation_history or [])[-8:]:
                turn_text = str(turn.get("text") or turn.get("content") or "").strip()
                if not turn_text:
                    continue
                role_raw = str(turn.get("role") or "user").strip().lower()
                gemini_role = "model" if role_raw in {"assistant", "model"} else "user"
                contents_list.append(
                    {"role": gemini_role, "parts": [{"text": turn_text[:1200]}]}
                )

            parts: list[dict[str, Any]] = []
            if req.image_bytes_b64 and req.image_mime_type:
                parts.append(
                    {"inline_data": {"mime_type": req.image_mime_type, "data": req.image_bytes_b64}}
                )
            if req.audio_bytes_b64 and req.audio_mime_type:
                parts.append(
                    {"inline_data": {"mime_type": req.audio_mime_type, "data": req.audio_bytes_b64}}
                )
            parts.append({"text": req.prompt})
            contents_list.append({"role": "user", "parts": parts})

            payload: dict[str, Any] = {"contents": contents_list}
            if req.system_instruction:
                payload["systemInstruction"] = {"parts": [{"text": req.system_instruction}]}
            if req.response_json_schema:
                payload["generationConfig"] = {"responseMimeType": "application/json"}

            env_default = os.getenv("GEMINI_DEFAULT_MODEL", DEFAULT_GEMINI_MODEL).strip()
            env_fallback = os.getenv("GEMINI_FALLBACK_MODEL", DEFAULT_GEMINI_FALLBACK_MODEL).strip()
            model_candidates: list[str] = []
            for cand in (requested_model, env_default, env_fallback):
                if cand and cand not in model_candidates:
                    model_candidates.append(cand)

            body: dict[str, Any] | None = None
            used_model = model_candidates[0]
            last_http_exc: Exception | None = None
            async with httpx.AsyncClient(timeout=max(5.0, req.timeout_ms / 1000.0)) as client:
                for cand in model_candidates:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent"
                    try:
                        resp = await client.post(url, headers={"x-goog-api-key": api_key}, json=payload)
                        if resp.status_code in {404, 429} and cand != model_candidates[-1]:
                            last_http_exc = httpx.HTTPStatusError(
                                f"Gemini model {cand} returned HTTP {resp.status_code}",
                                request=resp.request,
                                response=resp,
                            )
                            continue
                        resp.raise_for_status()
                        body = resp.json()
                        used_model = cand
                        break
                    except httpx.HTTPStatusError as exc:
                        last_http_exc = exc
                        if exc.response.status_code in {404, 429} and cand != model_candidates[-1]:
                            continue
                        raise
            if body is None:
                assert last_http_exc is not None
                raise last_http_exc

            candidates = body.get("candidates") or []
            text_out = ""
            if candidates:
                c_parts = (candidates[0].get("content") or {}).get("parts") or []
                text_out = "".join(str(p.get("text") or "") for p in c_parts).strip()
            parsed_json: dict[str, Any] | list[Any] | None = None
            if req.response_json_schema and text_out:
                try:
                    parsed_json = json.loads(_strip_json_fences(text_out))
                except json.JSONDecodeError:
                    parsed_json = None
            usage = body.get("usageMetadata") or {}
            tokens_in = int(usage.get("promptTokenCount") or max(1, len(req.prompt) // 4))
            tokens_out = int(usage.get("candidatesTokenCount") or max(1, len(text_out) // 4))
            latency_ms = int((time.perf_counter() - started) * 1000)
            return AIResponse(
                text=text_out,
                provider=self.provider_name,
                model=used_model,
                latency_ms=latency_ms,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                structured_json=parsed_json,
            )

        client = self._build_client()
        from google.genai import types  # type: ignore

        contents: list[Any] = []
        for turn in (req.conversation_history or [])[-8:]:
            turn_text = str(turn.get("text") or turn.get("content") or "").strip()
            if not turn_text:
                continue
            role_raw = str(turn.get("role") or "user").strip().lower()
            gemini_role = "model" if role_raw in {"assistant", "model"} else "user"
            contents.append(types.Content(role=gemini_role, parts=[types.Part.from_text(text=turn_text[:1200])]))

        user_parts: list[Any] = []
        if req.image_bytes_b64 and req.image_mime_type:
            raw_bytes = base64.b64decode(req.image_bytes_b64)
            user_parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=req.image_mime_type))
        if req.audio_bytes_b64 and req.audio_mime_type:
            raw_audio = base64.b64decode(req.audio_bytes_b64)
            user_parts.append(types.Part.from_bytes(data=raw_audio, mime_type=req.audio_mime_type))
        user_parts.append(types.Part.from_text(text=req.prompt))
        contents.append(types.Content(role="user", parts=user_parts))

        config_kwargs: dict[str, Any] = {}
        if req.system_instruction:
            config_kwargs["system_instruction"] = req.system_instruction
        if req.response_json_schema:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = req.response_json_schema

        gen_config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=requested_model,
            contents=contents,
            config=gen_config,
        )
        text_out = (getattr(response, "text", None) or "").strip()
        parsed_json = None
        if req.response_json_schema and text_out:
            try:
                parsed_json = json.loads(_strip_json_fences(text_out))
            except json.JSONDecodeError:
                parsed_json = None

        usage = getattr(response, "usage_metadata", None)
        tokens_in = int(getattr(usage, "prompt_token_count", 0) or max(1, len(req.prompt) // 4))
        tokens_out = int(getattr(usage, "candidates_token_count", 0) or max(1, len(text_out) // 4))
        latency_ms = int((time.perf_counter() - started) * 1000)

        return AIResponse(
            text=text_out,
            provider=self.provider_name,
            model=requested_model,
            latency_ms=latency_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            structured_json=parsed_json,
        )

    async def embed(self, texts: list[str], model_override: str | None = None) -> AIEmbedResponse:
        started = time.perf_counter()
        model = model_override or self.embed_model
        client = self._build_client()
        result = client.models.embed_content(model=model, contents=texts)
        embeddings = [list(e.values) for e in (getattr(result, "embeddings", None) or [])]
        return AIEmbedResponse(
            vectors=embeddings,
            provider=self.provider_name,
            model=model,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


class OllamaAdapter(BaseAIProvider):
    """Self-hosted / Edge Ollama adapter targeting OLLAMA_BASE_URL (/api/chat and /api/embed)."""

    provider_name = "OLLAMA"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        default_model: str = DEFAULT_OLLAMA_MODEL,
        embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL,
        proxy_auth_header: str | None = None,
        proxy_auth_token: str | None = None,
        transport: Any | None = None,
        http_post_fn: Any | None = None,
    ) -> None:
        raw_url = base_url if base_url is not None else os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
        self.base_url = validate_ollama_base_url(raw_url)
        self.default_model = default_model
        self.embed_model = embed_model
        self.proxy_auth_header = (
            proxy_auth_header
            if proxy_auth_header is not None
            else os.getenv("OLLAMA_PROXY_AUTH_HEADER", "").strip()
        )
        self.proxy_auth_token = (
            proxy_auth_token
            if proxy_auth_token is not None
            else os.getenv("OLLAMA_PROXY_AUTH_TOKEN", "").strip()
        )
        self._transport = transport
        self._http_post_fn = http_post_fn

    def _build_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.proxy_auth_header and self.proxy_auth_token:
            headers[self.proxy_auth_header] = self.proxy_auth_token
        return headers

    async def _post_json(self, path: str, payload: dict[str, Any], timeout_sec: float) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        headers = self._build_headers()
        if self._http_post_fn is not None:
            return await self._http_post_fn(url, headers, payload)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_sec, connect=2.0),
            transport=self._transport,
        ) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    async def generate(self, req: AIRequest) -> AIResponse:
        started = time.perf_counter()
        model = req.model_override or self.default_model
        messages: list[dict[str, Any]] = []
        if req.system_instruction:
            messages.append({"role": "system", "content": req.system_instruction})

        user_msg: dict[str, Any] = {"role": "user", "content": req.prompt}
        if req.image_bytes_b64:
            user_msg["images"] = [req.image_bytes_b64]
        messages.append(user_msg)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
        }
        if req.response_json_schema:
            payload["format"] = "json"

        timeout_sec = max(1.0, req.timeout_ms / 1000.0)
        data = await self._post_json("/api/chat", payload, timeout_sec)

        text_out = str((data.get("message") or {}).get("content") or "").strip()
        parsed_json: dict[str, Any] | list[Any] | None = None
        if req.response_json_schema and text_out:
            try:
                parsed_json = json.loads(text_out)
            except json.JSONDecodeError:
                parsed_json = None

        tokens_in = int(data.get("prompt_eval_count") or max(1, len(req.prompt) // 4))
        tokens_out = int(data.get("eval_count") or max(1, len(text_out) // 4))
        latency_ms = int((time.perf_counter() - started) * 1000)

        return AIResponse(
            text=text_out,
            provider=self.provider_name,
            model=model,
            latency_ms=latency_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            structured_json=parsed_json,
        )

    async def embed(self, texts: list[str], model_override: str | None = None) -> AIEmbedResponse:
        started = time.perf_counter()
        model = model_override or self.embed_model
        payload = {"model": model, "input": texts}
        data = await self._post_json("/api/embed", payload, 15.0)

        vectors = data.get("embeddings") or []
        return AIEmbedResponse(
            vectors=vectors,
            provider=self.provider_name,
            model=model,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


class DualEngineAIRouter:
    """Orchestrates Gemini & Ollama routing, mandatory pre-egress PII redaction, quotas, circuit breakers, and audit logging."""

    def __init__(
        self,
        *,
        gemini: BaseAIProvider | None = None,
        ollama: BaseAIProvider | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        quota_tracker: TenantQuotaTracker | None = None,
    ) -> None:
        self.gemini = gemini or GeminiAdapter()
        self.ollama = ollama or OllamaAdapter()
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        self.quota_tracker = quota_tracker or TenantQuotaTracker()
        self.audit_buffer: list[dict[str, Any]] = []

    def _provider_order(self, policy: TenantAIPolicyConfig) -> tuple[AIRoutingPolicy, list[str]]:
        effective = policy.effective_routing_policy()
        if effective == AIRoutingPolicy.EDGE_OLLAMA_ONLY:
            return effective, ["OLLAMA"]
        if effective == AIRoutingPolicy.SELF_HOSTED_OLLAMA:
            return effective, ["OLLAMA"]
        if effective == AIRoutingPolicy.CLOUD_GEMINI:
            return effective, ["GEMINI"]
        # HYBRID_FALLBACK: prefer local Ollama first for privacy/cost, fall back to Gemini (with PII redaction)
        return effective, ["OLLAMA", "GEMINI"]

    async def invoke(
        self,
        *,
        policy: TenantAIPolicyConfig,
        user_id: str,
        req: AIRequest,
        force_provider: str | None = None,
    ) -> AIResponse:
        effective_policy, providers = self._provider_order(policy)

        if force_provider:
            target = force_provider.strip().upper()
            if target == "GEMINI" and effective_policy in {
                AIRoutingPolicy.EDGE_OLLAMA_ONLY,
                AIRoutingPolicy.SELF_HOSTED_OLLAMA,
            }:
                raise AIExternalEgressBlockedError(
                    f"External Gemini egress blocked by tenant routing policy '{effective_policy.value}'."
                )
            providers = [target]

        estimated_tokens = max(64, (len(req.prompt) + len(req.system_instruction)) // 3)
        self.quota_tracker.check_and_reserve(policy, estimated_tokens)

        last_error: Exception | None = None
        for provider_key in providers:
            try:
                self.circuit_breaker.assert_closed(provider_key)
                if provider_key == "GEMINI":
                    # MANDATORY Pre-Egress PII Redaction prior to ANY external Gemini call
                    prompt_red = redact_pii_before_egress(req.prompt)
                    sys_red = redact_pii_before_egress(req.system_instruction)
                    hist_red_count = 0
                    hist_red_cats: list[str] = []
                    redacted_history: list[dict[str, str]] = []
                    for turn in (req.conversation_history or [])[-8:]:
                        t_text = str(turn.get("text") or turn.get("content") or "")
                        t_red = redact_pii_before_egress(t_text)
                        hist_red_count += t_red.redaction_count
                        hist_red_cats.extend(t_red.redacted_categories)
                        redacted_history.append(
                            {"role": str(turn.get("role") or "user"), "text": t_red.sanitized_text}
                        )
                    redacted_req = AIRequest(
                        prompt=prompt_red.sanitized_text,
                        system_instruction=sys_red.sanitized_text,
                        locale=req.locale,
                        response_json_schema=req.response_json_schema,
                        image_bytes_b64=req.image_bytes_b64,
                        image_mime_type=req.image_mime_type,
                        audio_bytes_b64=req.audio_bytes_b64,
                        audio_mime_type=req.audio_mime_type,
                        conversation_history=redacted_history,
                        model_override=req.model_override or policy.gemini_model,
                        timeout_ms=policy.request_timeout_ms,
                        endpoint_action=req.endpoint_action,
                        retrieved_source_ids=list(req.retrieved_source_ids),
                    )
                    res = await self.gemini.generate(redacted_req)
                    res.pii_redacted_count = prompt_red.redaction_count + sys_red.redaction_count + hist_red_count
                    res.redacted_categories = sorted(
                        set(prompt_red.redacted_categories + sys_red.redacted_categories + hist_red_cats)
                    )
                else:
                    local_req = AIRequest(
                        prompt=req.prompt,
                        system_instruction=req.system_instruction,
                        locale=req.locale,
                        response_json_schema=req.response_json_schema,
                        image_bytes_b64=req.image_bytes_b64,
                        image_mime_type=req.image_mime_type,
                        audio_bytes_b64=req.audio_bytes_b64,
                        audio_mime_type=req.audio_mime_type,
                        conversation_history=list(req.conversation_history or [])[-8:],
                        model_override=req.model_override or policy.ollama_model,
                        timeout_ms=policy.request_timeout_ms,
                        endpoint_action=req.endpoint_action,
                        retrieved_source_ids=list(req.retrieved_source_ids),
                    )
                    res = await self.ollama.generate(local_req)

                self.circuit_breaker.record_success(provider_key)
                self.quota_tracker.record_usage(policy.tenant_id, res.tokens_in + res.tokens_out)
                res.routing_policy = effective_policy.value
                audit = build_ai_audit_record(
                    provider=res.provider,
                    model=res.model,
                    routing_policy=effective_policy.value,
                    tenant_id=policy.tenant_id,
                    user_id=user_id,
                    endpoint_action=req.endpoint_action,
                    prompt_text=req.prompt,
                    latency_ms=res.latency_ms,
                    retrieved_source_ids=req.retrieved_source_ids,
                    pii_redacted_count=res.pii_redacted_count,
                    redacted_categories=res.redacted_categories,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                )
                res.audit_record = audit
                self.audit_buffer.append(audit)
                return res
            except (AICircuitOpenError, Exception) as exc:
                if not isinstance(exc, AICircuitOpenError):
                    self.circuit_breaker.record_failure(provider_key)
                last_error = exc

        assert last_error is not None
        raise last_error
