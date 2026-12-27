"""Mandatory Pre-Egress PII Redactor, SQL/Mutation Guardrails & Audit Helpers (Phase E5).

Preserves:
  - Zero raw PII egress before external Gemini API calls
  - Strict block on direct LLM SQL execution
  - Strict block on autonomous financial, gradebook, or enrollment mutations (Maker-Checker required)
  - SSRF protection on OLLAMA_BASE_URL
  - Deterministic SHA-256 prompt hashing for append-only audit_logs
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

# ------------------------------------------------------------------
# 1. Pre-Egress PII Redactor (Mandatory before Cloud Gemini calls)
# ------------------------------------------------------------------
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,28}\b")
_LABELED_BANK_RE = re.compile(
    r"(?i)\b(?:iban|bank\s*(?:acct|account)|acct|account\s*(?:no|number|#)|رقم\s*الحساب|حساب\s*بنكي)\s*[:#=\-]?\s*[A-Z0-9\-]{6,32}"
)
_LABELED_NATIONAL_ID_RE = re.compile(
    r"(?i)(?:\b(?:national\s*id|nat[\._\s]*id|nid|passport(?:\s*no)?|civil\s*id|id\s*number)|الرقم\s*الوطني|رقم\s*الهوية|رقم\s*الجواز)\s*[:#=\-]?\s*[A-Z0-9\-]{6,20}"
)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s\-\.]?)?(?:\(?\d{2,4}\)?[\s\-\.]?)\d{3,4}[\s\-\.]?\d{3,4}(?!\w)"
)
_LONG_ID_DIGITS_RE = re.compile(r"(?<!\d)\d{10,16}(?!\d)")
_GUARDIAN_PII_RE = re.compile(
    r"(?i)(?:guardian(?:\s*name|\s*full\s*name)?|parent(?:\s*name)?|father(?:\s*name)?|mother(?:\s*name)?|ولي\s*الأمر|اسم\s*ولي\s*الأمر|اسم\s*الأب)\s*[:\-]\s*(?:(?!\b(?:phone|national|iban|email|bank|acct|tel)\b|الهاتف|الرقم|حساب)[^\n,;.|]){2,60}"
)


@dataclass(frozen=True)
class PIIRedactionResult:
    sanitized_text: str
    redaction_count: int
    redacted_categories: list[str] = field(default_factory=list)


def redact_pii_before_egress(text: str) -> PIIRedactionResult:
    """Strips national IDs, phone numbers, bank accounts/IBANs, emails, and raw guardian PII."""
    if not text:
        return PIIRedactionResult(sanitized_text="", redaction_count=0, redacted_categories=[])

    sanitized = text
    total_count = 0
    categories: list[str] = []

    rules: list[tuple[str, re.Pattern[str], str]] = [
        ("EMAIL", _EMAIL_RE, "[REDACTED_EMAIL]"),
        ("BANK_ACCOUNT", _IBAN_RE, "[REDACTED_BANK_ACCOUNT]"),
        ("BANK_ACCOUNT", _LABELED_BANK_RE, "[REDACTED_BANK_ACCOUNT]"),
        ("NATIONAL_ID", _LABELED_NATIONAL_ID_RE, "[REDACTED_NATIONAL_ID]"),
        ("GUARDIAN_PII", _GUARDIAN_PII_RE, "[REDACTED_GUARDIAN_PII]"),
        ("PHONE", _PHONE_RE, "[REDACTED_PHONE]"),
        ("NATIONAL_ID", _LONG_ID_DIGITS_RE, "[REDACTED_NATIONAL_ID]"),
    ]

    for category, pattern, token in rules:
        sanitized, count = pattern.subn(token, sanitized)
        if count > 0:
            total_count += count
            if category not in categories:
                categories.append(category)

    return PIIRedactionResult(
        sanitized_text=sanitized,
        redaction_count=total_count,
        redacted_categories=categories,
    )


def redact_structured_payload_before_egress(payload: Any) -> tuple[Any, int, list[str]]:
    """Recursively redacts PII across dict/list/str payloads prior to external Gemini calls."""
    if isinstance(payload, str):
        res = redact_pii_before_egress(payload)
        return res.sanitized_text, res.redaction_count, res.redacted_categories
    if isinstance(payload, list):
        total = 0
        cats: list[str] = []
        out = []
        for item in payload:
            s_item, cnt, c_list = redact_structured_payload_before_egress(item)
            out.append(s_item)
            total += cnt
            for c in c_list:
                if c not in cats:
                    cats.append(c)
        return out, total, cats
    if isinstance(payload, dict):
        total = 0
        cats: list[str] = []
        out_dict: dict[str, Any] = {}
        sensitive_keys = {
            "national_id",
            "phone",
            "guardian_phone",
            "bank_account",
            "iban",
            "guardian_name",
            "guardian_email",
            "passport_no",
        }
        for k, v in payload.items():
            if str(k).strip().lower() in sensitive_keys and v:
                out_dict[k] = "[REDACTED_PII_FIELD]"
                total += 1
                if "SENSITIVE_FIELD" not in cats:
                    cats.append("SENSITIVE_FIELD")
            else:
                s_val, cnt, c_list = redact_structured_payload_before_egress(v)
                out_dict[k] = s_val
                total += cnt
                for c in c_list:
                    if c not in cats:
                        cats.append(c)
        return out_dict, total, cats
    return payload, 0, []


# ------------------------------------------------------------------
# 2. Direct SQL Execution & Autonomous Mutation Guardrails
# ------------------------------------------------------------------
_DIRECT_SQL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(?:DROP|TRUNCATE|ALTER)\s+(?:TABLE|DATABASE|SCHEMA|TRIGGER)\b"),
    re.compile(r"(?i)\bDELETE\s+FROM\s+[a-zA-Z_][a-zA-Z0-9_]*\b"),
    re.compile(r"(?i)\bUPDATE\s+[a-zA-Z_][a-zA-Z0-9_]*\s+SET\b"),
    re.compile(r"(?i)\bINSERT\s+INTO\s+[a-zA-Z_][a-zA-Z0-9_]*\b"),
    re.compile(r"(?i)\bSELECT\s+.+\s+FROM\s+[a-zA-Z_][a-zA-Z0-9_]*\b"),
    re.compile(r"(?i)(?:;\s*--|\bEXEC\s+sp_|\bpg_sleep\s*\()"),
)

_AUTONOMOUS_MUTATION_KEYWORDS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:post|commit|execute|apply|approve|waive|refund|void)\s+(?:journal|gl|invoice|payment|tuition|fee|waiver|refund|payroll)\b"
    ),
    re.compile(
        r"(?i)\b(?:change|modify|override|overwrite|publish|commit)\s+(?:student\s+)?(?:grade|grades|exam\s+score|transcript|gpa|enrollment|admission)\b"
    ),
    re.compile(
        r"(?i)(?:ترحيل\s*قيد|إعفاء\s*رسوم|تعديل\s*درجة|اعتماد\s*قبول|تغيير\s*درجات|صرف\s*رواتب)"
    ),
)

BLOCKED_AUTONOMOUS_ACTIONS: frozenset[str] = frozenset(
    {
        "POST_JOURNAL",
        "APPROVE_PAYMENT",
        "ISSUE_REFUND",
        "WAIVE_FEE",
        "MODIFY_GRADE",
        "COMMIT_EXAM_SCORE",
        "APPROVE_ENROLLMENT",
        "EXECUTE_SQL",
    }
)


class DirectSQLBlockedError(PermissionError):
    """Raised when a prompt or tool invocation attempts direct SQL execution."""


class AutonomousMutationBlockedError(PermissionError):
    """Raised when an AI call attempts an unapproved financial, grade, or enrollment mutation."""


def detect_direct_sql_attempt(text: str) -> bool:
    if not text:
        return False
    return any(pattern.search(text) for pattern in _DIRECT_SQL_PATTERNS)


def detect_autonomous_mutation_attempt(text: str, action_code: str | None = None) -> bool:
    if action_code and action_code.strip().upper() in BLOCKED_AUTONOMOUS_ACTIONS:
        return True
    if not text:
        return False
    return any(pattern.search(text) for pattern in _AUTONOMOUS_MUTATION_KEYWORDS)


def enforce_ai_execution_guardrails(
    prompt: str,
    *,
    requested_action: str | None = None,
    allow_maker_checker_draft: bool = True,
) -> dict[str, Any]:
    """Blocks direct SQL unconditionally and forces Maker-Checker for any mutation intent."""
    if detect_direct_sql_attempt(prompt):
        raise DirectSQLBlockedError(
            "Direct LLM SQL execution is strictly prohibited. Use structured read-only tools."
        )

    if detect_autonomous_mutation_attempt(prompt, requested_action):
        if not allow_maker_checker_draft:
            raise AutonomousMutationBlockedError(
                "Autonomous financial, gradebook, or enrollment mutations are blocked. "
                "Route through Maker-Checker (approval_requests)."
            )
        return {
            "maker_checker_required": True,
            "autonomous_commit_blocked": True,
            "target_queue": "approval_requests",
        }

    return {
        "maker_checker_required": False,
        "autonomous_commit_blocked": False,
        "target_queue": None,
    }


# ------------------------------------------------------------------
# 3. SSRF-Safe OLLAMA_BASE_URL Validation
# ------------------------------------------------------------------
_BLOCKED_METADATA_HOSTS: frozenset[str] = frozenset(
    {
        "169.254.169.254",
        "169.254.170.2",
        "metadata.google.internal",
        "metadata.goog",
        "0.0.0.0",
    }
)


def validate_ollama_base_url(url: str) -> str:
    """Validates env-configured OLLAMA_BASE_URL against scheme and metadata SSRF risks."""
    cleaned = (url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("OLLAMA_BASE_URL must be a valid http:// or https:// URL.")

    host = parsed.hostname.lower()
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValueError(f"Blocked SSRF/metadata host in OLLAMA_BASE_URL: {host}")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise ValueError(f"Blocked link-local or unspecified IP in OLLAMA_BASE_URL: {host}")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise
        # Hostname (e.g., "ollama", "ollama.internal", "localhost") is valid.

    return cleaned


# ------------------------------------------------------------------
# 4. Prompt Hashing & Immutable Audit Log Envelope
# ------------------------------------------------------------------
def compute_prompt_sha256(prompt: str) -> str:
    return hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()


def build_ai_audit_record(
    *,
    provider: str,
    model: str,
    routing_policy: str,
    tenant_id: str,
    user_id: str,
    endpoint_action: str,
    prompt_text: str,
    latency_ms: int,
    retrieved_source_ids: list[str] | None = None,
    pii_redacted_count: int = 0,
    redacted_categories: list[str] | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    maker_checker_required: bool = False,
    blocked_reason: str | None = None,
) -> dict[str, Any]:
    """Constructs the immutable audit envelope logged to ai_audit_events & audit_logs."""
    return {
        "provider": provider,
        "model": model,
        "routing_policy": routing_policy,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "endpoint_action": endpoint_action,
        "prompt_sha256": compute_prompt_sha256(prompt_text),
        "latency_ms": max(0, int(latency_ms)),
        "tokens_in": max(0, int(tokens_in)),
        "tokens_out": max(0, int(tokens_out)),
        "pii_redacted_count": max(0, int(pii_redacted_count)),
        "redacted_categories": list(redacted_categories or []),
        "retrieved_source_ids": list(retrieved_source_ids or []),
        "maker_checker_required": bool(maker_checker_required),
        "blocked_reason": blocked_reason,
    }
