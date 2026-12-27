"""Shared Services for User Avatars, Personal Recovery Keys, Reset/Invite Tokens & Tenant SMTP (Phase P4)."""
from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.core.tenancy import ControlSessionLocal, TenantContext, decrypt_secret
from app.modules.auth.password_policy import (
    generate_reset_token_and_otp,
    hash_reset_secret,
)
from app.modules.branding.asset_security import (
    MAX_AVATAR_BYTES,
    resolve_confined_media_directory,
    validate_and_sanitize_image_bytes,
    validate_tenant_slug_for_media,
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
AVATAR_API_PREFIX = "/api/v1/users/avatars"
_SAFE_AVATAR_FILENAME_RE = re.compile(r"^u_[a-f0-9]{32}\.(png|jpg|webp)$")
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_EXT_TO_MEDIA_TYPE: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}

ADMIN_FINANCE_REGISTRAR_ROLES: frozenset[str] = frozenset(
    {
        "SUPER_ADMIN",
        "PRINCIPAL",
        "REGISTRAR",
        "FINANCE_MANAGER",
        "ACCOUNTANT",
        "HR_MANAGER",
        "MINISTRY_AUDITOR",
        "ACADEMIC_COORDINATOR",
    }
)
FACULTY_TEACHER_ROLES: frozenset[str] = frozenset({"TEACHER", "INSTRUCTOR", "FACULTY"})


def tenant_public_base_url(slug: str, custom_domain: str | None = None) -> str:
    if custom_domain and custom_domain.strip():
        return f"https://{custom_domain.strip().lower()}"
    base = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower().lstrip(".")
    if base == "erpdomain.com":
        base = "edu-ye.online"
    return f"https://{slug.strip().lower()}.{base}"


def normalize_phone_for_whatsapp(phone: str | None) -> str:
    if not phone:
        return ""
    digits = re.sub(r"[^0-9]", "", phone)
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def build_whatsapp_share_url(*, phone: str | None, message: str) -> str:
    digits = normalize_phone_for_whatsapp(phone)
    encoded = quote(message, safe="")
    if digits:
        return f"https://wa.me/{digits}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


# ------------------------------------------------------------------
# 1. Avatar Magic-Byte Validation, Storage, Serving & Cleanup
# ------------------------------------------------------------------
def _detect_raster_mime_from_magic(raw_bytes: bytes) -> str | None:
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_avatar_url_for_tenant(avatar_url: str | None, tenant_slug: str) -> str | None:
    if avatar_url is None:
        return None
    cleaned = avatar_url.strip()
    if not cleaned:
        return None
    slug = validate_tenant_slug_for_media(tenant_slug)
    api_prefix = f"{AVATAR_API_PREFIX}/{slug}/"
    media_prefix = f"/media/{slug}/avatars/"
    if cleaned.startswith(api_prefix):
        fname = cleaned[len(api_prefix) :]
        if not _SAFE_AVATAR_FILENAME_RE.fullmatch(fname):
            raise ValueError("Invalid avatar filename.")
        return cleaned
    if cleaned.startswith(media_prefix):
        fname = cleaned[len(media_prefix) :]
        if "/" in fname or "\\" in fname or ".." in fname or not fname or fname.startswith("."):
            raise ValueError("Invalid legacy avatar filename.")
        return cleaned
    raise ValueError("Avatar URL must belong to this tenant's isolated avatar storage.")


def delete_stored_avatar_file(
    *,
    tenant_slug: str,
    avatar_url: str | None,
    media_root: Path | None = None,
) -> bool:
    if not avatar_url or not avatar_url.strip():
        return False
    slug = validate_tenant_slug_for_media(tenant_slug)
    root = media_root or MEDIA_ROOT
    cleaned = avatar_url.strip()
    filename: str | None = None
    api_prefix = f"{AVATAR_API_PREFIX}/{slug}/"
    media_prefix = f"/media/{slug}/avatars/"
    if cleaned.startswith(api_prefix):
        filename = cleaned[len(api_prefix) :]
    elif cleaned.startswith(media_prefix):
        filename = cleaned[len(media_prefix) :]
    if not filename or "/" in filename or "\\" in filename or ".." in filename or filename.startswith("."):
        return False

    confined_dir = resolve_confined_media_directory(root, scope_prefix=slug, category="avatars")
    candidate = (confined_dir / filename).resolve()
    if not candidate.is_relative_to(confined_dir) or not str(candidate).startswith(str(confined_dir) + os.sep):
        return False
    if candidate.is_file():
        candidate.unlink(missing_ok=True)
        return True
    return False


def store_user_avatar_bytes(
    *,
    tenant_slug: str,
    raw_bytes: bytes,
    content_type: str | None,
    old_avatar_url: str | None = None,
    media_root: Path | None = None,
) -> tuple[str, str, Path, bool]:
    """Validates PNG/JPEG/WEBP magic bytes (<= 2 MB), saves with UUID filename, cleans old avatar."""
    if not raw_bytes:
        raise ValueError("Uploaded image file is empty.")
    if len(raw_bytes) > MAX_AVATAR_BYTES:
        raise ValueError("Avatar file exceeds maximum allowed size of 2 MB.")

    detected_mime = _detect_raster_mime_from_magic(raw_bytes)
    if not detected_mime:
        raise ValueError("Invalid image format. Only PNG, JPEG, and WEBP images are allowed.")

    declared_mime = (content_type or "").split(";", 1)[0].strip().lower()
    if declared_mime and declared_mime not in {"application/octet-stream", ""}:
        norm_declared = "image/jpeg" if declared_mime == "image/jpg" else declared_mime
        if norm_declared != detected_mime:
            raise ValueError("Image file content does not match declared MIME type.")

    safe_bytes, ext = validate_and_sanitize_image_bytes(
        raw_bytes,
        detected_mime,
        allow_svg=False,
        allow_ico=False,
        max_bytes=MAX_AVATAR_BYTES,
    )

    slug = validate_tenant_slug_for_media(tenant_slug)
    root = media_root or MEDIA_ROOT
    confined_dir = resolve_confined_media_directory(root, scope_prefix=slug, category="avatars")
    confined_dir.mkdir(parents=True, exist_ok=True)

    filename = f"u_{uuid4().hex}{ext}"
    target_path = (confined_dir / filename).resolve()
    if not target_path.is_relative_to(confined_dir) or not str(target_path).startswith(str(confined_dir) + os.sep):
        raise ValueError("Avatar path escaped tenant-confined directory.")

    target_path.write_bytes(safe_bytes)
    public_url = f"{AVATAR_API_PREFIX}/{slug}/{filename}"
    cleaned_old = False
    if old_avatar_url and old_avatar_url.strip() != public_url:
        cleaned_old = delete_stored_avatar_file(
            tenant_slug=slug,
            avatar_url=old_avatar_url,
            media_root=root,
        )
    return public_url, filename, target_path, cleaned_old


def resolve_user_avatar_file(
    *,
    tenant_slug: str,
    filename: str,
    media_root: Path | None = None,
) -> tuple[Path, str]:
    slug = validate_tenant_slug_for_media(tenant_slug)
    clean_name = (filename or "").strip()
    if not _SAFE_AVATAR_FILENAME_RE.fullmatch(clean_name):
        raise ValueError("Invalid avatar filename.")
    root = media_root or MEDIA_ROOT
    confined_dir = resolve_confined_media_directory(root, scope_prefix=slug, category="avatars")
    candidate = (confined_dir / clean_name).resolve()
    if not candidate.is_relative_to(confined_dir) or not str(candidate).startswith(str(confined_dir) + os.sep):
        raise ValueError("Avatar path traversal rejected.")
    ext = candidate.suffix.lower()
    media_type = _EXT_TO_MEDIA_TYPE.get(ext, "application/octet-stream")
    return candidate, media_type


# ------------------------------------------------------------------
# 2. Personal Recovery Key (Offline / No-SMTP Self-Reset)
# ------------------------------------------------------------------
def normalize_recovery_key(raw_key: str) -> str:
    return re.sub(r"[\s\-_]+", "", (raw_key or "").strip().upper())


def generate_personal_recovery_key(tenant_slug: str) -> tuple[str, str]:
    """Generates a printable recovery key (e.g. `MSU-7K9P4-2X8MQ`) and returns `(plaintext, bcrypt_hash)`.

    The plaintext is shown ONCE to the user and NEVER persisted.
    """
    alnum_slug = re.sub(r"[^A-Z0-9]", "", (tenant_slug or "EDU").upper())
    prefix = (alnum_slug[:3] or "EDU").ljust(3, "X")
    part1 = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(5))
    part2 = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(5))
    formatted = f"{prefix}-{part1}-{part2}"
    hashed = hash_password(normalize_recovery_key(formatted))
    return formatted, hashed


def verify_personal_recovery_key(provided_key: str, stored_hash: str | None) -> bool:
    if not provided_key or not stored_hash:
        return False
    normalized = normalize_recovery_key(provided_key)
    if len(normalized) < 8:
        return False
    return verify_password(normalized, stored_hash)


# ------------------------------------------------------------------
# 3. Tenant & Platform SMTP Configuration & Safe Dispatch
# ------------------------------------------------------------------
def validate_smtp_host(raw_host: str) -> str:
    host = (raw_host or "").strip().lower()
    if not host or "/" in host or ":" in host or " " in host or len(host) > 253:
        raise ValueError("Invalid SMTP host.")
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "169.254.169.254"}:
        raise ValueError("Loopback or cloud metadata SMTP host is not permitted.")
    if host.endswith(".internal") or host.endswith(".local"):
        raise ValueError("Internal SMTP hostname is not permitted.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise ValueError("Disallowed SMTP IP address.")
        if ip.is_private and os.getenv("ALLOW_PRIVATE_SMTP", "false").lower() != "true":
            raise ValueError("Private network SMTP IP address is not permitted.")
    except ValueError as exc:
        # Either invalid IP (which is fine for a DNS hostname) or our raised ValueError
        if "not permitted" in str(exc) or "Disallowed" in str(exc):
            raise
    return host


async def get_effective_smtp_config(db: AsyncSession) -> dict[str, Any] | None:
    """Returns active Tenant SMTP settings, falling back to Platform `.env` SMTP if configured."""
    row = (
        await db.execute(
            text(
                """
                SELECT host, port, username, password_encrypted, from_email, from_name,
                       use_tls, use_ssl, is_enabled
                FROM tenant_smtp_settings
                WHERE singleton_key = 'default'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if row and row["is_enabled"] and (row["host"] or "").strip():
        password = ""
        if row["password_encrypted"]:
            try:
                password = decrypt_secret(row["password_encrypted"])
            except Exception:
                password = ""
        return {
            "source": "tenant",
            "host": str(row["host"]).strip(),
            "port": int(row["port"] or 587),
            "username": str(row["username"] or "").strip(),
            "password": password,
            "from_email": str(row["from_email"] or row["username"] or "").strip(),
            "from_name": str(row["from_name"] or "").strip(),
            "use_tls": bool(row["use_tls"]),
            "use_ssl": bool(row["use_ssl"]),
        }

    env_host = (os.getenv("SMTP_HOST") or settings.SMTP_HOST or "").strip()
    if env_host:
        env_port = int(os.getenv("SMTP_PORT") or settings.SMTP_PORT or 587)
        env_user = (os.getenv("SMTP_USERNAME") or settings.SMTP_USERNAME or "").strip()
        env_pass = (os.getenv("SMTP_PASSWORD") or settings.SMTP_PASSWORD or "").strip()
        env_from = (os.getenv("SMTP_FROM_EMAIL") or settings.SMTP_FROM_EMAIL or env_user).strip()
        env_name = (os.getenv("SMTP_FROM_NAME") or settings.SMTP_FROM_NAME or "EduCloud ERP").strip()
        return {
            "source": "platform",
            "host": env_host,
            "port": env_port,
            "username": env_user,
            "password": env_pass,
            "from_email": env_from,
            "from_name": env_name,
            "use_tls": bool(settings.SMTP_USE_TLS),
            "use_ssl": bool(settings.SMTP_USE_SSL or env_port == 465),
        }
    return None


def _send_smtp_sync(
    cfg: dict[str, Any],
    *,
    recipient: str,
    subject: str,
    body: str,
) -> None:
    host = validate_smtp_host(cfg["host"])
    port = int(cfg.get("port", 587))
    use_ssl = bool(cfg.get("use_ssl", port == 465))
    use_tls = bool(cfg.get("use_tls", not use_ssl))
    username = str(cfg.get("username") or "").strip()
    password = str(cfg.get("password") or "")
    from_email = str(cfg.get("from_email") or username or "noreply@edu-ye.online").strip()
    from_name = str(cfg.get("from_name") or "").strip()

    msg = EmailMessage()
    msg["From"] = f"{from_name} <{from_email}>" if from_name else from_email
    msg["To"] = recipient.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body, charset="utf-8")

    smtp_cls = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_cls(host, port, timeout=10) as server:
        if not use_ssl and use_tls:
            server.ehlo()
            server.starttls()
            server.ehlo()
        if username and password:
            server.login(username, password)
        server.send_message(msg)


async def send_smtp_email_best_effort(
    db: AsyncSession,
    *,
    recipient: str | None,
    subject: str,
    body: str,
) -> tuple[bool, bool, str | None]:
    """Attempts SMTP delivery using tenant/platform config.

    Returns `(smtp_configured, email_dispatched, error_message)`. Never raises.
    """
    cfg = await get_effective_smtp_config(db)
    if not cfg:
        return False, False, None
    if not recipient or "@" not in recipient:
        return True, False, "Recipient email is missing."
    try:
        await asyncio.to_thread(_send_smtp_sync, cfg, recipient=recipient, subject=subject, body=body)
        return True, True, None
    except Exception as exc:
        return True, False, str(exc)[:240]


# ------------------------------------------------------------------
# 4. Invite / Reset Token Issuance (Audited + WhatsApp + Optional SMTP)
# ------------------------------------------------------------------
async def issue_user_password_token(
    db: AsyncSession,
    tenant: TenantContext,
    *,
    user_id: str,
    full_name_ar: str,
    full_name_en: str,
    email: str | None,
    phone: str | None,
    preferred_locale: str | None,
    purpose: Literal["SELF_RESET", "ADMIN_INVITE", "ADMIN_RESET"],
    ttl_minutes: int,
    created_by_user_id: str | None = None,
    channel: Literal["EMAIL", "SMS", "WHATSAPP", "LINK"] = "LINK",
    requested_ip: str | None = None,
    dispatch_email: bool = True,
) -> dict[str, Any]:
    raw_token, token_hash, raw_otp, otp_hash = generate_reset_token_and_otp()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO user_password_reset_tokens (
                    user_id, token_hash, otp_hash, purpose, channel,
                    requested_ip, expires_at, created_by_user_id
                )
                VALUES (
                    CAST(:uid AS uuid), :th, :oh, :purpose, :ch,
                    :ip, :exp, CAST(:created_by AS uuid)
                )
                RETURNING id::text AS id, expires_at
                """
            ),
            {
                "uid": user_id,
                "th": token_hash,
                "oh": otp_hash,
                "purpose": purpose,
                "ch": channel,
                "ip": (requested_ip or "")[:64] or None,
                "exp": expires_at,
                "created_by": created_by_user_id,
            },
        )
    ).mappings().one()

    base_url = tenant_public_base_url(tenant.slug, tenant.custom_domain)
    reset_url = f"{base_url}/reset-password?token={raw_token}"
    brand_cfg = tenant.branding_config if isinstance(tenant.branding_config, dict) else {}
    inst_ar = str(brand_cfg.get("brand_name_ar") or tenant.slug)
    inst_en = str(brand_cfg.get("brand_name_en") or tenant.slug)
    loc = (preferred_locale or tenant.default_locale or "ar").lower()

    if purpose == "ADMIN_INVITE":
        subject_ar = f"دعوة تفعيل حسابك في {inst_ar}"
        subject_en = f"Activate your {inst_en} account"
        wa_msg = (
            f"مرحباً {full_name_ar}،\n"
            f"تم إنشاء حسابك في منصة {inst_ar}.\n"
            f"يرجى فتح الرابط التالي لتعيين كلمة المرور وتفعيل الدخول (صالح لمدة {ttl_minutes // 60} ساعة):\n"
            f"{reset_url}"
            if loc.startswith("ar")
            else f"Hello {full_name_en},\n"
            f"Your account on {inst_en} is ready.\n"
            f"Open this one-time link to set your password (valid for {ttl_minutes // 60}h):\n"
            f"{reset_url}"
        )
    else:
        subject_ar = f"رابط إعادة تعيين كلمة المرور — {inst_ar}"
        subject_en = f"Password Reset Link — {inst_en}"
        wa_msg = (
            f"مرحباً {full_name_ar}،\n"
            f"استخدم الرابط التالي لإعادة تعيين كلمة المرور لحسابك في {inst_ar} (صالح لمدة {ttl_minutes} دقيقة):\n"
            f"{reset_url}"
            if loc.startswith("ar")
            else f"Hello {full_name_en},\n"
            f"Use this one-time link to reset your {inst_en} password (valid for {ttl_minutes} min):\n"
            f"{reset_url}"
        )

    whatsapp_url = build_whatsapp_share_url(phone=phone, message=wa_msg)
    subject = subject_ar if loc.startswith("ar") else subject_en

    smtp_configured = False
    email_dispatched = False
    email_error: str | None = None
    if dispatch_email and email:
        smtp_configured, email_dispatched, email_error = await send_smtp_email_best_effort(
            db,
            recipient=email,
            subject=subject,
            body=wa_msg,
        )
        # Also record in notification_outbox for visibility/worker retry
        await db.execute(
            text(
                """
                INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                VALUES ('EMAIL', :recipient, :subject, :body, :st)
                """
            ),
            {
                "recipient": email,
                "subject": subject,
                "body": wa_msg,
                "st": "SENT" if email_dispatched else "QUEUED",
            },
        )
    else:
        cfg = await get_effective_smtp_config(db)
        smtp_configured = cfg is not None

    return {
        "token_id": row["id"],
        "purpose": purpose,
        "reset_token": raw_token,
        "reset_url": reset_url,
        "whatsapp_url": whatsapp_url,
        "whatsapp_message": wa_msg,
        "expires_at": row["expires_at"].isoformat() if hasattr(row["expires_at"], "isoformat") else str(row["expires_at"]),
        "expires_in_minutes": ttl_minutes,
        "smtp_configured": smtp_configured,
        "email_dispatched": email_dispatched,
        "email_error": email_error,
    }


# ------------------------------------------------------------------
# 5. Control-Plane Global Directory Best-Effort Sync
# ------------------------------------------------------------------
async def register_global_user_directory_best_effort(
    *,
    tenant_id: str,
    identifiers: list[str | None],
) -> None:
    clean_idents = sorted({i.strip().lower() for i in identifiers if i and i.strip()})
    if not clean_idents:
        return
    try:
        async with ControlSessionLocal() as ctrl_db:
            for ident in clean_idents:
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO global_user_directory (identifier, tenant_id)
                        VALUES (:ident, CAST(:tid AS uuid))
                        ON CONFLICT (identifier, tenant_id) DO NOTHING
                        """
                    ),
                    {"ident": ident, "tid": tenant_id},
                )
            await ctrl_db.commit()
    except Exception:
        # Best-effort only; never block tenant user provisioning
        return


# ------------------------------------------------------------------
# 6. Institution-Adapted Role Titles & Descriptions
# ------------------------------------------------------------------
def adapt_role_metadata(
    code: str,
    default_en: str,
    default_ar: str,
    institution_type: str | None,
) -> dict[str, str]:
    inst = (institution_type or "K12_SCHOOL").upper()
    is_uni = inst in {"COLLEGE_UNIVERSITY", "UNIVERSITY", "HIGHER_ED", "COLLEGE"}
    is_inst = inst in {"TRAINING_INSTITUTE", "LANGUAGE_INSTITUTE", "VOCATIONAL_INSTITUTE", "ACADEMY"}
    is_nursery = inst in {"NURSERY", "KINDERGARTEN", "PRESCHOOL"}

    overrides: dict[str, tuple[str, str, str, str]] = {
        "SUPER_ADMIN": (
            "Institution Super Admin",
            "مدير النظام العام للمنشأة",
            "Full control over users, roles, finances, academics, and platform settings.",
            "صلاحيات كاملة على المستخدمين والأدوار والمالية والأكاديميا وإعدادات المنشأة.",
        ),
        "PRINCIPAL": (
            ("University President / Dean" if is_uni else "Institute Director" if is_inst else "Nursery Director" if is_nursery else "School Principal"),
            ("رئيس الجامعة / عميد الكلية" if is_uni else "مدير المعهد" if is_inst else "مدير الحضانة / الروضة" if is_nursery else "مدير المدرسة"),
            "Executive academic and administrative oversight, approvals, and user management.",
            "الإشراف الإداري والأكاديمي التنفيذي والاعتمادات وإدارة المستخدمين.",
        ),
        "REGISTRAR": (
            ("University Registrar & Admissions" if is_uni else "Trainee Admissions & Registration" if is_inst else "Admissions & Registrar"),
            ("عمادة القبول والتسجيل" if is_uni else "مسؤول تسجيل المتدربين" if is_inst else "مسؤول القبول والتسجيل"),
            "Student admissions, enrollment, academic records, and transcripts.",
            "إدارة القبول والتسجيل وملفات الطلاب والشهادات والانتقالات.",
        ),
        "FINANCE_MANAGER": (
            "Finance Director",
            "المدير المالي",
            "Budgets, General Ledger, tuition billing, approvals, and financial reports.",
            "إدارة الميزانية ودفتر الأستاذ العام والرسوم والاعتمادات والتقارير المالية.",
        ),
        "ACCOUNTANT": (
            "Accountant / Bursar",
            "المحاسب / أمين الصندوق",
            "Fee receipts, vouchers, accounts payable, fixed assets, and daily treasury.",
            "التحصيل والإيصالات والقيود اليومية والموردين والخزينة.",
        ),
        "HR_MANAGER": (
            "HR & Payroll Manager",
            "مدير الموارد البشرية والرواتب",
            "Staff contracts, biometric attendance, leaves, monthly payroll, and user provisioning.",
            "إدارة عقود الموظفين والبصمة والإجازات ومسيرات الرواتب وإنشاء الحسابات.",
        ),
        "TEACHER": (
            ("Faculty Member / Lecturer" if is_uni else "Certified Trainer" if is_inst else "Early Childhood Educator" if is_nursery else "Teacher"),
            ("عضو هيئة تدريس / محاضر" if is_uni else "مدرب معتمد" if is_inst else "مربية / معلمة صف" if is_nursery else "معلم"),
            "Lectures/classes, attendance, gradebook, LMS courses, and exams.",
            "تدريس المقررات ورصد الحضور والدرجات وإدارة التعلم الإلكتروني والاختبارات.",
        ),
        "ACADEMIC_COORDINATOR": (
            ("Department Head / Academic Coordinator" if is_uni else "Academic Coordinator"),
            ("رئيس القسم / المنسق الأكاديمي" if is_uni else "المنسق الأكاديمي"),
            "Curriculum planning, lecture attendance monitoring, and quality assurance.",
            "تنسيق المناهج ومتابعة المحاضرات والالتزام الأكاديمي.",
        ),
        "TRANSPORT_MANAGER": (
            ("University Shuttle & Fleet Officer" if is_uni else "Institute Transport & Logistics Officer" if is_inst else "Transport & Fleet Officer"),
            ("مشرف النقل الجامعي والأسطول" if is_uni else "مشرف النقل واللوجستيات" if is_inst else "مشرف النقل والحافلات"),
            ("Campus shuttle routes, university fleet schedules, and trip logs." if is_uni else "Trainee shuttle routes and institute field-visit transport." if is_inst else "Bus routes, student transport assignments, and boarding logs."),
            ("إدارة خطوط النقل الجامعي وحافلات الحرم وتتبع الرحلات." if is_uni else "إدارة مسارات نقل المتدربين والرحلات الميدانية للمعهد." if is_inst else "إدارة خطوط النقل والحافلات وتتبع صعود ونزول الطلاب."),
        ),
        "TRANSPORT_SUPERVISOR": (
            ("University Shuttle & Fleet Officer" if is_uni else "Institute Transport & Logistics Officer" if is_inst else "Transport & Fleet Officer"),
            ("مشرف النقل الجامعي والأسطول" if is_uni else "مشرف النقل واللوجستيات" if is_inst else "مشرف النقل والحافلات"),
            ("Campus shuttle routes, university fleet schedules, and trip logs." if is_uni else "Trainee shuttle routes and institute field-visit transport." if is_inst else "Bus routes, student transport assignments, and boarding logs."),
            ("إدارة خطوط النقل الجامعي وحافلات الحرم وتتبع الرحلات." if is_uni else "إدارة مسارات نقل المتدربين والرحلات الميدانية للمعهد." if is_inst else "إدارة خطوط النقل والحافلات وتتبع صعود ونزول الطلاب."),
        ),
        "LIBRARIAN_STORE": (
            ("University Librarian & Storekeeper" if is_uni else "Institute Librarian & Storekeeper" if is_inst else "Library & Early Learning Supplies" if is_nursery else "Librarian & Storekeeper"),
            ("أمين المكتبة الجامعية والمستودعات" if is_uni else "أمين المكتبة والمستودعات" if is_inst else "أمين مكتبة الروضة والمستلزمات" if is_nursery else "أمين المكتبة والمخازن"),
            ("University library catalog, borrowing, academic references, and campus storehouses." if is_uni else "Institute library catalog, borrowing, academic references, and storehouses." if is_inst else "Storybooks, early-learning kits, and nursery supplies inventory." if is_nursery else "Library catalog, book circulation, textbooks, and store inventory."),
            ("إدارة المكتبة الجامعية والإعارة والمراجع الأكاديمية والمستودعات" if (is_uni or is_inst) else "إدارة مكتبة الروضة والقصص المصورة ومستلزمات الأنشطة." if is_nursery else "إدارة المكتبة والإعارة والمخزون والكتب المدرسية."),
        ),
        "LIBRARIAN": (
            ("University Librarian & Storekeeper" if is_uni else "Institute Librarian & Storekeeper" if is_inst else "Library & Early Learning Supplies" if is_nursery else "Librarian & Storekeeper"),
            ("أمين المكتبة الجامعية والمستودعات" if is_uni else "أمين المكتبة والمستودعات" if is_inst else "أمين مكتبة الروضة والمستلزمات" if is_nursery else "أمين المكتبة والمخازن"),
            ("University library catalog, borrowing, academic references, and campus storehouses." if is_uni else "Institute library catalog, borrowing, academic references, and storehouses." if is_inst else "Storybooks, early-learning kits, and nursery supplies inventory." if is_nursery else "Library catalog, book circulation, textbooks, and store inventory."),
            ("إدارة المكتبة الجامعية والإعارة والمراجع الأكاديمية والمستودعات" if (is_uni or is_inst) else "إدارة مكتبة الروضة والقصص المصورة ومستلزمات الأنشطة." if is_nursery else "إدارة المكتبة والإعارة والمخزون والكتب المدرسية."),
        ),
        "MINISTRY_AUDITOR": (
            "Ministry / Compliance Auditor",
            "مراقب الوزارة / التدقيق والامتثال",
            "Read-only compliance oversight, attendance summaries, and grant audits.",
            "صلاحيات الرقابة والتدقيق وتقارير الامتثال الحكومي.",
        ),
        "PARENT": (
            "Parent / Guardian",
            "ولي الأمر",
            "Portal access to track children's attendance, grades, invoices, and messages.",
            "بوابة ولي الأمر لمتابعة حضور الأبناء ودرجاتهم وفواتيرهم والرسائل.",
        ),
        "STUDENT": (
            ("University Student" if is_uni else "Trainee" if is_inst else "Student"),
            ("طالب جامعي" if is_uni else "متدرب" if is_inst else "طالب"),
            "Student portal for courses, LMS, exams, grades, and credentials.",
            "بوابة الطالب للمقررات والتعلم الإلكتروني والاختبارات والدرجات والشهادات.",
        ),
    }

    if code in overrides:
        en, ar, desc_en, desc_ar = overrides[code]
        return {
            "name_en": en,
            "name_ar": ar,
            "description_en": desc_en,
            "description_ar": desc_ar,
        }
    return {
        "name_en": default_en,
        "name_ar": default_ar,
        "description_en": default_en,
        "description_ar": default_ar,
    }
