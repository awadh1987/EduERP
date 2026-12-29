"""Pydantic v2 request/response schemas for Phase P18 Ministry Integration Hub."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

MinistryAuthorityLiteral = Literal["MOE_YEMEN", "MOHESR_YEMEN", "TEVT_YEMEN", "DUAL"]
AccreditationStatusLiteral = Literal[
    "LICENSED",
    "PROVISIONAL",
    "CAQAY_INSTITUTIONAL_ACCREDITED",
    "RENEWAL_PENDING",
]
SyncTransportModeLiteral = Literal["OFFICIAL_BATCH", "DIRECT_API", "HYBRID"]
AdmissionChannelLiteral = Literal[
    "OAS_GENERAL",
    "MOHESR_SCHOLARSHIP",
    "PARALLEL_PRIVATE",
    "MOE_ZONING",
    "TRANSFER_EQUIVALENCY",
]
MinistryGatewayAuthorityLiteral = Literal[
    "MOE_YEMEN",
    "MOHESR_YEMEN",
    "YCIT_HE_OAS",
    "CAQAY",
    "GOVERNORATE_OFFICE",
]
MinistryGatewayScopeLiteral = Literal[
    "VERIFY_CREDENTIAL",
    "PUSH_OAS_NOMINATIONS",
    "PULL_CENSUS",
]
ExamGradeLevelLiteral = Literal["GRADE_9", "GRADE_12"]


class MinistryProfileUpsertIn(BaseModel):
    ministry_authority: MinistryAuthorityLiteral = "MOE_YEMEN"
    statistical_institution_code: str | None = Field(default=None, max_length=80)
    license_number: str | None = Field(default=None, max_length=100)
    license_issue_date: date | None = None
    license_expiry_date: date | None = None
    governorate_code: str | None = Field(default=None, max_length=32)
    governorate_name_ar: str | None = Field(default=None, max_length=120)
    governorate_name_en: str | None = Field(default=None, max_length=120)
    directorate_code: str | None = Field(default=None, max_length=32)
    directorate_name_ar: str | None = Field(default=None, max_length=160)
    directorate_name_en: str | None = Field(default=None, max_length=160)
    accreditation_status: AccreditationStatusLiteral = "LICENSED"
    sync_transport_mode: SyncTransportModeLiteral = "OFFICIAL_BATCH"
    api_base_url: str | None = Field(default=None, max_length=500)
    api_credentials_raw: str | None = Field(default=None, max_length=2000)
    hmac_secret_raw: str | None = Field(default=None, max_length=500)
    enforce_ministry_seat_quota: bool = True
    notes: str | None = Field(default=None, max_length=2000)


class MinistryProgramQuotaUpsertIn(BaseModel):
    academic_year_id: str | None = None
    specialization_id: str | None = None
    program_grade_id: str | None = None
    ministry_program_code: str = Field(..., min_length=1, max_length=64)
    approved_seat_capacity: int = Field(..., ge=0, le=50000)
    ministry_scholarship_seats: int = Field(default=0, ge=0, le=50000)
    min_high_school_average: Decimal = Field(
        default=Decimal("60.00"), ge=Decimal("0.00"), le=Decimal("100.00")
    )
    allowed_secondary_streams: list[str] = Field(
        default_factory=lambda: ["SCIENTIFIC", "LITERARY", "TECHNICAL"]
    )
    caqay_accreditation_ref: str | None = Field(default=None, max_length=120)
    caqay_nars_mapped: bool = False
    notes: str | None = Field(default=None, max_length=2000)


class MinistryProgramQuotaUpdateIn(BaseModel):
    ministry_program_code: str | None = Field(default=None, min_length=1, max_length=64)
    approved_seat_capacity: int | None = Field(default=None, ge=0, le=50000)
    ministry_scholarship_seats: int | None = Field(default=None, ge=0, le=50000)
    min_high_school_average: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("100.00")
    )
    allowed_secondary_streams: list[str] | None = None
    caqay_accreditation_ref: str | None = Field(default=None, max_length=120)
    caqay_nars_mapped: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)


class MinistryStudentRecordUpsertIn(BaseModel):
    academic_year_id: str | None = None
    first_name_ar: str | None = Field(default=None, max_length=100)
    father_name_ar: str | None = Field(default=None, max_length=100)
    grandfather_name_ar: str | None = Field(default=None, max_length=100)
    family_name_ar: str | None = Field(default=None, max_length=100)
    title_surname_ar: str | None = Field(default=None, max_length=100)
    national_id_or_birth_cert_no: str | None = Field(default=None, max_length=80)
    secondary_or_basic_seat_no: str | None = Field(default=None, max_length=64)
    secondary_psn_pin: str | None = Field(default=None, max_length=64)
    secondary_graduation_year: int | None = Field(default=None, ge=1980, le=2040)
    secondary_stream: str | None = Field(default=None, max_length=32)
    secondary_percentage: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("100.00")
    )
    oas_coordination_no: str | None = Field(default=None, max_length=80)
    admission_channel: AdmissionChannelLiteral = "OAS_GENERAL"
    grade9_or_12_candidate_seat_no: str | None = Field(default=None, max_length=64)
    ministry_exam_grade_level: ExamGradeLevelLiteral | None = None
    continuous_assessment_score: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("100.00")
    )
    ministry_final_exam_score: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("100.00")
    )
    continuous_assessment_locked: bool | None = None
    ministry_graduation_attestation_no: str | None = Field(default=None, max_length=100)
    metadata_json: dict[str, Any] | None = None


class OASNominationRowIn(BaseModel):
    oas_coordination_no: str = Field(..., min_length=1, max_length=80)
    full_name_ar: str | None = None
    first_name_ar: str | None = None
    father_name_ar: str | None = None
    grandfather_name_ar: str | None = None
    family_name_ar: str | None = None
    title_surname_ar: str | None = None
    full_name_en: str | None = None
    national_id_or_birth_cert_no: str | None = None
    secondary_or_basic_seat_no: str | None = None
    secondary_psn_pin: str | None = None
    secondary_graduation_year: int | None = None
    secondary_stream: str = "SCIENTIFIC"
    secondary_percentage: Decimal
    ministry_program_code: str = Field(..., min_length=1, max_length=64)
    admission_channel: AdmissionChannelLiteral = "OAS_GENERAL"
    phone: str | None = None
    email: str | None = None
    gender: Literal["MALE", "FEMALE"] = "MALE"


class OASValidateJsonIn(BaseModel):
    academic_year_id: str | None = None
    source_filename: str | None = Field(default="oas_nominations.json", max_length=255)
    rows: list[OASNominationRowIn] = Field(..., min_length=1, max_length=5000)


class GraduationRosterCompileIn(BaseModel):
    academic_year_id: str | None = None
    program_grade_id: str | None = None
    student_ids: list[str] | None = Field(default=None, max_length=5000)
    batch_label: str | None = Field(default=None, max_length=160)


class GraduationAttestationEntryIn(BaseModel):
    student_id: str | None = None
    admission_no: str | None = None
    oas_coordination_no: str | None = None
    ministry_graduation_attestation_no: str = Field(..., min_length=2, max_length=100)
    attested_at: str | None = None


class GraduationAttestationsImportIn(BaseModel):
    batch_id: str | None = None
    entries: list[GraduationAttestationEntryIn] = Field(..., min_length=1, max_length=5000)


class MoeExamCandidateScoreUpdateIn(BaseModel):
    student_id: str
    continuous_assessment_score: Decimal = Field(..., ge=Decimal("0.00"), le=Decimal("100.00"))
    ministry_exam_grade_level: ExamGradeLevelLiteral | None = None


class MoeExamCandidatesLockIn(BaseModel):
    academic_year_id: str | None = None
    grade_level: ExamGradeLevelLiteral = "GRADE_12"
    lock_scores: bool = True
    score_updates: list[MoeExamCandidateScoreUpdateIn] = Field(default_factory=list, max_length=5000)


class MoeSeatNumberRowIn(BaseModel):
    student_id: str | None = None
    admission_no: str | None = None
    national_id_or_birth_cert_no: str | None = None
    grade9_or_12_candidate_seat_no: str = Field(..., min_length=1, max_length=64)
    secondary_psn_pin: str | None = None
    ministry_final_exam_score: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("100.00")
    )
    ministry_exam_grade_level: ExamGradeLevelLiteral | None = None


class MoeSeatNumbersImportIn(BaseModel):
    batch_id: str | None = None
    entries: list[MoeSeatNumberRowIn] = Field(..., min_length=1, max_length=5000)


class BatchDispatchIn(BaseModel):
    mode: Literal["OFFICIAL_BATCH", "DIRECT_API"] | None = None
    endpoint_path: str = Field(default="/ingest", max_length=255)


class MinistryApiClientCreateIn(BaseModel):
    client_name: str = Field(..., min_length=2, max_length=160)
    authority_code: MinistryGatewayAuthorityLiteral = "MOHESR_YEMEN"
    allowed_scopes: list[MinistryGatewayScopeLiteral] = Field(
        default_factory=lambda: ["VERIFY_CREDENTIAL"]
    )
    ip_allowlist: list[str] = Field(default_factory=list, max_length=50)
