"""Stackable Credentials, Retroactive Out-of-Order Stacking, HMAC-SHA256 Signing & Open Badges 3.0 Engine (Phase U3)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.tenancy as tenancy_mod
from app.core.tenancy import TenantContext, settings

_ALNUM_RE = re.compile(r"[^A-Za-z0-9]")


def _credential_signing_secret() -> str:
    return (
        os.getenv("CREDENTIAL_SIGNING_SECRET")
        or os.getenv("DOCUMENT_QR_SIGNING_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or "dev-credential-hmac-signing-secret-replace-in-prod"
    )


def tenant_code_prefix(tenant_slug: str) -> str:
    """Builds a crisp uppercase alphanumeric tenant prefix for dashed Verification IDs (e.g. 'msu' -> 'MSU')."""
    cleaned = _ALNUM_RE.sub("", (tenant_slug or "").strip()).upper()
    if not cleaned:
        return "EDU"
    return cleaned[:5]


def generate_dashed_verification_code(prefix: str = "EDU") -> str:
    """Generate a human-readable dashed verification ID (e.g., MSU-482-910-375)."""
    g1 = secrets.randbelow(900) + 100
    g2 = secrets.randbelow(900) + 100
    g3 = secrets.randbelow(900) + 100
    lead = tenant_code_prefix(prefix)
    return f"{lead}-{g1}-{g2}-{g3}"


def canonical_issued_iso(dt: datetime | str | None) -> str:
    """Canonical UTC ISO-8601 timestamp (second precision) for deterministic HMAC verification."""
    if isinstance(dt, str):
        parsed = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    elif isinstance(dt, datetime):
        parsed = dt
    else:
        parsed = datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def compute_credential_signature(
    *,
    verification_code: str,
    user_id: str,
    credential_kind: str,
    issued_at: datetime | str,
    secret_key: str | None = None,
) -> str:
    """Computes an HMAC-SHA256 cryptographic signature over immutable credential identity fields."""
    key = secret_key or _credential_signing_secret()
    issued_iso = canonical_issued_iso(issued_at)
    payload = f"{verification_code.strip().upper()}|{str(user_id).strip().lower()}|{credential_kind.strip().upper()}|{issued_iso}".encode("utf-8")
    return hmac.new(key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify_credential_signature(credential: dict[str, Any], *, secret_key: str | None = None) -> bool:
    """Verifies the stored HMAC-SHA256 signature in constant time."""
    stored = str(credential.get("signature_sha256") or "").strip().lower()
    if not stored:
        return False
    expected = compute_credential_signature(
        verification_code=str(credential.get("verification_code") or ""),
        user_id=str(credential.get("user_id") or ""),
        credential_kind=str(credential.get("credential_kind") or ""),
        issued_at=credential.get("issued_at"),
        secret_key=secret_key,
    ).lower()
    return hmac.compare_digest(stored, expected)


def hash_holder_email(email: str | None) -> str | None:
    """Returns SHA-256 hex digest of normalized lowercase email (zero raw PII in control plane)."""
    if not email or not isinstance(email, str):
        return None
    norm = email.strip().lower()
    if not norm or "@" not in norm:
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def mask_email(email: str | None) -> str | None:
    """Returns privacy-masked email for public verification responses (e.g., a***@msu.edu.ye)."""
    if not email or "@" not in email:
        return None
    local, domain = email.strip().split("@", 1)
    if len(local) <= 1:
        masked_local = "*"
    elif len(local) == 2:
        masked_local = local[0] + "*"
    else:
        masked_local = local[0] + ("*" * min(4, len(local) - 2)) + local[-1]
    return f"{masked_local}@{domain}"


def build_public_verify_base_url(
    *,
    tenant_slug: str | None = None,
    custom_domain: str | None = None,
) -> str:
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    if custom_domain and "." in custom_domain:
        return f"https://{custom_domain.strip().lower()}"
    if tenant_slug and tenant_slug.strip():
        return f"https://{tenant_slug.strip().lower()}.{base_domain}"
    return f"https://{base_domain}"


def build_linkedin_add_certification_url(
    *,
    credential_name: str,
    organization_name: str,
    issue_year: int,
    issue_month: int,
    verification_code: str,
    public_verify_base_url: str,
) -> str:
    """Official 1-click LinkedIn 'Add to Profile -> Licenses & Certifications' deep-link."""
    cert_url = f"{public_verify_base_url.rstrip('/')}/verify?code={verification_code}"
    params = {
        "startTask": "CERTIFICATION_NAME",
        "name": credential_name,
        "organizationName": organization_name,
        "issueYear": str(issue_year),
        "issueMonth": str(issue_month),
        "certId": verification_code,
        "certUrl": cert_url,
    }
    return f"https://www.linkedin.com/profile/add?{urlencode(params)}"


def build_openbadge_v3_assertion(
    *,
    credential: dict[str, Any],
    institution_name_en: str,
    institution_name_ar: str,
    institution_logo_url: str | None,
    public_verify_base_url: str,
) -> dict[str, Any]:
    """Builds a W3C Open Badges 3.0 / Verifiable Credential 2.0 JSON-LD assertion."""
    code = str(credential["verification_code"])
    base = public_verify_base_url.rstrip("/")
    verify_url = f"{base}/verify?code={code}"
    assertion_id = f"{base}/api/v1/public/credentials/openbadge/{code}"
    issued_iso = canonical_issued_iso(credential.get("issued_at"))
    kind = str(credential.get("credential_kind") or "COURSE_CERT")
    is_revoked = credential.get("revoked_at") is not None

    achievement: dict[str, Any] = {
        "id": f"{base}/api/v1/public/credentials/openbadge/{code}#achievement",
        "type": ["Achievement"],
        "achievementType": kind,
        "name": str(credential.get("title_en") or credential.get("title_ar") or "Verifiable Credential"),
        "description": str(credential.get("title_ar") or credential.get("title_en") or ""),
        "criteria": {
            "narrative": (
                f"Issued upon verified mastery completion ({credential.get('score_percent')}%) "
                if credential.get("score_percent") is not None
                else "Issued upon verified academic program completion."
            )
        },
    }
    if institution_logo_url:
        logo_full = institution_logo_url if institution_logo_url.startswith("http") else f"{base}{institution_logo_url}"
        achievement["image"] = {"id": logo_full, "type": "Image"}

    subject: dict[str, Any] = {
        "id": f"urn:educloud:credential-holder:{code}",
        "type": ["AchievementSubject"],
        "name": str(credential.get("holder_full_name") or ""),
        "achievement": achievement,
    }
    if credential.get("score_percent") is not None:
        subject["result"] = [
            {
                "type": ["Result"],
                "value": f"{float(credential['score_percent']):.2f}%",
                "status": "Completed",
            }
        ]
    if credential.get("cefr_level"):
        subject["cefrLevel"] = str(credential["cefr_level"])

    return {
        "@context": [
            "https://www.w3.org/ns/credentials/v2",
            "https://purl.imsglobal.org/spec/ob/v3p0/context-3.0.3.json",
        ],
        "id": assertion_id,
        "type": ["VerifiableCredential", "OpenBadgeCredential"],
        "name": str(credential.get("title_en") or credential.get("title_ar") or "Credential"),
        "issuer": {
            "id": base,
            "type": ["Profile"],
            "name": institution_name_en,
            "alternateName": institution_name_ar,
            "url": base,
        },
        "validFrom": issued_iso,
        "credentialStatus": {
            "id": verify_url,
            "type": "EduCloudCredentialRegistryStatus",
            "status": "REVOKED" if is_revoked else "VALID",
            "revokedAt": canonical_issued_iso(credential["revoked_at"]) if is_revoked else None,
        },
        "credentialSubject": subject,
        "evidence": [
            {
                "id": verify_url,
                "type": ["Evidence"],
                "name": "Instant Public Verification Portal",
                "description": f"Verification ID: {code}",
            }
        ],
        "proof": {
            "type": "HmacSha256CredentialProof2026",
            "created": issued_iso,
            "proofPurpose": "assertionMethod",
            "verificationMethod": verify_url,
            "signatureSha256": str(credential.get("signature_sha256") or ""),
            "signatureValid": verify_credential_signature(credential),
        },
    }


async def load_institution_identity(db: AsyncSession, tenant: TenantContext) -> dict[str, Any]:
    """Loads issuing institution display names and logo from tenant branding."""
    row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url, primary_color, accent_color
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    t_cfg = dict(tenant.branding_config or {})
    name_en = (
        (row["brand_name_en"] if row else None)
        or t_cfg.get("brand_name_en")
        or tenant.slug.replace("-", " ").title()
    )
    name_ar = (
        (row["brand_name_ar"] if row else None)
        or t_cfg.get("brand_name_ar")
        or name_en
    )
    logo_url = (row["logo_light_url"] if row else None) or t_cfg.get("logo_light_url")
    return {
        "institution_name_en": name_en,
        "institution_name_ar": name_ar,
        "institution_logo_url": logo_url,
        "primary_color": (row["primary_color"] if row else None) or t_cfg.get("primary_color") or "#1E3A8A",
        "accent_color": (row["accent_color"] if row else None) or t_cfg.get("accent_color") or "#D97706",
    }


async def resolve_canonical_holder_info(db: AsyncSession, user_id: str) -> dict[str, Any]:
    """Reads the learner's latest canonical name & email from `users` / `students`."""
    row = (
        await db.execute(
            text(
                """
                SELECT u.id::text AS user_id,
                       u.username,
                       u.email,
                       u.full_name_en AS user_name_en,
                       u.full_name_ar AS user_name_ar,
                       u.preferred_locale,
                       u.updated_at AS user_updated_at,
                       s.full_name_en AS student_name_en,
                       s.full_name_ar AS student_name_ar,
                       s.admission_no,
                       s.updated_at AS student_updated_at
                FROM users u
                LEFT JOIN students s ON s.user_id = u.id
                WHERE u.id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().first()
    if not row:
        return {
            "user_id": str(user_id),
            "full_name_en": "Learner",
            "full_name_ar": "متعلم",
            "canonical_full_name": "Learner",
            "email": None,
            "preferred_locale": "ar",
            "admission_no": None,
        }

    u_upd = row["user_updated_at"]
    s_upd = row["student_updated_at"]
    prefer_student = bool(s_upd and u_upd and s_upd > u_upd)

    if prefer_student:
        name_en = (row["student_name_en"] or row["user_name_en"] or row["username"] or "Learner").strip()
        name_ar = (row["student_name_ar"] or row["user_name_ar"] or name_en).strip()
    else:
        name_en = (row["user_name_en"] or row["student_name_en"] or row["username"] or "Learner").strip()
        name_ar = (row["user_name_ar"] or row["student_name_ar"] or name_en).strip()

    pref = str(row["preferred_locale"] or "ar").lower()
    canonical = name_ar if (pref == "ar" and name_ar) else (name_en or name_ar)

    return {
        "user_id": row["user_id"],
        "full_name_en": name_en,
        "full_name_ar": name_ar,
        "canonical_full_name": canonical,
        "email": row["email"].strip() if row.get("email") else None,
        "preferred_locale": pref,
        "admission_no": row.get("admission_no"),
    }


async def sync_credential_to_control_registry(
    control_db: AsyncSession | None,
    *,
    tenant_id: str,
    tenant_slug: str,
    verification_code: str,
    credential_kind: str,
    holder_email: str | None,
    issued_at: datetime,
    revoked_at: datetime | None = None,
) -> None:
    """Upserts verification index record into `erp_control_plane.global_credential_registry` (zero raw PII)."""
    email_hash = hash_holder_email(holder_email)
    stmt = text(
        """
        INSERT INTO global_credential_registry (
            verification_code, tenant_id, tenant_slug, credential_kind,
            holder_email_hash, issued_at, revoked_at
        )
        VALUES (
            :code, CAST(:tid AS uuid), :slug, :kind,
            :email_hash, :issued_at, :revoked_at
        )
        ON CONFLICT (verification_code) DO UPDATE
        SET holder_email_hash = COALESCE(EXCLUDED.holder_email_hash, global_credential_registry.holder_email_hash),
            revoked_at = EXCLUDED.revoked_at
        """
    )
    params = {
        "code": verification_code.strip().upper(),
        "tid": str(tenant_id),
        "slug": tenant_slug.strip().lower(),
        "kind": credential_kind.strip().upper(),
        "email_hash": email_hash,
        "issued_at": issued_at,
        "revoked_at": revoked_at,
    }
    if control_db is not None:
        await control_db.execute(stmt, params)
    else:
        async with tenancy_mod.ControlSessionLocal() as cdb:
            await cdb.execute(stmt, params)
            await cdb.commit()


async def _allocate_unique_verification_code(
    db: AsyncSession,
    control_db: AsyncSession | None,
    tenant_slug: str,
) -> str:
    """Generates a collision-free dashed verification code checked against tenant DB & control registry."""
    prefix = tenant_code_prefix(tenant_slug)
    for _ in range(15):
        candidate = generate_dashed_verification_code(prefix)
        in_tenant = (
            await db.execute(
                text("SELECT 1 FROM issued_verifiable_credentials WHERE verification_code = :code LIMIT 1"),
                {"code": candidate},
            )
        ).scalar_one_or_none()
        if in_tenant:
            continue
        if control_db is not None:
            in_ctrl = (
                await control_db.execute(
                    text("SELECT 1 FROM global_credential_registry WHERE verification_code = :code LIMIT 1"),
                    {"code": candidate},
                )
            ).scalar_one_or_none()
        else:
            async with tenancy_mod.ControlSessionLocal() as cdb:
                in_ctrl = (
                    await cdb.execute(
                        text("SELECT 1 FROM global_credential_registry WHERE verification_code = :code LIMIT 1"),
                        {"code": candidate},
                    )
                ).scalar_one_or_none()
        if not in_ctrl:
            return candidate
    raise RuntimeError("Failed to generate unique verification code after 15 retries.")


def enrich_credential_payload(
    row: dict[str, Any],
    *,
    tenant: TenantContext,
    institution: dict[str, Any],
    mask_pii: bool = False,
) -> dict[str, Any]:
    """Enriches a credential DB row with LinkedIn 1-click URL, verify URL, PDF URLs, OpenBadge URL, and signature check."""
    out = dict(row)
    code = str(out["verification_code"])
    base_url = build_public_verify_base_url(
        tenant_slug=tenant.slug,
        custom_domain=tenant.custom_domain,
    )
    verify_url = f"{base_url}/verify?code={code}"

    issued_dt = out.get("issued_at")
    if isinstance(issued_dt, str):
        parsed_dt = datetime.fromisoformat(issued_dt.replace("Z", "+00:00"))
    elif isinstance(issued_dt, datetime):
        parsed_dt = issued_dt
    else:
        parsed_dt = datetime.now(timezone.utc)

    cred_name_en = str(out.get("title_en") or out.get("title_ar") or "Certificate")
    org_name = str(institution.get("institution_name_en") or institution.get("institution_name_ar") or tenant.slug)

    linkedin_url = build_linkedin_add_certification_url(
        credential_name=cred_name_en,
        organization_name=org_name,
        issue_year=parsed_dt.year,
        issue_month=parsed_dt.month,
        verification_code=code,
        public_verify_base_url=base_url,
    )

    sig_valid = verify_credential_signature(out)
    is_revoked = out.get("revoked_at") is not None

    breakdown = out.get("course_breakdown_json") or []
    if isinstance(breakdown, str):
        try:
            breakdown = json.loads(breakdown)
        except ValueError:
            breakdown = []

    out["course_breakdown_json"] = breakdown
    out["score_percent"] = float(out["score_percent"]) if out.get("score_percent") is not None else None
    out["total_hours"] = float(out["total_hours"]) if out.get("total_hours") is not None else None
    out["issued_at"] = canonical_issued_iso(parsed_dt)
    out["revoked_at"] = canonical_issued_iso(out["revoked_at"]) if is_revoked else None
    out["status"] = "REVOKED" if is_revoked else "VALID"
    out["signature_valid"] = sig_valid
    out["verified"] = (not is_revoked) and sig_valid
    out["verify_url"] = verify_url
    out["linkedin_add_url"] = linkedin_url
    out["openbadge_url"] = f"{base_url}/api/v1/public/credentials/openbadge/{code}"
    out["pdf_url_ar"] = f"/api/v1/credentials/{out['id']}/pdf?lang=ar"
    out["pdf_url_en"] = f"/api/v1/credentials/{out['id']}/pdf?lang=en"
    out["tenant_slug"] = tenant.slug
    out["institution_name_en"] = institution["institution_name_en"]
    out["institution_name_ar"] = institution["institution_name_ar"]
    out["institution_logo_url"] = institution["institution_logo_url"]
    if mask_pii:
        out["holder_email_masked"] = mask_email(out.get("holder_email"))
        out.pop("holder_email", None)
    return out


async def _insert_credential_row(
    db: AsyncSession,
    control_db: AsyncSession | None,
    tenant: TenantContext,
    *,
    credential_kind: str,
    user_id: str,
    holder_full_name: str,
    holder_email: str | None,
    title_ar: str,
    title_en: str,
    lms_course_id: str | None = None,
    program_id: str | None = None,
    paired_credential_id: str | None = None,
    score_percent: float | None = None,
    total_hours: float | None = None,
    cefr_level: str | None = None,
    course_breakdown: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    code = await _allocate_unique_verification_code(db, control_db, tenant.slug)
    issued_at = datetime.now(timezone.utc).replace(microsecond=0)
    sig = compute_credential_signature(
        verification_code=code,
        user_id=user_id,
        credential_kind=credential_kind,
        issued_at=issued_at,
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO issued_verifiable_credentials (
                    verification_code, credential_kind, user_id,
                    holder_full_name, holder_email,
                    title_ar, title_en,
                    lms_course_id, program_id, paired_credential_id,
                    score_percent, total_hours, cefr_level,
                    course_breakdown_json, signature_sha256, issued_at
                )
                VALUES (
                    :code, :kind, CAST(:uid AS uuid),
                    :holder_name, :holder_email,
                    :title_ar, :title_en,
                    CAST(:cid AS uuid), CAST(:pid AS uuid), CAST(:paired_id AS uuid),
                    CAST(:score AS numeric), CAST(:hours AS numeric), :cefr,
                    CAST(:breakdown AS jsonb), :sig, :issued_at
                )
                RETURNING id::text AS id, verification_code, credential_kind,
                          user_id::text AS user_id, holder_full_name, holder_email,
                          title_ar, title_en,
                          lms_course_id::text AS lms_course_id,
                          program_id::text AS program_id,
                          paired_credential_id::text AS paired_credential_id,
                          score_percent::float AS score_percent,
                          total_hours::float AS total_hours,
                          cefr_level, course_breakdown_json,
                          signature_sha256, issued_at, revoked_at, revoke_reason
                """
            ),
            {
                "code": code,
                "kind": credential_kind,
                "uid": str(user_id),
                "holder_name": holder_full_name[:220],
                "holder_email": holder_email[:180] if holder_email else None,
                "title_ar": title_ar[:240],
                "title_en": title_en[:240],
                "cid": lms_course_id,
                "pid": program_id,
                "paired_id": paired_credential_id,
                "score": round(float(score_percent), 2) if score_percent is not None else None,
                "hours": round(float(total_hours), 2) if total_hours is not None else None,
                "cefr": cefr_level,
                "breakdown": json.dumps(course_breakdown or [], ensure_ascii=False),
                "sig": sig,
                "issued_at": issued_at,
            },
        )
    ).mappings().one()

    await sync_credential_to_control_registry(
        control_db,
        tenant_id=tenant.tenant_id,
        tenant_slug=tenant.slug,
        verification_code=code,
        credential_kind=credential_kind,
        holder_email=holder_email,
        issued_at=issued_at,
        revoked_at=None,
    )
    return dict(row)


async def issue_course_and_evaluate_stackable_programs(
    db: AsyncSession,
    control_db: AsyncSession | None,
    tenant: TenantContext,
    user_id: str,
    lms_course_id: str | None = None,
) -> dict[str, Any]:
    """
    Idempotent Stackable Credential Issuance & Retroactive Out-of-Order Program Stacking Engine.

    1. Issues (or returns existing active) `COURSE_CERT` for `lms_course_id` (or every passed course
       when `lms_course_id` is None).
    2. Evaluates all active `stackable_credential_programs` (`auto_issue_on_completion = TRUE`):
       if the learner has passed ALL `is_required = TRUE` courses in ANY order—including courses
       completed prior to program creation—automatically issues:
         - `PROGRAM_CERT` (or `MASTER_TRACK_CERT` when `program_type == 'EXECUTIVE_MASTER'`), AND
         - `CONFIRMATION_LETTER` (when `include_confirmation_letter == TRUE`) with complete
           `course_breakdown_json` (titles AR/EN, hours, completion date, and achieved score %).
    """
    holder = await resolve_canonical_holder_info(db, user_id)
    institution = await load_institution_identity(db, tenant)

    passed_rows = (
        await db.execute(
            text(
                """
                SELECT p.lms_course_id::text AS lms_course_id,
                       p.best_quiz_score::float AS best_quiz_score,
                       p.completed_at,
                       p.updated_at,
                       c.code,
                       c.title_ar,
                       c.title_en,
                       c.estimated_hours::float AS estimated_hours
                FROM learner_chapter_progress p
                JOIN lms_courses c ON c.id = p.lms_course_id
                WHERE p.user_id = CAST(:uid AS uuid)
                  AND p.quiz_passed = TRUE
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()

    passed_by_course: dict[str, dict[str, Any]] = {r["lms_course_id"]: dict(r) for r in passed_rows}
    newly_issued: list[dict[str, Any]] = []
    course_credential_out: dict[str, Any] | None = None

    # 1. Ensure COURSE_CERT for target course (or all passed courses during reconciliation)
    target_course_ids = (
        [str(lms_course_id)]
        if lms_course_id and str(lms_course_id) in passed_by_course
        else list(passed_by_course.keys())
    )

    for cid in target_course_ids:
        c_info = passed_by_course[cid]
        existing_cc = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           paired_credential_id::text AS paired_credential_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE user_id = CAST(:uid AS uuid)
                      AND lms_course_id = CAST(:cid AS uuid)
                      AND credential_kind = 'COURSE_CERT'
                      AND revoked_at IS NULL
                    ORDER BY issued_at DESC
                    LIMIT 1
                    """
                ),
                {"uid": str(user_id), "cid": cid},
            )
        ).mappings().first()

        if existing_cc:
            cc_row = dict(existing_cc)
            # Keep best score updated if learner improved on a free retake
            new_score = c_info.get("best_quiz_score")
            if new_score is not None and (cc_row.get("score_percent") is None or float(new_score) > float(cc_row["score_percent"])):
                await db.execute(
                    text(
                        """
                        UPDATE issued_verifiable_credentials
                        SET score_percent = CAST(:sc AS numeric), updated_at = NOW()
                        WHERE id = CAST(:id AS uuid)
                        """
                    ),
                    {"sc": round(float(new_score), 2), "id": cc_row["id"]},
                )
                cc_row["score_percent"] = round(float(new_score), 2)
        else:
            cc_row = await _insert_credential_row(
                db,
                control_db,
                tenant,
                credential_kind="COURSE_CERT",
                user_id=user_id,
                holder_full_name=holder["canonical_full_name"],
                holder_email=holder["email"],
                title_ar=c_info["title_ar"],
                title_en=c_info["title_en"],
                lms_course_id=cid,
                score_percent=c_info.get("best_quiz_score"),
                total_hours=c_info.get("estimated_hours"),
                course_breakdown=[
                    {
                        "lms_course_id": cid,
                        "code": c_info["code"],
                        "title_ar": c_info["title_ar"],
                        "title_en": c_info["title_en"],
                        "hours": float(c_info.get("estimated_hours") or 0.0),
                        "score_percent": float(c_info.get("best_quiz_score") or 100.0),
                        "completed_at": canonical_issued_iso(c_info.get("completed_at") or c_info.get("updated_at")),
                    }
                ],
            )
            newly_issued.append(enrich_credential_payload(cc_row, tenant=tenant, institution=institution))

        if lms_course_id and cid == str(lms_course_id):
            course_credential_out = enrich_credential_payload(cc_row, tenant=tenant, institution=institution)

    # 2. Scan ALL active stackable programs for retroactive/out-of-order completion unlock
    programs = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, program_type, title_ar, title_en,
                       estimated_total_hours::float AS estimated_total_hours,
                       auto_issue_on_completion, include_confirmation_letter
                FROM stackable_credential_programs
                WHERE is_active = TRUE AND auto_issue_on_completion = TRUE
                ORDER BY created_at ASC
                """
            )
        )
    ).mappings().all()

    unlocked_programs: list[dict[str, Any]] = []
    for prog in programs:
        pid = prog["id"]
        pc_rows = (
            await db.execute(
                text(
                    """
                    SELECT spc.lms_course_id::text AS lms_course_id,
                           spc.sort_order,
                           spc.is_required,
                           c.code, c.title_ar, c.title_en,
                           c.estimated_hours::float AS estimated_hours
                    FROM stackable_program_courses spc
                    JOIN lms_courses c ON c.id = spc.lms_course_id
                    WHERE spc.program_id = CAST(:pid AS uuid)
                    ORDER BY spc.sort_order ASC, spc.created_at ASC
                    """
                ),
                {"pid": pid},
            )
        ).mappings().all()

        required_courses = [r for r in pc_rows if r["is_required"]]
        if not required_courses:
            continue
        if not all(r["lms_course_id"] in passed_by_course for r in required_courses):
            continue

        # Learner completed ALL required courses (in ANY order, even retroactively)!
        breakdown: list[dict[str, Any]] = []
        total_hours = 0.0
        scores: list[float] = []
        for r in pc_rows:
            cid = r["lms_course_id"]
            if cid not in passed_by_course:
                continue
            p_rec = passed_by_course[cid]
            hrs = float(r.get("estimated_hours") or p_rec.get("estimated_hours") or 0.0)
            sc = float(p_rec.get("best_quiz_score") if p_rec.get("best_quiz_score") is not None else 100.0)
            total_hours += hrs
            scores.append(sc)
            breakdown.append(
                {
                    "lms_course_id": cid,
                    "code": r["code"],
                    "title_ar": r["title_ar"],
                    "title_en": r["title_en"],
                    "hours": hrs,
                    "score_percent": round(sc, 2),
                    "completed_at": canonical_issued_iso(p_rec.get("completed_at") or p_rec.get("updated_at")),
                }
            )

        if total_hours <= 0 and float(prog.get("estimated_total_hours") or 0) > 0:
            total_hours = float(prog["estimated_total_hours"])
        avg_score = round(sum(scores) / len(scores), 2) if scores else 100.0
        prog_kind = (
            "MASTER_TRACK_CERT"
            if str(prog["program_type"]).upper() == "EXECUTIVE_MASTER"
            else "PROGRAM_CERT"
        )

        existing_prog_cert = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           paired_credential_id::text AS paired_credential_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE user_id = CAST(:uid AS uuid)
                      AND program_id = CAST(:pid AS uuid)
                      AND credential_kind = :kind
                      AND revoked_at IS NULL
                    ORDER BY issued_at DESC
                    LIMIT 1
                    """
                ),
                {"uid": str(user_id), "pid": pid, "kind": prog_kind},
            )
        ).mappings().first()

        prog_newly_unlocked = False
        if existing_prog_cert:
            prog_cred_row = dict(existing_prog_cert)
        else:
            prog_cred_row = await _insert_credential_row(
                db,
                control_db,
                tenant,
                credential_kind=prog_kind,
                user_id=user_id,
                holder_full_name=holder["canonical_full_name"],
                holder_email=holder["email"],
                title_ar=prog["title_ar"],
                title_en=prog["title_en"],
                program_id=pid,
                score_percent=avg_score,
                total_hours=total_hours,
                course_breakdown=breakdown,
            )
            prog_newly_unlocked = True
            newly_issued.append(enrich_credential_payload(prog_cred_row, tenant=tenant, institution=institution))

        letter_cred_out: dict[str, Any] | None = None
        if prog["include_confirmation_letter"]:
            existing_letter = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, verification_code, credential_kind,
                               user_id::text AS user_id, holder_full_name, holder_email,
                               title_ar, title_en,
                               lms_course_id::text AS lms_course_id,
                               program_id::text AS program_id,
                               paired_credential_id::text AS paired_credential_id,
                               score_percent::float AS score_percent,
                               total_hours::float AS total_hours,
                               cefr_level, course_breakdown_json,
                               signature_sha256, issued_at, revoked_at, revoke_reason
                        FROM issued_verifiable_credentials
                        WHERE user_id = CAST(:uid AS uuid)
                          AND program_id = CAST(:pid AS uuid)
                          AND credential_kind = 'CONFIRMATION_LETTER'
                          AND revoked_at IS NULL
                        ORDER BY issued_at DESC
                        LIMIT 1
                        """
                    ),
                    {"uid": str(user_id), "pid": pid},
                )
            ).mappings().first()

            if existing_letter:
                letter_row = dict(existing_letter)
            else:
                letter_row = await _insert_credential_row(
                    db,
                    control_db,
                    tenant,
                    credential_kind="CONFIRMATION_LETTER",
                    user_id=user_id,
                    holder_full_name=holder["canonical_full_name"],
                    holder_email=holder["email"],
                    title_ar=f"خطاب تأكيد رسمي — {prog['title_ar']}",
                    title_en=f"Signed Confirmation Letter — {prog['title_en']}",
                    program_id=pid,
                    paired_credential_id=prog_cred_row["id"],
                    score_percent=avg_score,
                    total_hours=total_hours,
                    course_breakdown=breakdown,
                )
                # Bi-directionally link the Program Cert to its Confirmation Letter
                await db.execute(
                    text(
                        """
                        UPDATE issued_verifiable_credentials
                        SET paired_credential_id = CAST(:letter_id AS uuid), updated_at = NOW()
                        WHERE id = CAST(:prog_cert_id AS uuid)
                        """
                    ),
                    {"letter_id": letter_row["id"], "prog_cert_id": prog_cred_row["id"]},
                )
                prog_cred_row["paired_credential_id"] = letter_row["id"]
                newly_issued.append(enrich_credential_payload(letter_row, tenant=tenant, institution=institution))
            letter_cred_out = enrich_credential_payload(letter_row, tenant=tenant, institution=institution)

        unlocked_programs.append(
            {
                "program_id": pid,
                "program_code": prog["code"],
                "program_type": prog["program_type"],
                "title_ar": prog["title_ar"],
                "title_en": prog["title_en"],
                "newly_unlocked": prog_newly_unlocked,
                "program_credential": enrich_credential_payload(prog_cred_row, tenant=tenant, institution=institution),
                "confirmation_letter": letter_cred_out,
            }
        )

    return {
        "course_credential": course_credential_out,
        "newly_issued": newly_issued,
        "unlocked_programs": unlocked_programs,
    }
