"""Pure Domain Logic for Commercial SaaS Plans, Usage Overages, Coupons, Proration, VAT QR & Dunning (Phase E10.1).

Preserves deterministic Decimal arithmetic (ROUND_HALF_UP), bilingual Arabic/English line items
and dunning templates, ZATCA-compatible TLV Base64 QR payload + SHA-256 verification digest,
and strict subscription lifecycle state transitions.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Final

from fastapi import HTTPException, status

MONEY_QUANT: Final[Decimal] = Decimal("0.01")
RATE_QUANT: Final[Decimal] = Decimal("0.0001")
DEFAULT_VAT_RATE_PERCENT: Final[Decimal] = Decimal("15.000")
DEFAULT_PLATFORM_SELLER_EN: Final[str] = "School Education Cloud"
DEFAULT_PLATFORM_SELLER_AR: Final[str] = "سحابة التعليم المدرسي"
DEFAULT_PLATFORM_VAT_NO: Final[str] = "300000000000003"

BILLING_CYCLE_DAYS: Final[dict[str, int]] = {
    "MONTHLY": 30,
    "TERM": 120,
    "ANNUAL": 365,
}

SUBSCRIPTION_STATES: Final[frozenset[str]] = frozenset(
    {"TRIALING", "ACTIVE", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED", "CANCELLED"}
)

SUBSCRIPTION_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "TRIALING": frozenset({"ACTIVE", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED", "CANCELLED"}),
    "ACTIVE": frozenset({"ACTIVE", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED", "CANCELLED"}),
    "PAST_DUE": frozenset({"ACTIVE", "READ_ONLY_GRACE", "SUSPENDED", "CANCELLED"}),
    "READ_ONLY_GRACE": frozenset({"ACTIVE", "SUSPENDED", "CANCELLED"}),
    "SUSPENDED": frozenset({"ACTIVE", "CANCELLED"}),
    "CANCELLED": frozenset({"ACTIVE", "TRIALING"}),
}


def quantize_saas_money(value: Decimal | int | float | str) -> Decimal:
    """Rounds monetary values deterministically to 2 decimal places using ROUND_HALF_UP."""
    return Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def quantize_unit_rate(value: Decimal | int | float | str) -> Decimal:
    """Rounds per-student / per-teacher unit rates to 4 decimal places."""
    return Decimal(str(value)).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)


def validate_subscription_transition(current_state: str, target_state: str) -> str:
    """Validates a subscription lifecycle transition; raises HTTP 409 on illegal moves."""
    curr = (current_state or "").strip().upper()
    nxt = (target_state or "").strip().upper()
    if curr not in SUBSCRIPTION_STATES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[SUBSCRIPTION_INVALID_STATE] Unknown subscription status '{current_state}'.",
        )
    if nxt not in SUBSCRIPTION_STATES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[SUBSCRIPTION_INVALID_TARGET] Unknown target subscription status '{target_state}'.",
        )
    allowed = SUBSCRIPTION_TRANSITIONS.get(curr, frozenset())
    if nxt not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"[SUBSCRIPTION_ILLEGAL_TRANSITION] Illegal transition '{curr}' -> '{nxt}'. "
                f"Allowed next states: {', '.join(sorted(allowed)) or 'NONE'}."
            ),
        )
    return nxt


def compute_billing_period_end(
    period_start: datetime,
    billing_cycle: str,
) -> datetime:
    """Returns period end timestamp for MONTHLY (30d), TERM (120d), or ANNUAL (365d)."""
    cycle = (billing_cycle or "MONTHLY").strip().upper()
    days = BILLING_CYCLE_DAYS.get(cycle)
    if days is None:
        raise ValueError(f"Unsupported billing_cycle '{billing_cycle}'. Expected MONTHLY, ANNUAL, or TERM.")
    return period_start + timedelta(days=days)


def generate_saas_invoice_number(issued_at: datetime | None = None) -> str:
    """Generates a unique, human-readable platform SaaS invoice number."""
    dt = issued_at or datetime.now(timezone.utc)
    return f"SEC-INV-{dt.strftime('%Y%m')}-{secrets.token_hex(3).upper()}"


# ------------------------------------------------------------------
# 1. Per-Student & Per-Teacher Overage Metering Math
# ------------------------------------------------------------------
def calculate_usage_overage(
    *,
    active_students_count: int,
    active_teachers_count: int,
    included_students: int,
    included_teachers: int,
    price_per_student: Decimal | float | int | str,
    price_per_teacher: Decimal | float | int | str,
    currency_code: str = "USD",
) -> dict[str, Any]:
    """Calculates metered overage seats and exact Decimal charges above plan seat allowances."""
    students = max(0, int(active_students_count))
    teachers = max(0, int(active_teachers_count))
    inc_students = max(0, int(included_students))
    inc_teachers = max(0, int(included_teachers))

    student_rate = quantize_unit_rate(price_per_student)
    teacher_rate = quantize_unit_rate(price_per_teacher)

    overage_students = max(0, students - inc_students)
    overage_teachers = max(0, teachers - inc_teachers)

    student_overage_amount = quantize_saas_money(Decimal(overage_students) * student_rate)
    teacher_overage_amount = quantize_saas_money(Decimal(overage_teachers) * teacher_rate)
    total_overage = quantize_saas_money(student_overage_amount + teacher_overage_amount)

    line_items: list[dict[str, Any]] = []
    if overage_students > 0 and student_overage_amount > Decimal("0.00"):
        line_items.append(
            {
                "item_type": "STUDENT_OVERAGE",
                "description_en": (
                    f"Active student seat overage ({overage_students} students above {inc_students} included)"
                ),
                "description_ar": (
                    f"رسوم المقاعد الإضافية للطلاب ({overage_students} طالب فوق الحد المشمول {inc_students})"
                ),
                "quantity": overage_students,
                "unit_price": float(student_rate),
                "amount": float(student_overage_amount),
                "currency_code": currency_code.upper(),
            }
        )
    if overage_teachers > 0 and teacher_overage_amount > Decimal("0.00"):
        line_items.append(
            {
                "item_type": "TEACHER_OVERAGE",
                "description_en": (
                    f"Active teacher/staff seat overage ({overage_teachers} teachers above {inc_teachers} included)"
                ),
                "description_ar": (
                    f"رسوم المقاعد الإضافية للمعلمين ({overage_teachers} معلم فوق الحد المشمول {inc_teachers})"
                ),
                "quantity": overage_teachers,
                "unit_price": float(teacher_rate),
                "amount": float(teacher_overage_amount),
                "currency_code": currency_code.upper(),
            }
        )

    return {
        "active_students_count": students,
        "active_teachers_count": teachers,
        "included_students": inc_students,
        "included_teachers": inc_teachers,
        "billable_overage_students": overage_students,
        "billable_overage_teachers": overage_teachers,
        "student_overage_amount": student_overage_amount,
        "teacher_overage_amount": teacher_overage_amount,
        "calculated_overage_amount": total_overage,
        "currency_code": currency_code.upper(),
        "line_items": line_items,
    }


# ------------------------------------------------------------------
# 2. Coupon Validation & Discount Math
# ------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class CouponSpec:
    code: str
    discount_type: str  # PERCENT | FIXED
    discount_value: Decimal
    max_redemptions: int | None = None
    redemptions_count: int = 0
    valid_until: datetime | None = None
    is_active: bool = True


def apply_coupon_discount(
    subtotal: Decimal | float | int | str,
    coupon: CouponSpec | dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validates a SaaS coupon and computes the exact discount and post-discount net amount."""
    gross = max(Decimal("0.00"), quantize_saas_money(subtotal))
    if coupon is None:
        return {
            "coupon_applied": False,
            "coupon_code": None,
            "discount_type": None,
            "discount_amount": Decimal("0.00"),
            "net_amount": gross,
        }

    if isinstance(coupon, dict):
        spec = CouponSpec(
            code=str(coupon["code"]),
            discount_type=str(coupon["discount_type"]).upper(),
            discount_value=Decimal(str(coupon["discount_value"])),
            max_redemptions=coupon.get("max_redemptions"),
            redemptions_count=int(coupon.get("redemptions_count") or 0),
            valid_until=coupon.get("valid_until"),
            is_active=bool(coupon.get("is_active", True)),
        )
    else:
        spec = coupon

    current_time = now or datetime.now(timezone.utc)
    if not spec.is_active:
        raise ValueError(f"Coupon '{spec.code}' is inactive.")
    if spec.valid_until is not None:
        valid_until = (
            spec.valid_until
            if spec.valid_until.tzinfo is not None
            else spec.valid_until.replace(tzinfo=timezone.utc)
        )
        if current_time > valid_until:
            raise ValueError(f"Coupon '{spec.code}' has expired.")
    if spec.max_redemptions is not None and spec.redemptions_count >= spec.max_redemptions:
        raise ValueError(f"Coupon '{spec.code}' has reached its maximum redemption limit.")

    dtype = spec.discount_type.strip().upper()
    if dtype == "PERCENT":
        if spec.discount_value <= Decimal("0") or spec.discount_value > Decimal("100"):
            raise ValueError("Percentage coupon discount_value must be between 0 and 100.")
        discount = quantize_saas_money(gross * (spec.discount_value / Decimal("100")))
    elif dtype == "FIXED":
        if spec.discount_value <= Decimal("0"):
            raise ValueError("Fixed coupon discount_value must be positive.")
        discount = min(gross, quantize_saas_money(spec.discount_value))
    else:
        raise ValueError(f"Unsupported coupon discount_type '{spec.discount_type}'.")

    discount = min(gross, max(Decimal("0.00"), discount))
    net = quantize_saas_money(gross - discount)
    return {
        "coupon_applied": True,
        "coupon_code": spec.code.strip().upper(),
        "discount_type": dtype,
        "discount_value": spec.discount_value,
        "discount_amount": discount,
        "net_amount": net,
    }


# ------------------------------------------------------------------
# 3. Mid-Cycle Plan Upgrade / Downgrade Proration Math
# ------------------------------------------------------------------
def calculate_proration(
    *,
    old_plan_code: str,
    old_plan_price: Decimal | float | int | str,
    new_plan_code: str,
    new_plan_price: Decimal | float | int | str,
    period_start: datetime,
    period_end: datetime,
    change_at: datetime | None = None,
    currency_code: str = "USD",
) -> dict[str, Any]:
    """Calculates mid-cycle proration credit (unused old plan) and charge (remaining new plan)."""
    p_start = period_start if period_start.tzinfo else period_start.replace(tzinfo=timezone.utc)
    p_end = period_end if period_end.tzinfo else period_end.replace(tzinfo=timezone.utc)
    effective = change_at or datetime.now(timezone.utc)
    if effective.tzinfo is None:
        effective = effective.replace(tzinfo=timezone.utc)

    total_seconds = (p_end - p_start).total_seconds()
    if total_seconds <= 0:
        raise ValueError("period_end must be strictly after period_start for proration.")

    clamped_effective = min(max(effective, p_start), p_end)
    remaining_seconds = max(0.0, (p_end - clamped_effective).total_seconds())
    remaining_ratio = Decimal(str(remaining_seconds)) / Decimal(str(total_seconds))

    old_price = quantize_saas_money(old_plan_price)
    new_price = quantize_saas_money(new_plan_price)

    unused_credit = quantize_saas_money(old_price * remaining_ratio)
    prorated_charge = quantize_saas_money(new_price * remaining_ratio)
    net_delta = quantize_saas_money(prorated_charge - unused_credit)
    amount_due_now = max(Decimal("0.00"), net_delta)
    credit_carry_forward = max(Decimal("0.00"), -net_delta)

    pct_label = (remaining_ratio * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    line_items = [
        {
            "item_type": "PRORATION_CREDIT",
            "description_en": (
                f"Unused time credit on plan {old_plan_code} ({pct_label}% of billing period remaining)"
            ),
            "description_ar": (
                f"رصيد مسترجع للمدة المتبقية من الباقة {old_plan_code} ({pct_label}% من الفترة)"
            ),
            "quantity": 1,
            "unit_price": float(-unused_credit),
            "amount": float(-unused_credit),
            "currency_code": currency_code.upper(),
        },
        {
            "item_type": "PRORATION_CHARGE",
            "description_en": (
                f"Prorated charge for plan {new_plan_code} ({pct_label}% of billing period remaining)"
            ),
            "description_ar": (
                f"احتساب نسبي للباقة الجديدة {new_plan_code} ({pct_label}% من الفترة)"
            ),
            "quantity": 1,
            "unit_price": float(prorated_charge),
            "amount": float(prorated_charge),
            "currency_code": currency_code.upper(),
        },
    ]

    return {
        "old_plan_code": old_plan_code,
        "new_plan_code": new_plan_code,
        "remaining_ratio": float(remaining_ratio.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
        "unused_credit_amount": unused_credit,
        "prorated_charge_amount": prorated_charge,
        "net_proration_amount": net_delta,
        "amount_due_now": amount_due_now,
        "credit_carry_forward": credit_carry_forward,
        "currency_code": currency_code.upper(),
        "line_items": line_items,
    }


# ------------------------------------------------------------------
# 4. Bilingual VAT Invoice Totals & ZATCA-Compatible QR Verification Digest
# ------------------------------------------------------------------
def calculate_vat_invoice_totals(
    line_items: list[dict[str, Any]],
    *,
    coupon: CouponSpec | dict[str, Any] | None = None,
    vat_rate_percent: Decimal | float | int | str = DEFAULT_VAT_RATE_PERCENT,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Computes subtotal, coupon discount, taxable amount, VAT, and grand total for a SaaS invoice."""
    raw_subtotal = sum((Decimal(str(item.get("amount", 0))) for item in line_items), Decimal("0.00"))
    subtotal = max(Decimal("0.00"), quantize_saas_money(raw_subtotal))
    coupon_res = apply_coupon_discount(subtotal, coupon, now=now)
    discount_amount = coupon_res["discount_amount"]
    taxable_amount = coupon_res["net_amount"]

    vat_rate = Decimal(str(vat_rate_percent)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if vat_rate < Decimal("0") or vat_rate > Decimal("100"):
        raise ValueError("vat_rate_percent must be between 0 and 100.")
    vat_amount = quantize_saas_money(taxable_amount * (vat_rate / Decimal("100")))
    total_amount = quantize_saas_money(taxable_amount + vat_amount)

    return {
        "subtotal_amount": subtotal,
        "discount_amount": discount_amount,
        "taxable_amount": taxable_amount,
        "tax_rate_percent": vat_rate,
        "vat_amount": vat_amount,
        "total_amount": total_amount,
        "coupon_applied": coupon_res["coupon_applied"],
        "coupon_code": coupon_res["coupon_code"],
    }


def _encode_tlv(tag: int, value: str) -> bytes:
    encoded = value.encode("utf-8")
    if len(encoded) > 255:
        encoded = encoded[:255]
    return bytes([tag, len(encoded)]) + encoded


def generate_invoice_qr_verification_digest(
    *,
    invoice_number: str,
    seller_name: str = DEFAULT_PLATFORM_SELLER_EN,
    seller_vat_number: str = DEFAULT_PLATFORM_VAT_NO,
    issued_at: datetime | str | None = None,
    total_amount: Decimal | float | int | str = Decimal("0.00"),
    vat_amount: Decimal | float | int | str = Decimal("0.00"),
    currency_code: str = "USD",
) -> dict[str, str]:
    """Generates a ZATCA-style TLV Base64 QR payload and SHA-256 verification digest."""
    if isinstance(issued_at, datetime):
        ts_iso = issued_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif isinstance(issued_at, str) and issued_at.strip():
        ts_iso = issued_at.strip()
    else:
        ts_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    total_str = f"{quantize_saas_money(total_amount):.2f}"
    vat_str = f"{quantize_saas_money(vat_amount):.2f}"

    tlv_bytes = (
        _encode_tlv(1, seller_name.strip() or DEFAULT_PLATFORM_SELLER_EN)
        + _encode_tlv(2, seller_vat_number.strip() or DEFAULT_PLATFORM_VAT_NO)
        + _encode_tlv(3, ts_iso)
        + _encode_tlv(4, total_str)
        + _encode_tlv(5, vat_str)
    )
    qr_payload_base64 = base64.b64encode(tlv_bytes).decode("ascii")

    canonical = (
        f"INV={invoice_number.strip()}|SELLER={seller_name.strip()}|VATNO={seller_vat_number.strip()}|"
        f"TS={ts_iso}|CUR={currency_code.strip().upper()}|TOTAL={total_str}|VAT={vat_str}"
    )
    qr_verification_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    return {
        "qr_verification_digest": qr_verification_digest,
        "qr_payload_base64": qr_payload_base64,
        "issued_at_iso": ts_iso,
    }


# ------------------------------------------------------------------
# 5. Automated Dunning Progression & Bilingual Reminders
# ------------------------------------------------------------------
def evaluate_dunning_transition(
    *,
    current_status: str,
    current_period_end: datetime,
    grace_ends_at: datetime | None,
    has_unpaid_overdue_invoice: bool,
    now: datetime | None = None,
    past_due_grace_days: int = 7,
    read_only_grace_days: int = 7,
) -> dict[str, Any]:
    """Determines whether a subscription advances along ACTIVE -> PAST_DUE -> READ_ONLY_GRACE -> SUSPENDED."""
    curr = (current_status or "ACTIVE").strip().upper()
    ts_now = now or datetime.now(timezone.utc)
    if ts_now.tzinfo is None:
        ts_now = ts_now.replace(tzinfo=timezone.utc)

    p_end = (
        current_period_end
        if current_period_end.tzinfo is not None
        else current_period_end.replace(tzinfo=timezone.utc)
    )
    g_end = (
        grace_ends_at
        if (grace_ends_at is None or grace_ends_at.tzinfo is not None)
        else grace_ends_at.replace(tzinfo=timezone.utc)
    )

    if curr in {"SUSPENDED", "CANCELLED"}:
        return {
            "changed": False,
            "previous_status": curr,
            "new_status": curr,
            "grace_ends_at": g_end,
            "dunning_stage": None,
        }

    if not has_unpaid_overdue_invoice:
        # If trial ended without payment, treat as overdue transition to PAST_DUE
        if curr == "TRIALING" and ts_now >= p_end:
            new_grace = p_end + timedelta(days=max(1, int(past_due_grace_days)))
            return {
                "changed": True,
                "previous_status": curr,
                "new_status": "PAST_DUE",
                "grace_ends_at": new_grace,
                "dunning_stage": "PAST_DUE",
            }
        return {
            "changed": False,
            "previous_status": curr,
            "new_status": curr,
            "grace_ends_at": g_end,
            "dunning_stage": None,
        }

    if curr in {"ACTIVE", "TRIALING"} and ts_now >= p_end:
        # Step 1: ACTIVE / TRIALING -> PAST_DUE
        past_due_deadline = p_end + timedelta(days=max(1, int(past_due_grace_days)))
        return {
            "changed": True,
            "previous_status": curr,
            "new_status": "PAST_DUE",
            "grace_ends_at": past_due_deadline,
            "dunning_stage": "PAST_DUE",
        }

    if curr == "PAST_DUE":
        cutoff = g_end or (p_end + timedelta(days=max(1, int(past_due_grace_days))))
        if ts_now >= cutoff:
            # Step 2: PAST_DUE -> READ_ONLY_GRACE
            ro_deadline = ts_now + timedelta(days=max(1, int(read_only_grace_days)))
            return {
                "changed": True,
                "previous_status": curr,
                "new_status": "READ_ONLY_GRACE",
                "grace_ends_at": ro_deadline,
                "dunning_stage": "READ_ONLY_GRACE",
            }

    if curr == "READ_ONLY_GRACE":
        cutoff = g_end or (
            p_end + timedelta(days=max(1, int(past_due_grace_days)) + max(1, int(read_only_grace_days)))
        )
        if ts_now >= cutoff:
            # Step 3: READ_ONLY_GRACE -> SUSPENDED
            return {
                "changed": True,
                "previous_status": curr,
                "new_status": "SUSPENDED",
                "grace_ends_at": cutoff,
                "dunning_stage": "SUSPENDED",
            }

    return {
        "changed": False,
        "previous_status": curr,
        "new_status": curr,
        "grace_ends_at": g_end,
        "dunning_stage": None,
    }


def build_bilingual_dunning_notification(
    *,
    stage: str,
    tenant_name_en: str,
    tenant_name_ar: str,
    invoice_number: str,
    amount_due: Decimal | float | int | str,
    currency_code: str = "USD",
    grace_ends_at: datetime | date | str | None = None,
    channel: str = "EMAIL",
) -> dict[str, str]:
    """Builds bilingual Arabic/English dunning reminders ready for `notification_outbox`."""
    norm_stage = (stage or "PAST_DUE").strip().upper()
    amt = f"{quantize_saas_money(amount_due):.2f} {currency_code.upper()}"
    grace_str = (
        grace_ends_at.isoformat()
        if hasattr(grace_ends_at, "isoformat")
        else (str(grace_ends_at) if grace_ends_at else "N/A")
    )

    if norm_stage == "RENEWAL_INVOICE_ISSUED":
        subject = f"[School Education Cloud] Renewal Invoice {invoice_number} | فاتورة التجديد"
        body_en = (
            f"Dear {tenant_name_en} Administrator, your subscription renewal invoice {invoice_number} "
            f"for {amt} has been issued. Please settle it via /billing to keep uninterrupted access."
        )
        body_ar = (
            f"عزيزي مدير {tenant_name_ar}، تم إصدار فاتورة تجديد الاشتراك رقم {invoice_number} "
            f"بمبلغ {amt}. يرجى سداد الفاتورة عبر صفحة الفوترة /billing لضمان استمرارية الخدمة."
        )
    elif norm_stage == "PAST_DUE":
        subject = f"[Action Required] Subscription Past Due ({invoice_number}) | اشتراك مستحق السداد"
        body_en = (
            f"{tenant_name_en}: Invoice {invoice_number} ({amt}) is now PAST DUE. "
            f"Settle via /billing before {grace_str} to avoid Read-Only Grace mode."
        )
        body_ar = (
            f"{tenant_name_ar}: الفاتورة رقم {invoice_number} بمبلغ {amt} متأخرة السداد. "
            f"يرجى السداد عبر /billing قبل {grace_str} لتفادي تفعيل وضع القراءة فقط."
        )
    elif norm_stage == "READ_ONLY_GRACE":
        subject = f"[Urgent] Read-Only Grace Mode Active ({invoice_number}) | تفعيل وضع القراءة فقط"
        body_en = (
            f"{tenant_name_en}: Your subscription entered READ_ONLY_GRACE due to unpaid invoice "
            f"{invoice_number} ({amt}). Read access, data exports, and /billing remain open until "
            f"{grace_str}, after which the workspace will be suspended."
        )
        body_ar = (
            f"{tenant_name_ar}: دخل اشتراككم في وضع القراءة فقط (READ_ONLY_GRACE) بسبب عدم سداد "
            f"الفاتورة {invoice_number} ({amt}). لا يزال التصفح وتصدير البيانات وصفحة الفوترة /billing "
            f"متاحة حتى {grace_str} قبل تعليق الحساب."
        )
    else:  # SUSPENDED
        subject = f"[Suspended] Subscription Suspended ({invoice_number}) | تم تعليق الاشتراك"
        body_en = (
            f"{tenant_name_en}: Your ERP workspace is SUSPENDED due to overdue invoice "
            f"{invoice_number} ({amt}). Your data remains safely isolated; pay at /billing "
            f"to restore full access immediately."
        )
        body_ar = (
            f"{tenant_name_ar}: تم تعليق اشتراك النظام بسبب تأخر سداد الفاتورة {invoice_number} "
            f"({amt}). بياناتكم محفوظة ومعزولة بالكامل؛ يمكنكم السداد عبر /billing لاستعادة الخدمة فوراً."
        )

    return {
        "stage": norm_stage,
        "channel": channel.strip().upper(),
        "subject": subject[:255],
        "body_en": body_en,
        "body_ar": body_ar,
        "body": f"{body_ar}\n\n---\n\n{body_en}",
    }


# ------------------------------------------------------------------
# 6. Daily Metering, Renewal Invoicing & Dunning Cycle Orchestrator
# ------------------------------------------------------------------
def evaluate_tenant_metering_and_dunning_cycle(
    *,
    tenant_name_en: str,
    tenant_name_ar: str,
    plan: dict[str, Any],
    subscription: dict[str, Any],
    usage_counts: dict[str, Any],
    unpaid_overdue_invoice: dict[str, Any] | None = None,
    coupon: CouponSpec | dict[str, Any] | None = None,
    now: datetime | None = None,
    past_due_grace_days: int = 7,
    read_only_grace_days: int = 7,
    vat_rate_percent: Decimal | float | int | str = DEFAULT_VAT_RATE_PERCENT,
) -> dict[str, Any]:
    """Deterministic daily metering, renewal invoice, and dunning cycle evaluator for Celery worker."""
    import json as _json

    ts_now = now or datetime.now(timezone.utc)
    if ts_now.tzinfo is None:
        ts_now = ts_now.replace(tzinfo=timezone.utc)

    raw_overrides = subscription.get("custom_overrides_json") or {}
    if isinstance(raw_overrides, str):
        try:
            overrides = _json.loads(raw_overrides)
            if not isinstance(overrides, dict):
                overrides = {}
        except ValueError:
            overrides = {}
    elif isinstance(raw_overrides, dict):
        overrides = raw_overrides
    else:
        overrides = {}

    inc_students = int(overrides.get("included_students", plan.get("included_students", 250)))
    inc_teachers = int(overrides.get("included_teachers", plan.get("included_teachers", 25)))
    pps = Decimal(str(overrides.get("price_per_student", plan.get("price_per_student", 0))))
    ppt = Decimal(str(overrides.get("price_per_teacher", plan.get("price_per_teacher", 0))))
    currency = str(plan.get("currency_code") or "USD").upper()

    overage = calculate_usage_overage(
        active_students_count=int(usage_counts.get("active_students_count") or 0),
        active_teachers_count=int(usage_counts.get("active_teachers_count") or 0),
        included_students=inc_students,
        included_teachers=inc_teachers,
        price_per_student=pps,
        price_per_teacher=ppt,
        currency_code=currency,
    )

    snapshot_payload = {
        "snapshot_date": ts_now.date().isoformat(),
        "active_students_count": overage["active_students_count"],
        "active_teachers_count": overage["active_teachers_count"],
        "storage_used_mb": round(max(0.0, float(usage_counts.get("storage_used_mb") or 0.0)), 2),
        "ai_tokens_used": max(0, int(usage_counts.get("ai_tokens_used") or 0)),
        "billable_overage_students": overage["billable_overage_students"],
        "billable_overage_teachers": overage["billable_overage_teachers"],
        "calculated_overage_amount": overage["calculated_overage_amount"],
        "currency_code": currency,
    }

    period_end = subscription["current_period_end"]
    if isinstance(period_end, str):
        period_end = datetime.fromisoformat(period_end)
    if period_end.tzinfo is None:
        period_end = period_end.replace(tzinfo=timezone.utc)

    grace_ends_at = subscription.get("grace_ends_at")
    if isinstance(grace_ends_at, str):
        grace_ends_at = datetime.fromisoformat(grace_ends_at)
    if grace_ends_at is not None and grace_ends_at.tzinfo is None:
        grace_ends_at = grace_ends_at.replace(tzinfo=timezone.utc)

    curr_status = str(subscription.get("status") or "ACTIVE").upper()
    auto_renew = bool(subscription.get("auto_renew", True))

    renewal_invoice: dict[str, Any] | None = None
    active_overdue = unpaid_overdue_invoice

    if (
        auto_renew
        and curr_status in {"ACTIVE", "TRIALING"}
        and ts_now >= period_end
        and active_overdue is None
    ):
        next_start = period_end
        next_end = compute_billing_period_end(next_start, str(plan.get("billing_cycle") or "MONTHLY"))
        base_price = Decimal(str(plan.get("base_price") or "0.00"))
        line_items: list[dict[str, Any]] = [
            {
                "item_type": "PLAN_RENEWAL",
                "description_en": f"Renewal: {plan.get('name_en', plan.get('code'))} ({plan.get('billing_cycle', 'MONTHLY')})",
                "description_ar": f"تجديد باقة: {plan.get('name_ar', plan.get('code'))} ({plan.get('billing_cycle', 'MONTHLY')})",
                "quantity": 1,
                "unit_price": float(base_price),
                "amount": float(base_price),
                "currency_code": currency,
            }
        ]
        line_items.extend(overage["line_items"])

        try:
            totals = calculate_vat_invoice_totals(
                line_items,
                coupon=coupon,
                vat_rate_percent=Decimal(str(vat_rate_percent)),
                now=ts_now,
            )
        except ValueError:
            totals = calculate_vat_invoice_totals(
                line_items,
                coupon=None,
                vat_rate_percent=Decimal(str(vat_rate_percent)),
                now=ts_now,
            )

        inv_no = generate_saas_invoice_number(ts_now)
        qr = generate_invoice_qr_verification_digest(
            invoice_number=inv_no,
            seller_name=DEFAULT_PLATFORM_SELLER_EN,
            seller_vat_number=DEFAULT_PLATFORM_VAT_NO,
            issued_at=ts_now,
            total_amount=totals["total_amount"],
            vat_amount=totals["vat_amount"],
            currency_code=currency,
        )
        renewal_invoice = {
            "invoice_number": inv_no,
            "invoice_type": "RENEWAL",
            "status": "ISSUED",
            "currency_code": currency,
            "billing_period_start": next_start,
            "billing_period_end": next_end,
            "due_date": (ts_now + timedelta(days=max(1, int(past_due_grace_days)))).date(),
            "subtotal_amount": totals["subtotal_amount"],
            "discount_amount": totals["discount_amount"],
            "tax_rate_percent": totals["tax_rate_percent"],
            "vat_amount": totals["vat_amount"],
            "total_amount": totals["total_amount"],
            "line_items_json": line_items,
            "qr_verification_digest": qr["qr_verification_digest"],
            "qr_payload_base64": qr["qr_payload_base64"],
        }
        active_overdue = {
            "invoice_number": inv_no,
            "amount_due": totals["total_amount"],
            "currency_code": currency,
        }

    dunning = evaluate_dunning_transition(
        current_status=curr_status,
        current_period_end=period_end,
        grace_ends_at=grace_ends_at,
        has_unpaid_overdue_invoice=active_overdue is not None,
        now=ts_now,
        past_due_grace_days=past_due_grace_days,
        read_only_grace_days=read_only_grace_days,
    )

    outbox_notifications: list[dict[str, str]] = []
    if dunning["changed"] and dunning["dunning_stage"]:
        inv_ref = (active_overdue or {}).get("invoice_number") or "SUBSCRIPTION-RENEWAL"
        amt_due = (active_overdue or {}).get("amount_due") or Decimal(str(plan.get("base_price") or "0.00"))
        outbox_notifications.append(
            build_bilingual_dunning_notification(
                stage=dunning["dunning_stage"],
                tenant_name_en=tenant_name_en,
                tenant_name_ar=tenant_name_ar,
                invoice_number=str(inv_ref),
                amount_due=amt_due,
                currency_code=currency,
                grace_ends_at=dunning["grace_ends_at"],
                channel="EMAIL",
            )
        )
    elif renewal_invoice is not None:
        outbox_notifications.append(
            build_bilingual_dunning_notification(
                stage="RENEWAL_INVOICE_ISSUED",
                tenant_name_en=tenant_name_en,
                tenant_name_ar=tenant_name_ar,
                invoice_number=renewal_invoice["invoice_number"],
                amount_due=renewal_invoice["total_amount"],
                currency_code=currency,
                grace_ends_at=renewal_invoice["due_date"],
                channel="EMAIL",
            )
        )

    return {
        "usage_snapshot": snapshot_payload,
        "renewal_invoice": renewal_invoice,
        "dunning": dunning,
        "outbox_notifications": outbox_notifications,
    }
