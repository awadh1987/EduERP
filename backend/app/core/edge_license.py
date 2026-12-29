"""Campus Edge Paid-Subscription Entitlement Gate & 14-Day Offline License Lease JWT (Phase P9.1).

Provides:
  - Live `erp_control_plane` subscription & Campus Edge entitlement verification (zero stale cache)
  - Cryptographically signed 14-day Offline License Lease JWT (`EDGE_LICENSE_LEASE_TOKEN`)
  - Signature & claim validation for `POST /api/v1/edge-node/renew-lease`
  - Strict active-subscription enforcement for `POST /api/v1/sync/push`
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
try:
    import jwt as _pyjwt  # type: ignore[import-not-found]
    from jwt import InvalidTokenError as JWTError  # type: ignore[import-not-found]

    jwt = _pyjwt
    _USING_PYJWT = True
except ImportError:
    from jose import JWTError, jwt  # type: ignore[no-redef]

    _USING_PYJWT = False
from sqlalchemy import text

import app.core.tenancy as tenancy_mod
from app.core.security import JWT_ALGORITHM, _RUNTIME_JWT_SECRET

EDGE_LEASE_DAYS: int = 14
EDGE_LEASE_TOKEN_TYPE: str = "edge_license_lease"

BLOCKED_BILLING_STATUSES: frozenset[str] = frozenset(
    {"SUSPENDED", "EXPIRED", "CANCELLED", "PAST_DUE", "READ_ONLY_GRACE", "UNPAID"}
)
TRIAL_STATUSES: frozenset[str] = frozenset({"TRIAL", "TRIALING"})


def _get_edge_lease_private_key_pem() -> str:
    return (os.getenv("EDGE_LICENSE_PRIVATE_KEY_PEM") or "").replace("\\n", "\n").strip()


def get_edge_lease_public_key_pem() -> str:
    env_pub = (os.getenv("EDGE_LICENSE_PUBLIC_KEY_PEM") or "").replace("\\n", "\n").strip()
    if env_pub:
        return env_pub
    priv_pem = _get_edge_lease_private_key_pem()
    if not priv_pem:
        return ""
    from cryptography.hazmat.primitives import serialization

    priv_key = serialization.load_pem_private_key(priv_pem.encode("utf-8"), password=None)
    return (
        priv_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )


def _get_edge_lease_signing_secret() -> str:
    """Derives a domain-separated HMAC signing secret from the platform control-plane secret."""
    return hashlib.sha256(
        f"eduerp-campus-edge-lease-v1:{_RUNTIME_JWT_SECRET}".encode("utf-8")
    ).hexdigest()


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def mint_edge_license_lease_jwt(
    *,
    tenant_id: str,
    tenant_slug: str,
    plan_code: str,
    subscription_status: str = "ACTIVE",
    issued_by_email: str | None = None,
    kit_jti: str | None = None,
    lease_days: int = EDGE_LEASE_DAYS,
) -> dict[str, Any]:
    """Mints a signed 14-day Offline License Lease JWT bound to a paid entitled tenant."""
    now = datetime.now(timezone.utc)
    days = max(1, min(EDGE_LEASE_DAYS, int(lease_days)))
    expires_dt = now + timedelta(days=days)
    jti = (kit_jti or str(uuid4())).strip()

    issued_at_iso = now.isoformat()
    expires_at_iso = expires_dt.isoformat()

    claims: dict[str, Any] = {
        "token_type": EDGE_LEASE_TOKEN_TYPE,
        "tenant_id": str(tenant_id),
        "tenant_slug": str(tenant_slug).strip().lower(),
        "plan_code": str(plan_code).strip().upper(),
        "subscription_status": str(subscription_status).strip().upper(),
        "kit_jti": jti,
        "jti": jti,
        "issued_by_email": (issued_by_email or "").strip() or None,
        "issued_at": issued_at_iso,
        "expires_at": expires_at_iso,
        "lease_duration_days": days,
        "iat": int(now.timestamp()),
        "exp": int(expires_dt.timestamp()),
    }

    priv_pem = _get_edge_lease_private_key_pem()
    if priv_pem:
        token = jwt.encode(claims, priv_pem, algorithm="EdDSA")
    else:
        token = jwt.encode(claims, _get_edge_lease_signing_secret(), algorithm=JWT_ALGORITHM)
    return {
        "lease_token": token,
        "tenant_id": claims["tenant_id"],
        "tenant_slug": claims["tenant_slug"],
        "plan_code": claims["plan_code"],
        "subscription_status": claims["subscription_status"],
        "kit_jti": jti,
        "issued_by_email": claims["issued_by_email"],
        "issued_at": issued_at_iso,
        "expires_at": expires_at_iso,
        "lease_duration_days": days,
    }


def verify_edge_license_lease_jwt(
    token: str,
    *,
    allow_expired: bool = False,
) -> dict[str, Any]:
    """Cryptographically verifies an Offline License Lease JWT signed by the control plane."""
    cleaned = (token or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing EDGE_LICENSE_LEASE_TOKEN.",
        )

    options = {"verify_exp": not allow_expired}
    try:
        pub_pem = get_edge_lease_public_key_pem()
        header = jwt.get_unverified_header(cleaned)
        alg = str(header.get("alg") or "").upper()
        if alg == "EDDSA" and pub_pem:
            claims = jwt.decode(cleaned, pub_pem, algorithms=["EdDSA"], options=options)
        else:
            claims = jwt.decode(
                cleaned,
                _get_edge_lease_signing_secret(),
                algorithms=[JWT_ALGORITHM],
                options=options,
            )
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, tampered, or expired Campus Edge license lease token.",
        ) from exc

    if claims.get("token_type") != EDGE_LEASE_TOKEN_TYPE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid license lease token type.",
        )
    if not claims.get("tenant_id") or not claims.get("tenant_slug") or not claims.get("kit_jti"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Campus Edge license lease token is missing required claims.",
        )
    return claims


async def evaluate_campus_edge_entitlement(tenant_id: str) -> dict[str, Any]:
    """Queries live `erp_control_plane` state to determine Campus Edge Kit entitlement.

    Rejection policy (returns `entitled=False` with HTTP 402 or 403):
      - Tenant status != `ACTIVE` (e.g. `SUSPENDED`, `ARCHIVED`) -> 402 / 403
      - Subscription status in `SUSPENDED`, `EXPIRED`, `CANCELLED`, `PAST_DUE`,
        `READ_ONLY_GRACE`, `UNPAID` -> 402 Payment Required
      - Subscription is `TRIAL` / `TRIALING` or missing -> 402 unless `edge_kit_entitled = TRUE`
      - Subscription is `ACTIVE` on a starter/basic/non-Enterprise plan without Campus Edge
        entitlement -> 403 Forbidden unless `edge_kit_entitled = TRUE`
    """
    async with tenancy_mod.ControlSessionLocal() as ctrl_db:
        tenant_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS tenant_id,
                           slug AS tenant_slug,
                           status AS tenant_status,
                           COALESCE(edge_kit_entitled, FALSE) AS edge_kit_entitled
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()

        if not tenant_row:
            return {
                "entitled": False,
                "http_status": status.HTTP_404_NOT_FOUND,
                "reason_code": "TENANT_NOT_FOUND",
                "message_en": "Tenant record not found in control plane.",
                "message_ar": "لم يتم العثور على سجل المنشأة في لوحة التحكم.",
            }

        sub_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT ts.id::text AS sub_id,
                           ts.plan_code AS sub_plan_code,
                           ts.status AS sub_status,
                           ts.current_period_end,
                           COALESCE(ts.custom_overrides_json, '{}'::jsonb) AS custom_overrides_json,
                           p.code AS plan_code,
                           p.name_en AS plan_name_en,
                           p.name_ar AS plan_name_ar,
                           COALESCE(p.included_modules_json, '{}'::jsonb) AS included_modules_json,
                           COALESCE(p.allow_external_db, FALSE) AS allow_external_db
                    FROM tenant_subscriptions ts
                    LEFT JOIN saas_plans p ON p.id = ts.plan_id
                    WHERE ts.tenant_id = CAST(:tid AS uuid)
                    ORDER BY
                        CASE WHEN ts.status = 'CANCELLED' THEN 1 ELSE 0 END ASC,
                        ts.updated_at DESC
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()

    tenant_status = str(tenant_row["tenant_status"] or "").upper()
    edge_kit_override = bool(tenant_row["edge_kit_entitled"])
    tenant_slug = str(tenant_row["tenant_slug"])

    sub_status = str(sub_row["sub_status"] or "").upper() if sub_row else "UNPAID"
    plan_code = (
        str(sub_row["plan_code"] or sub_row["sub_plan_code"] or "NONE").upper()
        if sub_row
        else "NONE"
    )
    plan_name_en = str(sub_row["plan_name_en"] or plan_code) if sub_row else "No Active Plan"
    plan_name_ar = str(sub_row["plan_name_ar"] or plan_code) if sub_row else "لا توجد باقة مفعلة"
    included_modules = _as_dict(sub_row["included_modules_json"]) if sub_row else {}
    custom_overrides = _as_dict(sub_row["custom_overrides_json"]) if sub_row else {}
    allow_external_db = bool(sub_row["allow_external_db"]) if sub_row else False

    base_meta = {
        "tenant_id": str(tenant_row["tenant_id"]),
        "tenant_slug": tenant_slug,
        "tenant_status": tenant_status,
        "plan_code": plan_code,
        "plan_name_en": plan_name_en,
        "plan_name_ar": plan_name_ar,
        "subscription_status": sub_status,
        "edge_kit_entitled": edge_kit_override,
    }

    # 1. Tenant itself must be ACTIVE (suspended/archived tenants are always blocked)
    if tenant_status != "ACTIVE":
        http_code = (
            status.HTTP_402_PAYMENT_REQUIRED
            if tenant_status == "SUSPENDED"
            else status.HTTP_403_FORBIDDEN
        )
        return {
            **base_meta,
            "entitled": False,
            "http_status": http_code,
            "reason_code": f"TENANT_{tenant_status}",
            "message_en": f"Campus Edge Kit is disabled because tenant workspace status is {tenant_status}.",
            "message_ar": f"حزمة خادم الحرم المحلي متوقفة لأن حالة المنشأة حالياً هي {tenant_status}.",
        }

    # 2. Hard-blocked billing / delinquent / terminated subscription statuses
    if sub_status in BLOCKED_BILLING_STATUSES:
        # Allow only if there is NO subscription row (UNPAID) AND Super-Admin explicitly granted override?
        # No: UNPAID / SUSPENDED / EXPIRED / PAST_DUE / CANCELLED must be rejected with 402.
        return {
            **base_meta,
            "entitled": False,
            "http_status": status.HTTP_402_PAYMENT_REQUIRED,
            "reason_code": f"SUBSCRIPTION_{sub_status}",
            "message_en": (
                f"Campus Edge Kit requires an active paid subscription (current status: {sub_status}). "
                "Settle your invoice in /billing to reactivate."
            ),
            "message_ar": (
                f"يتطلب خادم الحرم المحلي اشتراكاً مدفوعاً سارياً (الحالة الحالية: {sub_status}). "
                "يرجى تسوية الفاتورة عبر صفحة الفوترة /billing لإعادة التفعيل."
            ),
        }

    # 3. Trial subscriptions are blocked unless Super-Admin explicitly enabled edge_kit_entitled
    if sub_status in TRIAL_STATUSES:
        if edge_kit_override:
            return {
                **base_meta,
                "entitled": True,
                "http_status": status.HTTP_200_OK,
                "reason_code": "ENTITLED_SUPER_ADMIN_OVERRIDE",
                "entitlement_source": "SUPER_ADMIN_OVERRIDE",
                "message_en": "Campus Edge Kit enabled via Platform Super-Admin entitlement.",
                "message_ar": "رخصة خادم الحرم المحلي مفعّلة بصلاحية مشرف المنصة.",
            }
        return {
            **base_meta,
            "entitled": False,
            "http_status": status.HTTP_402_PAYMENT_REQUIRED,
            "reason_code": f"SUBSCRIPTION_{sub_status}",
            "message_en": (
                "Campus Edge Server Kit is not available on Trial accounts. "
                "Upgrade to an active Enterprise subscription or contact support."
            ),
            "message_ar": (
                "حزمة خادم الحرم المحلي غير متاحة في الفترة التجريبية. "
                "يرجى الترقية إلى باقة Enterprise المدفوعة لتفعيل التشغيل المحلي."
            ),
        }

    # 4. Subscription must be ACTIVE; check Enterprise plan or Super-Admin override
    if sub_status != "ACTIVE":
        return {
            **base_meta,
            "entitled": False,
            "http_status": status.HTTP_402_PAYMENT_REQUIRED,
            "reason_code": f"SUBSCRIPTION_{sub_status or 'INACTIVE'}",
            "message_en": f"Campus Edge Kit requires an ACTIVE subscription (found: {sub_status}).",
            "message_ar": f"يتطلب خادم الحرم المحلي اشتراكاً مفعلاً (الحالة الحالية: {sub_status}).",
        }

    is_enterprise_plan = (
        "ENTERPRISE" in plan_code
        or plan_code.startswith("SOVEREIGN")
        or allow_external_db
        or bool(included_modules.get("campus_edge"))
        or bool(custom_overrides.get("edge_kit_entitled"))
    )

    if edge_kit_override or is_enterprise_plan:
        return {
            **base_meta,
            "entitled": True,
            "http_status": status.HTTP_200_OK,
            "reason_code": "ENTITLED_ACTIVE",
            "entitlement_source": "SUPER_ADMIN_OVERRIDE" if edge_kit_override else "ENTERPRISE_PLAN",
            "message_en": "Active Enterprise Campus Edge entitlement verified.",
            "message_ar": "تم التحقق من صلاحية اشتراك Enterprise لخادم الحرم المحلي.",
        }

    return {
        **base_meta,
        "entitled": False,
        "http_status": status.HTTP_403_FORBIDDEN,
        "reason_code": "PLAN_REQUIRES_ENTERPRISE_UPGRADE",
        "message_en": (
            f"Your current plan ({plan_code}) does not include the Campus Edge Server Kit. "
            "Upgrade to Enterprise or ask Platform Super-Admin to enable Campus Edge Entitlement."
        ),
        "message_ar": (
            f"باقتك الحالية ({plan_code}) لا تشمل رخصة خادم الحرم المحلي. "
            "يرجى الترقية إلى باقة Enterprise أو تفعيل الرخصة من مشرف المنصة."
        ),
    }


async def enforce_campus_edge_entitlement(tenant_id: str) -> dict[str, Any]:
    """Enforces Campus Edge entitlement and raises HTTP 402/403 when rejected."""
    result = await evaluate_campus_edge_entitlement(tenant_id)
    if not result.get("entitled"):
        raise HTTPException(
            status_code=int(result.get("http_status") or status.HTTP_403_FORBIDDEN),
            detail={
                "error_code": result.get("reason_code", "EDGE_KIT_NOT_ENTITLED"),
                "message_en": result.get("message_en"),
                "message_ar": result.get("message_ar"),
                "plan_code": result.get("plan_code"),
                "subscription_status": result.get("subscription_status"),
                "tenant_status": result.get("tenant_status"),
                "upgrade_url": "/billing",
            },
        )
    return result


async def enforce_sync_push_active_subscription(tenant_id: str) -> None:
    """Strictly enforces active subscription status on `POST /api/v1/sync/push` (HTTP 402 when expired/suspended)."""
    async with tenancy_mod.ControlSessionLocal() as ctrl_db:
        tenant_row = (
            await ctrl_db.execute(
                text("SELECT status FROM tenants WHERE id = CAST(:tid AS uuid) LIMIT 1"),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()

        if not tenant_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Tenant not found for sync push.",
            )

        t_status = str(tenant_row["status"] or "").upper()
        if t_status != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "error_code": f"TENANT_{t_status}",
                    "message_en": f"Cloud sync push blocked because tenant status is {t_status}.",
                    "message_ar": f"تم إيقاف مزامنة السحابة لأن حالة المنشأة هي {t_status}.",
                    "upgrade_url": "/billing",
                },
            )

        sub_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT status
                    FROM tenant_subscriptions
                    WHERE tenant_id = CAST(:tid AS uuid)
                    ORDER BY
                        CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END ASC,
                        updated_at DESC
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()

    if sub_row:
        sub_status = str(sub_row["status"] or "").upper()
        if sub_status in BLOCKED_BILLING_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "error_code": f"SUBSCRIPTION_{sub_status}",
                    "message_en": f"Cloud sync push rejected: subscription status is {sub_status}.",
                    "message_ar": f"تم رفض المزامنة السحابية: حالة الاشتراك هي {sub_status}.",
                    "upgrade_url": "/billing",
                },
            )


async def record_edge_kit_issuance(
    *,
    tenant_id: str,
    tenant_slug: str,
    kit_jti: str,
    action: str,
    plan_code: str,
    subscription_status: str,
    issued_by_user_id: str | None,
    issued_by_email: str | None,
    kit_sha256: str | None,
    issued_at: str | datetime,
    expires_at: str | datetime,
) -> None:
    """Records Campus Edge Kit provisioning/renewal audit trail in `erp_control_plane`."""
    issued_dt = (
        issued_at
        if isinstance(issued_at, datetime)
        else datetime.fromisoformat(str(issued_at))
    )
    expires_dt = (
        expires_at
        if isinstance(expires_at, datetime)
        else datetime.fromisoformat(str(expires_at))
    )
    issued_iso = issued_dt.isoformat()
    expires_iso = expires_dt.isoformat()

    async with tenancy_mod.ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                INSERT INTO edge_kit_issuance_logs (
                    tenant_id, tenant_slug, kit_jti, action,
                    plan_code, subscription_status,
                    issued_by_user_id, issued_by_email,
                    kit_sha256, issued_at, expires_at
                )
                VALUES (
                    CAST(:tid AS uuid), :slug, :jti, :action,
                    :plan_code, :sub_status,
                    :uid, :email,
                    :sha256, :issued_at, :expires_at
                )
                """
            ),
            {
                "tid": str(tenant_id),
                "slug": tenant_slug,
                "jti": kit_jti,
                "action": action,
                "plan_code": plan_code,
                "sub_status": subscription_status,
                "uid": issued_by_user_id,
                "email": issued_by_email,
                "sha256": kit_sha256,
                "issued_at": issued_dt,
                "expires_at": expires_dt,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), :audit_action, 'campus_edge_kit', :jti, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": issued_by_email or issued_by_user_id or f"edge_node:{tenant_slug}",
                "tid": str(tenant_id),
                "audit_action": (
                    "CAMPUS_EDGE_KIT_PROVISIONED"
                    if action == "PROVISION"
                    else "CAMPUS_EDGE_LEASE_RENEWED"
                ),
                "jti": kit_jti,
                "vals": json.dumps(
                    {
                        "tenant_slug": tenant_slug,
                        "kit_jti": kit_jti,
                        "plan_code": plan_code,
                        "subscription_status": subscription_status,
                        "issued_by_email": issued_by_email,
                        "kit_sha256": kit_sha256,
                        "issued_at": issued_iso,
                        "expires_at": expires_iso,
                    }
                ),
            },
        )
        await ctrl_db.commit()
