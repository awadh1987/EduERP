"""Biometric Punch Parsing, Deduplication, Device Auth & Automatic Reconciliation Engine (Phase P3)."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def hash_device_secret(raw_secret: str) -> str:
    """Computes a deterministic SHA-256 hex digest for biometric terminal API keys."""
    return hashlib.sha256((raw_secret or "").strip().encode("utf-8")).hexdigest()


def verify_device_secret(raw_secret: str, stored_hash: str) -> bool:
    """Constant-time verification of a biometric terminal secret."""
    if not raw_secret or not stored_hash:
        return False
    return hmac.compare_digest(hash_device_secret(raw_secret), stored_hash.strip().lower())


def compute_punch_dedupe_hash(
    *,
    biometric_enroll_id: str,
    punch_timestamp: datetime,
    device_scope: str | None = None,
    punch_direction: str = "AUTO",
) -> str:
    """Deterministic idempotency hash preventing duplicate biometric raw punches."""
    ts_utc = (
        punch_timestamp.replace(tzinfo=timezone.utc)
        if punch_timestamp.tzinfo is None
        else punch_timestamp.astimezone(timezone.utc)
    )
    canonical = (
        f"{biometric_enroll_id.strip().upper()}|"
        f"{ts_utc.strftime('%Y-%m-%dT%H:%M:%S')}|"
        f"{(device_scope or 'USB').strip().upper()}|"
        f"{(punch_direction or 'AUTO').strip().upper()}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_timestamp_flexible(raw: str | datetime) -> datetime:
    """Parses ISO-8601 or ZKTeco `YYYY-MM-DD HH:MM:SS` timestamps into timezone-aware UTC datetimes."""
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=timezone.utc) if raw.tzinfo is None else raw.astimezone(timezone.utc)
    s = str(raw or "").strip()
    if not s:
        raise ValueError("Empty punch timestamp.")
    # Handle trailing Z
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d-%m-%Y %H:%M:%S",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"Unrecognized biometric timestamp format: {raw!r}")


_VERIFY_MODE_CODE_MAP: dict[str, str] = {
    "0": "FINGERPRINT",
    "1": "FINGERPRINT",
    "2": "FACE",
    "3": "PIN",
    "4": "RFID_CARD",
    "10": "RFID_CARD",
    "15": "FACE",
    "FP": "FINGERPRINT",
    "FINGER": "FINGERPRINT",
    "FINGERPRINT": "FINGERPRINT",
    "FACE": "FACE",
    "CARD": "RFID_CARD",
    "RFID": "RFID_CARD",
    "RFID_CARD": "RFID_CARD",
    "PIN": "PIN",
    "PASSWORD": "PIN",
}

_DIRECTION_CODE_MAP: dict[str, str] = {
    "0": "IN",
    "4": "IN",
    "IN": "IN",
    "CHECKIN": "IN",
    "CHECK_IN": "IN",
    "1": "OUT",
    "5": "OUT",
    "OUT": "OUT",
    "CHECKOUT": "OUT",
    "CHECK_OUT": "OUT",
    "AUTO": "AUTO",
}


def normalize_verify_mode(val: str | int | None) -> str:
    key = str(val if val is not None else "FINGERPRINT").strip().upper()
    return _VERIFY_MODE_CODE_MAP.get(key, "FINGERPRINT")


def normalize_punch_direction(val: str | int | None) -> str:
    key = str(val if val is not None else "AUTO").strip().upper()
    return _DIRECTION_CODE_MAP.get(key, "AUTO")


@dataclass(slots=True)
class ParsedPunch:
    biometric_enroll_id: str
    punch_timestamp: datetime
    punch_direction: str = "AUTO"
    verify_mode: str = "FINGERPRINT"


_TS_INLINE_RE = re.compile(r"(\d{4}[-/]\d{2}[-/]\d{2}[T\s]\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:?\d{2}|Z)?)")


def parse_zkteco_attlog_text(raw_text: str) -> list[ParsedPunch]:
    """Parses ZKTeco ADMS `/iclock/cdata` payload lines and USB `attlog.dat` tab/whitespace files.

    Typical ZKTeco line formats:
      - `1001\t2026-10-05 07:55:12\t0\t1\t0\t0`
      - `  1001  2026-10-05 07:55:12   0   1`
      - `PIN=1001\tTIME=2026-10-05 07:55:12\tSTATUS=0\tVERIFY=1`
    """
    punches: list[ParsedPunch] = []
    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.upper().startswith("OPLOG"):
            continue

        # Key=Value style (some ZKTeco Push / Hikvision text relays)
        if "=" in line and ("PIN=" in line.upper() or "TIME=" in line.upper()):
            kv: dict[str, str] = {}
            for tok in re.split(r"[\t,;]+", line):
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    kv[k.strip().upper()] = v.strip()
            enroll = kv.get("PIN") or kv.get("ENROLL_ID") or kv.get("USERID") or kv.get("BADGENUMBER")
            ts_str = kv.get("TIME") or kv.get("TIMESTAMP") or kv.get("CHECKTIME")
            if enroll and ts_str:
                try:
                    punches.append(
                        ParsedPunch(
                            biometric_enroll_id=enroll,
                            punch_timestamp=parse_timestamp_flexible(ts_str),
                            punch_direction=normalize_punch_direction(kv.get("STATUS") or kv.get("DIRECTION")),
                            verify_mode=normalize_verify_mode(kv.get("VERIFY") or kv.get("VERIFY_MODE")),
                        )
                    )
                except ValueError:
                    continue
            continue

        # Standard tab-separated ZKTeco attlog line
        if "\t" in line:
            parts = [p.strip() for p in line.split("\t") if p.strip() != ""]
            if len(parts) >= 2:
                enroll = parts[0]
                ts_candidate = parts[1]
                # Skip header rows if any
                if enroll.lower() in {"pin", "enroll_id", "biometric_enroll_id", "user_id", "userid"}:
                    continue
                try:
                    ts = parse_timestamp_flexible(ts_candidate)
                    direction = normalize_punch_direction(parts[2] if len(parts) > 2 else "AUTO")
                    vmode = normalize_verify_mode(parts[3] if len(parts) > 3 else "FINGERPRINT")
                    punches.append(
                        ParsedPunch(
                            biometric_enroll_id=enroll,
                            punch_timestamp=ts,
                            punch_direction=direction,
                            verify_mode=vmode,
                        )
                    )
                    continue
                except ValueError:
                    pass

        # Whitespace-separated ZKTeco attlog line: <enroll> <YYYY-MM-DD> <HH:MM:SS> [status] [verify]
        m = _TS_INLINE_RE.search(line)
        if m:
            enroll = line[: m.start()].strip()
            ts_str = m.group(1).strip()
            rest = [tok for tok in line[m.end() :].strip().split() if tok]
            if enroll and enroll.lower() not in {"pin", "enroll_id", "biometric_enroll_id", "user_id"}:
                try:
                    punches.append(
                        ParsedPunch(
                            biometric_enroll_id=enroll,
                            punch_timestamp=parse_timestamp_flexible(ts_str),
                            punch_direction=normalize_punch_direction(rest[0] if len(rest) > 0 else "AUTO"),
                            verify_mode=normalize_verify_mode(rest[1] if len(rest) > 1 else "FINGERPRINT"),
                        )
                    )
                except ValueError:
                    continue
    return punches


def parse_punch_file_bytes(raw_bytes: bytes, filename: str) -> list[ParsedPunch]:
    """Parses uploaded `.dat`, `.txt`, `.csv`, or `.xlsx` biometric terminal log files."""
    fname = (filename or "attlog.dat").strip().lower()
    if fname.endswith(".xlsx") or fname.endswith(".xlsm"):
        wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(c or "").strip().lower() for c in rows[0]]
        has_header = any(
            h in {"biometric_enroll_id", "enroll_id", "pin", "user_id", "userid", "rfid_card_uid", "timestamp", "punch_timestamp", "time", "datetime"}
            for h in headers
        )
        start_idx = 1 if has_header else 0
        punches: list[ParsedPunch] = []
        for r in rows[start_idx:]:
            if not r or all(v is None or str(v).strip() == "" for v in r):
                continue
            if has_header:
                rec = {headers[i]: r[i] for i in range(min(len(headers), len(r)))}
                enroll = (
                    rec.get("biometric_enroll_id")
                    or rec.get("enroll_id")
                    or rec.get("pin")
                    or rec.get("user_id")
                    or rec.get("userid")
                    or rec.get("rfid_card_uid")
                )
                ts_val = (
                    rec.get("punch_timestamp")
                    or rec.get("timestamp")
                    or rec.get("time")
                    or rec.get("datetime")
                    or rec.get("checktime")
                )
                direction = rec.get("punch_direction") or rec.get("direction") or rec.get("status") or "AUTO"
                vmode = rec.get("verify_mode") or rec.get("verify") or "FINGERPRINT"
            else:
                enroll = r[0] if len(r) > 0 else None
                ts_val = r[1] if len(r) > 1 else None
                direction = r[2] if len(r) > 2 else "AUTO"
                vmode = r[3] if len(r) > 3 else "FINGERPRINT"
            if not enroll or not ts_val:
                continue
            try:
                punches.append(
                    ParsedPunch(
                        biometric_enroll_id=str(enroll).strip(),
                        punch_timestamp=parse_timestamp_flexible(ts_val),
                        punch_direction=normalize_punch_direction(direction),
                        verify_mode=normalize_verify_mode(vmode),
                    )
                )
            except ValueError:
                continue
        return punches

    decoded = raw_bytes.decode("utf-8-sig", errors="replace")
    if fname.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(decoded))
        if reader.fieldnames and any(
            (f or "").strip().lower()
            in {"biometric_enroll_id", "enroll_id", "pin", "user_id", "rfid_card_uid", "punch_timestamp", "timestamp", "time"}
            for f in reader.fieldnames
        ):
            punches = []
            for row in reader:
                norm = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
                enroll = (
                    norm.get("biometric_enroll_id")
                    or norm.get("enroll_id")
                    or norm.get("pin")
                    or norm.get("user_id")
                    or norm.get("rfid_card_uid")
                )
                ts_val = (
                    norm.get("punch_timestamp")
                    or norm.get("timestamp")
                    or norm.get("time")
                    or norm.get("datetime")
                )
                if not enroll or not ts_val:
                    continue
                try:
                    punches.append(
                        ParsedPunch(
                            biometric_enroll_id=enroll,
                            punch_timestamp=parse_timestamp_flexible(ts_val),
                            punch_direction=normalize_punch_direction(
                                norm.get("punch_direction") or norm.get("direction") or norm.get("status")
                            ),
                            verify_mode=normalize_verify_mode(norm.get("verify_mode") or norm.get("verify")),
                        )
                    )
                except ValueError:
                    continue
            return punches
        # Headerless CSV: enroll, timestamp, [direction], [verify_mode]
        punches = []
        for cols in csv.reader(io.StringIO(decoded)):
            if len(cols) < 2:
                continue
            try:
                punches.append(
                    ParsedPunch(
                        biometric_enroll_id=cols[0].strip(),
                        punch_timestamp=parse_timestamp_flexible(cols[1].strip()),
                        punch_direction=normalize_punch_direction(cols[2] if len(cols) > 2 else "AUTO"),
                        verify_mode=normalize_verify_mode(cols[3] if len(cols) > 3 else "FINGERPRINT"),
                    )
                )
            except ValueError:
                continue
        return punches

    return parse_zkteco_attlog_text(decoded)


def _time_to_minutes(t: time) -> int:
    return t.hour * 60 + t.minute


async def ingest_and_reconcile_punches(
    db: AsyncSession,
    *,
    punches: list[ParsedPunch],
    device_id: str | None = None,
    device_scope: str = "USB",
    recorded_by: str | None = None,
    student_late_cutoff: time = time(8, 15),
) -> dict[str, Any]:
    """Resolves enroll IDs / RFID UIDs against students & staff, inserts idempotently, and reconciles daily attendance."""
    if not punches:
        return {
            "parsed_count": 0,
            "inserted_count": 0,
            "duplicate_skipped_count": 0,
            "unmatched_count": 0,
            "reconciled_students": 0,
            "reconciled_staff": 0,
        }

    # Build lookup maps for active students and staff (by biometric_enroll_id, rfid_card_uid, admission_no / employee_code fallback)
    stu_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, biometric_enroll_id, rfid_card_uid, admission_no
                FROM students
                WHERE status = 'ACTIVE'
                  AND (biometric_enroll_id IS NOT NULL OR rfid_card_uid IS NOT NULL)
                """
            )
        )
    ).mappings().all()

    staff_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, biometric_enroll_id, rfid_card_uid, employee_code
                FROM staff_profiles
                WHERE is_active = TRUE
                  AND (biometric_enroll_id IS NOT NULL OR rfid_card_uid IS NOT NULL)
                """
            )
        )
    ).mappings().all()

    student_lookup: dict[str, str] = {}
    for s in stu_rows:
        if s["biometric_enroll_id"]:
            student_lookup[str(s["biometric_enroll_id"]).strip().upper()] = s["id"]
        if s["rfid_card_uid"]:
            student_lookup[str(s["rfid_card_uid"]).strip().upper()] = s["id"]

    staff_lookup: dict[str, str] = {}
    for st in staff_rows:
        if st["biometric_enroll_id"]:
            staff_lookup[str(st["biometric_enroll_id"]).strip().upper()] = st["id"]
        if st["rfid_card_uid"]:
            staff_lookup[str(st["rfid_card_uid"]).strip().upper()] = st["id"]

    inserted_count = 0
    duplicate_skipped_count = 0
    unmatched_count = 0
    affected_student_dates: set[tuple[str, date]] = set()
    affected_staff_dates: set[tuple[str, date]] = set()

    for p in punches:
        enroll_key = p.biometric_enroll_id.strip().upper()
        matched_staff_id = staff_lookup.get(enroll_key)
        matched_student_id = student_lookup.get(enroll_key) if not matched_staff_id else None

        if matched_staff_id:
            person_type = "STAFF"
        elif matched_student_id:
            person_type = "STUDENT"
        else:
            unmatched_count += 1
            person_type = "STUDENT"  # Raw audit record preserved as unmatched

        dedupe = compute_punch_dedupe_hash(
            biometric_enroll_id=p.biometric_enroll_id,
            punch_timestamp=p.punch_timestamp,
            device_scope=device_scope,
            punch_direction=p.punch_direction,
        )

        res = await db.execute(
            text(
                """
                INSERT INTO biometric_raw_punches (
                    device_id, biometric_enroll_id, person_type,
                    student_id, staff_id, punch_timestamp,
                    punch_direction, verify_mode, dedupe_hash
                )
                VALUES (
                    CAST(:dev_id AS uuid), :enroll_id, :ptype,
                    CAST(:stu_id AS uuid), CAST(:stf_id AS uuid), :ts,
                    :dir, :vmode, :dedupe
                )
                ON CONFLICT (dedupe_hash) DO NOTHING
                RETURNING id::text
                """
            ),
            {
                "dev_id": device_id,
                "enroll_id": p.biometric_enroll_id.strip(),
                "ptype": person_type,
                "stu_id": matched_student_id,
                "stf_id": matched_staff_id,
                "ts": p.punch_timestamp,
                "dir": p.punch_direction,
                "vmode": p.verify_mode,
                "dedupe": dedupe,
            },
        )
        new_id = res.scalar_one_or_none()
        if new_id is None:
            duplicate_skipped_count += 1
        else:
            inserted_count += 1
            att_date = p.punch_timestamp.astimezone(timezone.utc).date()
            if matched_student_id:
                affected_student_dates.add((matched_student_id, att_date))
            elif matched_staff_id:
                affected_staff_dates.add((matched_staff_id, att_date))

    rec_res = await reconcile_biometric_punches(
        db,
        student_dates=affected_student_dates,
        staff_dates=affected_staff_dates,
        recorded_by=recorded_by,
        student_late_cutoff=student_late_cutoff,
    )

    return {
        "parsed_count": len(punches),
        "inserted_count": inserted_count,
        "duplicate_skipped_count": duplicate_skipped_count,
        "unmatched_count": unmatched_count,
        "reconciled_students": rec_res["reconciled_students"],
        "reconciled_staff": rec_res["reconciled_staff"],
    }


async def reconcile_biometric_punches(
    db: AsyncSession,
    *,
    student_dates: set[tuple[str, date]] | None = None,
    staff_dates: set[tuple[str, date]] | None = None,
    target_date: date | None = None,
    recorded_by: str | None = None,
    student_late_cutoff: time = time(8, 15),
) -> dict[str, int]:
    """Reconciles raw biometric punches into `student_attendance` and `staff_daily_attendance`."""
    if student_dates is None and staff_dates is None and target_date is not None:
        raw_pairs = (
            await db.execute(
                text(
                    """
                    SELECT student_id::text AS student_id, staff_id::text AS staff_id,
                           (punch_timestamp AT TIME ZONE 'UTC')::date AS pdate
                    FROM biometric_raw_punches
                    WHERE (punch_timestamp AT TIME ZONE 'UTC')::date = :dt
                      AND (student_id IS NOT NULL OR staff_id IS NOT NULL)
                    """
                ),
                {"dt": target_date},
            )
        ).mappings().all()
        student_dates = {(r["student_id"], r["pdate"]) for r in raw_pairs if r["student_id"]}
        staff_dates = {(r["staff_id"], r["pdate"]) for r in raw_pairs if r["staff_id"]}

    student_dates = student_dates or set()
    staff_dates = staff_dates or set()

    reconciled_students = 0
    reconciled_staff = 0

    # Fallback section if a student has no explicit section enrollment yet
    fallback_section_id: str | None = None
    if student_dates:
        fallback_section_id = (
            await db.execute(text("SELECT id::text FROM sections ORDER BY name_en LIMIT 1"))
        ).scalar_one_or_none()

    # 1. Reconcile Students -> student_attendance (daily NULL timetable_slot_id)
    for stu_id, att_date in sorted(student_dates):
        first_ts = (
            await db.execute(
                text(
                    """
                    SELECT MIN(punch_timestamp)
                    FROM biometric_raw_punches
                    WHERE student_id = CAST(:sid AS uuid)
                      AND (punch_timestamp AT TIME ZONE 'UTC')::date = :dt
                    """
                ),
                {"sid": stu_id, "dt": att_date},
            )
        ).scalar_one_or_none()
        if not first_ts:
            continue

        sec_id = (
            await db.execute(
                text(
                    """
                    SELECT section_id::text
                    FROM student_enrollments
                    WHERE student_id = CAST(:sid AS uuid)
                    ORDER BY (enrollment_status = 'ENROLLED') DESC, enrolled_at DESC
                    LIMIT 1
                    """
                ),
                {"sid": stu_id},
            )
        ).scalar_one_or_none() or fallback_section_id
        if not sec_id:
            continue

        first_time = first_ts.astimezone(timezone.utc).time()
        att_status = "LATE" if first_time > student_late_cutoff else "PRESENT"

        existing_att_id = (
            await db.execute(
                text(
                    """
                    SELECT id::text
                    FROM student_attendance
                    WHERE student_id = CAST(:sid AS uuid)
                      AND attendance_date = :dt
                      AND timetable_slot_id IS NULL
                    LIMIT 1
                    """
                ),
                {"sid": stu_id, "dt": att_date},
            )
        ).scalar_one_or_none()

        if existing_att_id:
            await db.execute(
                text(
                    """
                    UPDATE student_attendance
                    SET section_id = CAST(:sec AS uuid),
                        status = :st,
                        check_in_method = 'BIOMETRIC',
                        check_in_time = :ts,
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {"sec": sec_id, "st": att_status, "ts": first_ts, "id": existing_att_id},
            )
        else:
            await db.execute(
                text(
                    """
                    INSERT INTO student_attendance (
                        student_id, section_id, timetable_slot_id, attendance_date,
                        status, check_in_method, check_in_time, recorded_by, origin_node_id
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:sec AS uuid), NULL, :dt,
                        :st, 'BIOMETRIC', :ts, CAST(:rec_by AS uuid), 'biometric'
                    )
                    """
                ),
                {
                    "sid": stu_id,
                    "sec": sec_id,
                    "dt": att_date,
                    "st": att_status,
                    "ts": first_ts,
                    "rec_by": recorded_by,
                },
            )
        reconciled_students += 1

    # 2. Reconcile Staff / Teachers / Faculty -> staff_daily_attendance (+ legacy staff_attendance)
    for stf_id, att_date in sorted(staff_dates):
        stf = (
            await db.execute(
                text(
                    """
                    SELECT shift_start_time, shift_end_time, grace_minutes
                    FROM staff_profiles
                    WHERE id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": stf_id},
            )
        ).mappings().first()
        if not stf:
            continue

        punch_rows = (
            await db.execute(
                text(
                    """
                    SELECT punch_timestamp, punch_direction
                    FROM biometric_raw_punches
                    WHERE staff_id = CAST(:sid AS uuid)
                      AND (punch_timestamp AT TIME ZONE 'UTC')::date = :dt
                    ORDER BY punch_timestamp ASC
                    """
                ),
                {"sid": stf_id, "dt": att_date},
            )
        ).mappings().all()
        if not punch_rows:
            continue

        first_in_at: datetime = punch_rows[0]["punch_timestamp"]
        last_out_at: datetime | None = (
            punch_rows[-1]["punch_timestamp"]
            if len(punch_rows) > 1 or punch_rows[-1]["punch_direction"] == "OUT"
            else None
        )
        if last_out_at is not None and last_out_at <= first_in_at and len(punch_rows) == 1:
            last_out_at = None

        shift_start: time = stf["shift_start_time"] or time(8, 0)
        shift_end: time = stf["shift_end_time"] or time(14, 0)
        grace_min: int = int(stf["grace_minutes"] if stf["grace_minutes"] is not None else 15)

        first_in_min = _time_to_minutes(first_in_at.astimezone(timezone.utc).time())
        shift_start_min = _time_to_minutes(shift_start)
        shift_end_min = _time_to_minutes(shift_end)

        late_minutes = max(0, first_in_min - (shift_start_min + grace_min))

        if last_out_at is not None:
            worked_minutes = max(0, int((last_out_at - first_in_at).total_seconds() // 60))
            last_out_min = _time_to_minutes(last_out_at.astimezone(timezone.utc).time())
            early_leave_minutes = max(0, shift_end_min - last_out_min)
            overtime_minutes = max(0, last_out_min - shift_end_min)
        else:
            worked_minutes = 0
            early_leave_minutes = 0
            overtime_minutes = 0

        daily_status = "LATE" if late_minutes > 0 else "PRESENT"

        await db.execute(
            text(
                """
                INSERT INTO staff_daily_attendance (
                    staff_id, attendance_date, first_in_at, last_out_at,
                    worked_minutes, late_minutes, early_leave_minutes, overtime_minutes,
                    status, source, updated_at
                )
                VALUES (
                    CAST(:sid AS uuid), :dt, :first_in, :last_out,
                    :worked, :late, :early, :ot,
                    :st, 'BIOMETRIC', NOW()
                )
                ON CONFLICT (staff_id, attendance_date) DO UPDATE
                SET first_in_at = EXCLUDED.first_in_at,
                    last_out_at = EXCLUDED.last_out_at,
                    worked_minutes = EXCLUDED.worked_minutes,
                    late_minutes = EXCLUDED.late_minutes,
                    early_leave_minutes = EXCLUDED.early_leave_minutes,
                    overtime_minutes = EXCLUDED.overtime_minutes,
                    status = EXCLUDED.status,
                    source = 'BIOMETRIC',
                    updated_at = NOW()
                """
            ),
            {
                "sid": stf_id,
                "dt": att_date,
                "first_in": first_in_at,
                "last_out": last_out_at,
                "worked": worked_minutes,
                "late": late_minutes,
                "early": early_leave_minutes,
                "ot": overtime_minutes,
                "st": daily_status,
            },
        )

        # Mirror into legacy `staff_attendance` table for backward compatibility
        await db.execute(
            text(
                """
                INSERT INTO staff_attendance (
                    staff_id, attendance_date, check_in_at, check_out_at, status, source
                )
                VALUES (
                    CAST(:sid AS uuid), :dt, :first_in, :last_out, :st, 'BIOMETRIC'
                )
                ON CONFLICT (staff_id, attendance_date) DO UPDATE
                SET check_in_at = EXCLUDED.check_in_at,
                    check_out_at = COALESCE(EXCLUDED.check_out_at, staff_attendance.check_out_at),
                    status = EXCLUDED.status,
                    source = 'BIOMETRIC'
                """
            ),
            {
                "sid": stf_id,
                "dt": att_date,
                "first_in": first_in_at,
                "last_out": last_out_at,
                "st": daily_status,
            },
        )
        reconciled_staff += 1

    return {
        "reconciled_students": reconciled_students,
        "reconciled_staff": reconciled_staff,
    }
