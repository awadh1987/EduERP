"""Default Multi-Stage Approval Workflow Seeds for PRIVATE & PUBLIC Tenants (Phase E8.2).

Seeds sensible, idempotent multi-stage workflows for:
  - `future-academy-ye` (`PRIVATE`):
      * Finance & Payroll: Accountant -> Finance Manager -> Principal (high-value thresholds)
      * Academics & Curricula: Department Head/Teacher -> Principal
      * HR Leave: HR Manager -> Principal (for > 3 days)
      * Admissions Override & Document Signing & AI Mutation Proposals
  - `sanaa-public-01` (`PUBLIC`):
      * Includes `MINISTRY_AUDITOR` / District Education escalation and final sign-off stages
        for public grants, payroll/civil-service, curricula compliance, admission overrides,
        document issuance, and AI mutation proposals.
"""
from __future__ import annotations

import json
from typing import Any

from app.modules.approvals.service import ApprovalEngineService


def get_default_workflow_blueprints(institution_sector: str) -> list[dict[str, Any]]:
    """Returns canonical multi-stage workflow blueprints tailored to PRIVATE or PUBLIC sector."""
    sector = (institution_sector or "PRIVATE").strip().upper()
    is_public = sector == "PUBLIC"

    if not is_public:
        # PRIVATE sector (e.g. future-academy-ye): Accountant -> Finance Manager -> Principal
        return [
            {
                "code": "PRIV_FEE_DISCOUNT",
                "name_en": "Fee Discount Approval (Private)",
                "name_ar": "اعتماد خصم الرسوم الدراسية",
                "entity_type": "FEE_DISCOUNT",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Accountant Verification",
                        "step_name_ar": "مراجعة المحاسب",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "ACCOUNTANT",
                        "sla_hours": 12,
                        "escalation_role_code": "FINANCE_MANAGER",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Finance Manager Approval",
                        "step_name_ar": "اعتماد المدير المالي",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "FINANCE_MANAGER",
                        "sla_hours": 24,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {"discount_percent": {">": 10}},
                    },
                    {
                        "step_order": 3,
                        "step_name_en": "Principal High-Discount Sign-Off",
                        "step_name_ar": "اعتماد مدير المدرسة للخصم المرتفع",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {"discount_percent": {">": 25}},
                    },
                ],
            },
            {
                "code": "PRIV_RECEIPT_VOID",
                "name_en": "Receipt & Invoice Void Approval",
                "name_ar": "اعتماد إلغاء سندات القبض والفواتير",
                "entity_type": "RECEIPT_VOID",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Finance Manager Audit",
                        "step_name_ar": "تدقيق المدير المالي",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "FINANCE_MANAGER",
                        "sla_hours": 12,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Principal Sign-Off (High Value)",
                        "step_name_ar": "اعتماد مدير المدرسة للمبالغ الكبيرة",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {"amount": {">": 50000}},
                    },
                ],
            },
            {
                "code": "PRIV_BANK_RECEIPT_VERIFY",
                "name_en": "Bank Transfer Slip Verification",
                "name_ar": "التحقق من إشعارات التحويل البنكي",
                "entity_type": "BANK_RECEIPT_VERIFY",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Accountant Reconciliation",
                        "step_name_ar": "مطابقة المحاسب",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "ACCOUNTANT",
                        "sla_hours": 8,
                        "escalation_role_code": "FINANCE_MANAGER",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Finance Manager Large Transfer Check",
                        "step_name_ar": "تدقيق المدير المالي للتحويلات الكبيرة",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "FINANCE_MANAGER",
                        "sla_hours": 16,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {"amount": {">": 100000}},
                    },
                ],
            },
            {
                "code": "PRIV_MANUAL_JOURNAL",
                "name_en": "Manual GL Journal Posting",
                "name_ar": "اعتماد القيود المحاسبية اليدوية",
                "entity_type": "MANUAL_JOURNAL",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Finance Manager Verification",
                        "step_name_ar": "مراجعة المدير المالي",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "FINANCE_MANAGER",
                        "sla_hours": 12,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Principal Sign-Off",
                        "step_name_ar": "اعتماد مدير المدرسة",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {"total_amount": {">": 100000}},
                    },
                ],
            },
            {
                "code": "PRIV_PAYROLL_RUN",
                "name_en": "Monthly Payroll Run Approval",
                "name_ar": "اعتماد مسير الرواتب الشهري",
                "entity_type": "PAYROLL_RUN",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Accountant Payroll Audit",
                        "step_name_ar": "تدقيق المحاسب للرواتب",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "ACCOUNTANT",
                        "sla_hours": 12,
                        "escalation_role_code": "FINANCE_MANAGER",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Finance Manager Sign-Off",
                        "step_name_ar": "اعتماد المدير المالي",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "FINANCE_MANAGER",
                        "sla_hours": 24,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {},
                    },
                    {
                        "step_order": 3,
                        "step_name_en": "Principal Final Release",
                        "step_name_ar": "الإطلاق النهائي من مدير المدرسة",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
            {
                "code": "PRIV_GRADE_PUBLISH",
                "name_en": "Report Card & Gradebook Publication",
                "name_ar": "اعتماد نشر الدرجات والشهادات",
                "entity_type": "GRADE_PUBLISH",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Principal Academic Release",
                        "step_name_ar": "اعتماد مدير المدرسة لنشر النتائج",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
            {
                "code": "PRIV_CURRICULUM_SIGN_OFF",
                "name_en": "Curriculum Unit Sign-Off",
                "name_ar": "اعتماد وحدات المناهج العلمية",
                "entity_type": "CURRICULUM_SIGN_OFF",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Principal Curriculum Approval",
                        "step_name_ar": "اعتماد مدير المدرسة للمنهج",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 48,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
            {
                "code": "PRIV_REMOTE_EXAM_ADJUDICATION",
                "name_en": "Remote Exam Proctoring Adjudication",
                "name_ar": "البت في مخالفات المراقبة للاختبارات عن بُعد",
                "entity_type": "REMOTE_EXAM_ADJUDICATION",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Principal Integrity Review",
                        "step_name_ar": "مراجعة النزاهة الأكاديمية",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
            {
                "code": "PRIV_STAFF_LEAVE",
                "name_en": "Multi-Level Staff Leave Approval",
                "name_ar": "اعتماد إجازات الموظفين متعدد المراحل",
                "entity_type": "STAFF_LEAVE",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "HR Manager Balance Check",
                        "step_name_ar": "مراجعة مدير الموارد البشرية",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "HR_MANAGER",
                        "sla_hours": 24,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Principal Extended Leave Approval",
                        "step_name_ar": "اعتماد المدير للإجازات الممتدة",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {"days": {">": 3}},
                    },
                ],
            },
            {
                "code": "PRIV_ADMISSION_OVERRIDE",
                "name_en": "Admission Capacity / Age Override",
                "name_ar": "اعتماد استثناءات القبول والتسجيل",
                "entity_type": "ADMISSION_OVERRIDE",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Registrar Verification",
                        "step_name_ar": "مراجعة مسؤول القبول",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "REGISTRAR",
                        "sla_hours": 12,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Principal Override Approval",
                        "step_name_ar": "اعتماد مدير المدرسة للاستثناء",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
            {
                "code": "PRIV_DOCUMENT_SIGN",
                "name_en": "Official Document Signing & Issuance",
                "name_ar": "توقيع وإصدار الوثائق الرسمية",
                "entity_type": "DOCUMENT_SIGN",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Registrar Verification",
                        "step_name_ar": "مطابقة القبول والتسجيل",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "REGISTRAR",
                        "sla_hours": 12,
                        "escalation_role_code": "PRINCIPAL",
                        "condition_json": {},
                    },
                    {
                        "step_order": 2,
                        "step_name_en": "Principal Digital Seal",
                        "step_name_ar": "الختم الرقمي لمدير المدرسة",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 24,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
            {
                "code": "PRIV_AI_MUTATION_PROPOSAL",
                "name_en": "AI Copilot Proposed Mutation Gate",
                "name_ar": "بوابة اعتماد مقترحات المساعد الذكي",
                "entity_type": "AI_MUTATION_PROPOSAL",
                "sector_scope": "PRIVATE",
                "steps": [
                    {
                        "step_order": 1,
                        "step_name_en": "Human Checker Sign-Off",
                        "step_name_ar": "اعتماد المراجع البشري",
                        "execution_mode": "SEQUENTIAL",
                        "required_approvals": 1,
                        "target_role_code": "PRINCIPAL",
                        "sla_hours": 12,
                        "escalation_role_code": "SUPER_ADMIN",
                        "condition_json": {},
                    },
                ],
            },
        ]

    # PUBLIC sector (e.g. sanaa-public-01): includes MINISTRY_AUDITOR / District escalation roles
    return [
        {
            "code": "PUB_MANUAL_JOURNAL",
            "name_en": "Public Grant / Manual GL Journal Approval",
            "name_ar": "اعتماد قيود المنح والموازنة الحكومية",
            "entity_type": "MANUAL_JOURNAL",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "School Accountant Verification",
                    "step_name_ar": "تدقيق المحاسب المدرسي",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "ACCOUNTANT",
                    "sla_hours": 12,
                    "escalation_role_code": "PRINCIPAL",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "Principal Endorsement",
                    "step_name_ar": "مصادقة مدير المدرسة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 3,
                    "step_name_en": "Ministry / District Auditor Compliance Sign-Off",
                    "step_name_ar": "اعتماد مراقب الوزارة / المنطقة التعليمية",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {"total_amount": {">": 50000}},
                },
            ],
        },
        {
            "code": "PUB_PAYROLL_RUN",
            "name_en": "Public Civil-Service Roster & Incentive Approval",
            "name_ar": "اعتماد كشوف الخدمة المدنية والحوافز",
            "entity_type": "PAYROLL_RUN",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "HR & Principal Verification",
                    "step_name_ar": "تدقيق الموارد البشرية والإدارة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "District / Ministry Auditor Sign-Off",
                    "step_name_ar": "مصادقة مكتب التربية / الوزارة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {},
                },
            ],
        },
        {
            "code": "PUB_CURRICULUM_SIGN_OFF",
            "name_en": "National Curriculum Compliance Sign-Off",
            "name_ar": "اعتماد مواءمة المنهج الوطني",
            "entity_type": "CURRICULUM_SIGN_OFF",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "Principal Review",
                    "step_name_ar": "مراجعة مدير المدرسة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "Ministry Auditor Compliance Sign-Off",
                    "step_name_ar": "اعتماد موجه ومراقب الوزارة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {},
                },
            ],
        },
        {
            "code": "PUB_GRADE_PUBLISH",
            "name_en": "Public School Official Grade Publication",
            "name_ar": "اعتماد نشر نتائج المدرسة الحكومية",
            "entity_type": "GRADE_PUBLISH",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "Principal Grade Audit",
                    "step_name_ar": "مراجعة مدير المدرسة للدرجات",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "District Control Sign-Off",
                    "step_name_ar": "مصادقة كنترول المنطقة التعليمية",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {"is_final_term": {"==": True}},
                },
            ],
        },
        {
            "code": "PUB_ADMISSION_OVERRIDE",
            "name_en": "Catchment Zone Admission Override",
            "name_ar": "استثناء النطاق الجغرافي للقبول الحكومي",
            "entity_type": "ADMISSION_OVERRIDE",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "Principal Review",
                    "step_name_ar": "مراجعة مدير المدرسة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "District / Ministry Zoning Override",
                    "step_name_ar": "موافقة مكتب التربية على تجاوز النطاق",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {},
                },
            ],
        },
        {
            "code": "PUB_DOCUMENT_SIGN",
            "name_en": "Official Transcript & Transfer Certificate Issuance",
            "name_ar": "توقيع الشهادات ووثائق النقل الحكومية",
            "entity_type": "DOCUMENT_SIGN",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "Principal Seal",
                    "step_name_ar": "ختم مدير المدرسة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "Ministry Attestation",
                    "step_name_ar": "تصديق المنطقة التعليمية",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {"requires_ministry_seal": {"==": True}},
                },
            ],
        },
        {
            "code": "PUB_STAFF_LEAVE",
            "name_en": "Public Staff Leave Approval",
            "name_ar": "اعتماد إجازات الكادر الحكومي",
            "entity_type": "STAFF_LEAVE",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "Principal Approval",
                    "step_name_ar": "موافقة مدير المدرسة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 24,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
                {
                    "step_order": 2,
                    "step_name_en": "District Office Extended Leave Approval",
                    "step_name_ar": "اعتماد مكتب التربية للإجازات الطويلة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "MINISTRY_AUDITOR",
                    "sla_hours": 48,
                    "escalation_role_code": "SUPER_ADMIN",
                    "condition_json": {"days": {">": 5}},
                },
            ],
        },
        {
            "code": "PUB_AI_MUTATION_PROPOSAL",
            "name_en": "AI Proposal Governance (Public)",
            "name_ar": "حوكمة مقترحات المساعد الذكي (حكومي)",
            "entity_type": "AI_MUTATION_PROPOSAL",
            "sector_scope": "PUBLIC",
            "steps": [
                {
                    "step_order": 1,
                    "step_name_en": "Principal Compliance Check",
                    "step_name_ar": "مراجعة مدير المدرسة",
                    "execution_mode": "SEQUENTIAL",
                    "required_approvals": 1,
                    "target_role_code": "PRINCIPAL",
                    "sla_hours": 12,
                    "escalation_role_code": "MINISTRY_AUDITOR",
                    "condition_json": {},
                },
            ],
        },
    ]


def seed_default_workflows_in_memory(
    service: ApprovalEngineService,
    *,
    institution_sector: str,
    campus_id: str | None = None,
) -> list[str]:
    """Loads default PRIVATE or PUBLIC workflows into an in-memory `ApprovalEngineService`."""
    created_codes: list[str] = []
    for bp in get_default_workflow_blueprints(institution_sector):
        wf = service.create_workflow(
            code=bp["code"],
            name_en=bp["name_en"],
            name_ar=bp["name_ar"],
            entity_type=bp["entity_type"],
            campus_id=campus_id,
            sector_scope=bp["sector_scope"],
        )
        for st in bp["steps"]:
            service.add_workflow_step(
                workflow_id=wf.id,
                step_order=st["step_order"],
                step_name_en=st["step_name_en"],
                step_name_ar=st["step_name_ar"],
                execution_mode=st["execution_mode"],
                required_approvals=st["required_approvals"],
                target_role_code=st["target_role_code"],
                sla_hours=st["sla_hours"],
                escalation_role_code=st.get("escalation_role_code"),
                condition_json=st.get("condition_json", {}),
            )
        created_codes.append(wf.code)
    return created_codes


async def seed_default_approval_workflows_db(
    conn: Any,
    *,
    institution_sector: str,
    campus_id: str | None = None,
) -> list[str]:
    """Idempotently seeds default multi-stage workflows into a tenant PostgreSQL database."""
    from sqlalchemy import text

    seeded_codes: list[str] = []
    for bp in get_default_workflow_blueprints(institution_sector):
        wf_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO approval_workflows (
                        code, name_en, name_ar, entity_type, campus_id, sector_scope, is_active
                    )
                    VALUES (
                        :code, :name_en, :name_ar, :entity_type,
                        CAST(:campus_id AS uuid), :sector_scope, TRUE
                    )
                    ON CONFLICT (code) DO UPDATE
                    SET name_en = EXCLUDED.name_en,
                        name_ar = EXCLUDED.name_ar,
                        sector_scope = EXCLUDED.sector_scope,
                        updated_at = NOW()
                    RETURNING id::text
                    """
                ),
                {
                    "code": bp["code"],
                    "name_en": bp["name_en"],
                    "name_ar": bp["name_ar"],
                    "entity_type": bp["entity_type"],
                    "campus_id": campus_id,
                    "sector_scope": bp["sector_scope"],
                },
            )
        ).scalar_one()

        for st in bp["steps"]:
            await conn.execute(
                text(
                    """
                    INSERT INTO approval_workflow_steps (
                        workflow_id, step_order, step_name_en, step_name_ar,
                        execution_mode, required_approvals, target_role_code,
                        sla_hours, escalation_role_code, condition_json, allow_delegation
                    )
                    VALUES (
                        CAST(:workflow_id AS uuid), :step_order, :step_name_en, :step_name_ar,
                        :execution_mode, :required_approvals, :target_role_code,
                        :sla_hours, :escalation_role_code, CAST(:condition_json AS jsonb), TRUE
                    )
                    ON CONFLICT (workflow_id, step_order) DO UPDATE
                    SET step_name_en = EXCLUDED.step_name_en,
                        step_name_ar = EXCLUDED.step_name_ar,
                        target_role_code = EXCLUDED.target_role_code,
                        sla_hours = EXCLUDED.sla_hours,
                        escalation_role_code = EXCLUDED.escalation_role_code,
                        condition_json = EXCLUDED.condition_json,
                        updated_at = NOW()
                    """
                ),
                {
                    "workflow_id": wf_id,
                    "step_order": st["step_order"],
                    "step_name_en": st["step_name_en"],
                    "step_name_ar": st["step_name_ar"],
                    "execution_mode": st["execution_mode"],
                    "required_approvals": st["required_approvals"],
                    "target_role_code": st["target_role_code"],
                    "sla_hours": st["sla_hours"],
                    "escalation_role_code": st.get("escalation_role_code"),
                    "condition_json": json.dumps(st.get("condition_json", {})),
                },
            )
        seeded_codes.append(bp["code"])
    return seeded_codes
