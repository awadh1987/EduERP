"""Clean-room Higher-Ed Admissions, Stackable Credentials, CEFR Mapping & Team Seat Engine for EduCloud ERP."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode


def generate_dashed_verification_code(prefix: str = "") -> str:
    """Generate a human-readable dashed verification ID (e.g., 1-482-910-375 or MSU-482-910-375)."""
    g1 = secrets.randbelow(900) + 100
    g2 = secrets.randbelow(900) + 100
    g3 = secrets.randbelow(900) + 100
    lead = prefix.strip().upper() if prefix else str(secrets.randbelow(9) + 1)
    return f"{lead}-{g1}-{g2}-{g3}"


def compute_credential_signature(
    secret_key: str,
    verification_code: str,
    user_id: str,
    credential_kind: str,
    issued_iso: str,
) -> str:
    payload = f"{verification_code}|{user_id}|{credential_kind}|{issued_iso}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def map_score_to_cefr(score_percent: float | Decimal) -> dict[str, str]:
    """Map a 0-100 language test score to standard CEFR proficiency levels (A1 -> C2)."""
    s = float(score_percent)
    if s >= 90.0:
        return {"level": "C2", "label_en": "Proficient (Mastery)", "label_ar": "إتقان متقدم جداً (C2)"}
    if s >= 80.0:
        return {"level": "C1", "label_en": "Advanced (Effective Operational)", "label_ar": "متقدم (C1)"}
    if s >= 68.0:
        return {"level": "B2", "label_en": "Upper Intermediate (Vantage)", "label_ar": "فوق المتوسط (B2)"}
    if s >= 55.0:
        return {"level": "B1", "label_en": "Intermediate (Threshold)", "label_ar": "متوسط (B1)"}
    if s >= 40.0:
        return {"level": "A2", "label_en": "Elementary (Waystage)", "label_ar": "ابتدائي متقدم (A2)"}
    return {"level": "A1", "label_en": "Beginner (Breakthrough)", "label_ar": "مبتدئ (A1)"}


def evaluate_yemeni_university_eligibility(
    high_school_percentage: float | Decimal,
    high_school_stream: str,
    specialization: dict[str, Any],
) -> dict[str, Any]:
    """Validate applicant High-School GPA & Stream against Yemeni University / MOHE specialization rules."""
    gpa = Decimal(str(high_school_percentage))
    min_gpa = Decimal(str(specialization.get("min_high_school_gpa", "60.00")))
    allowed_streams = [s.upper() for s in (specialization.get("allowed_high_school_streams") or ["SCIENTIFIC", "LITERARY"])]
    stream_ok = high_school_stream.upper() in allowed_streams
    gpa_ok = gpa >= min_gpa

    reasons_ar: list[str] = []
    reasons_en: list[str] = []
    if not gpa_ok:
        reasons_ar.append(f"معدل الثانوية ({gpa}%) أقل من الحد الأدنى المطلوب للتخصص ({min_gpa}%).")
        reasons_en.append(f"High-school GPA ({gpa}%) is below the required minimum ({min_gpa}%).")
    if not stream_ok:
        reasons_ar.append(f"القسم الدراسي ({high_school_stream}) غير متوافق مع شروط التخصص.")
        reasons_en.append(f"High-school stream ({high_school_stream}) does not match program requirements.")

    return {
        "eligible": bool(gpa_ok and stream_ok),
        "gpa_ok": gpa_ok,
        "stream_ok": stream_ok,
        "reasons_ar": reasons_ar,
        "reasons_en": reasons_en,
    }


def build_linkedin_add_certification_url(
    *,
    credential_name: str,
    organization_name: str,
    issue_year: int,
    issue_month: int,
    verification_code: str,
    public_verify_base_url: str,
) -> str:
    """Build official 1-click LinkedIn 'Add to Profile -> Licenses & Certifications' URL."""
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


def evaluate_stackable_program_unlock(
    required_course_ids: list[str],
    completed_courses_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """
    Check if a learner has completed all required courses in a stackable program (in ANY order,
    including courses completed prior to viewing the program). If complete, return unlock payload
    for both the Program/Master Certificate and the Signed Letter of Confirmation.
    """
    req_set = [str(cid) for cid in required_course_ids]
    completed_items = []
    missing_ids = []

    for cid in req_set:
        rec = completed_courses_by_id.get(cid)
        if rec and rec.get("passed"):
            completed_items.append(
                {
                    "lms_course_id": cid,
                    "title_en": rec.get("title_en", ""),
                    "title_ar": rec.get("title_ar", ""),
                    "score_percent": float(rec.get("score_percent") or 100.0),
                    "completed_at": rec.get("completed_at"),
                }
            )
        else:
            missing_ids.append(cid)

    total = len(req_set)
    done = len(completed_items)
    avg_score = round(sum(i["score_percent"] for i in completed_items) / done, 2) if done else 0.0

    return {
        "unlocked": total > 0 and len(missing_ids) == 0,
        "completed_count": done,
        "total_required": total,
        "progress_percent": round((done / total) * 100.0, 1) if total else 0.0,
        "average_score_percent": avg_score,
        "missing_course_ids": missing_ids,
        "confirmation_letter_breakdown": completed_items,
    }
