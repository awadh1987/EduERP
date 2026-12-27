"""Platform Landing Panoramic Motion & PowerPoint Slide Deck Config (Phase E9.1).

Revision ID: 0004_platform_landing_motion
Revises: 0003_platform_branding_and_profiles
Create Date: 2026-12-26 16:05:00.000000

Extends erp_control_plane.platform_branding with a structured JSONB column
`landing_motion_config` storing the School Education Cloud root platform
PowerPoint-style slide deck and panoramic motion settings, plus seeds the
bilingual School Education Cloud default deck (Multi-Tenant Isolation,
Online Learning/Jitsi, AI Copilot, Offline Campus Edge).
"""
from __future__ import annotations

import json
from typing import Sequence, Union

from alembic import op

revision: str = "0004_platform_landing_motion"
down_revision: Union[str, None] = "0003_platform_branding_and_profiles"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


DEFAULT_PLATFORM_LANDING_MOTION_CONFIG = {
    "presentation_mode": "HYBRID_SCROLL_DECK",
    "transition_preset": "ZOOM_PANORAMA",
    "panoramic_motion": {
        "enabled": True,
        "mode": "KEN_BURNS",
        "speed_seconds": 18,
        "auto_play": True,
        "interval_ms": 6500,
    },
    "slides": [
        {
            "id": "platform-isolation",
            "order": 0,
            "badge_en": "Database-per-Tenant Isolation",
            "badge_ar": "عزل كامل بقواعد بيانات مستقلة",
            "title_en": "One Sovereign PostgreSQL Database for Every School",
            "title_ar": "قاعدة بيانات PostgreSQL مستقلة لكل مدرسة وكلية",
            "subtitle_en": "PgBouncer pooling, zero cross-tenant leakage, external PostgreSQL host support, and automated encrypted GFS backups across every campus.",
            "subtitle_ar": "توجيه فوري عبر PgBouncer مع عزل تام للبيانات ودعم خوادم قواعد البيانات الخارجية والنسخ الاحتياطي المشفّر GFS.",
            "cta_label_en": "Open Super Admin",
            "cta_label_ar": "لوحة إدارة المنصة",
            "cta_href": "/super-admin",
            "media_url": "/media/platform/landing/platform-multitenant-panorama.jpg",
            "media_type": "PANORAMA_IMAGE",
            "focal_point": "50% 45%",
            "overlay_opacity": 0.54,
            "transition_override": None,
        },
        {
            "id": "platform-lms-jitsi",
            "order": 1,
            "badge_en": "Online Learning & Jitsi Live",
            "badge_ar": "التعليم الإلكتروني والفصول المباشرة",
            "title_en": "Unified LMS, SCORM Labs & Live Jitsi Classrooms",
            "title_ar": "منصة تعليم إلكتروني متكاملة وفصول Jitsi تفاعلية",
            "subtitle_en": "Stream interactive courses, run proctored remote exams with browser lock, and sync attendance directly into bilingual transcripts.",
            "subtitle_ar": "بث الدروس المباشرة، إدارة الاختبارات عن بُعد بمراقبة ذكية، ومزامنة الحضور والدرجات تلقائياً في السجل الأكاديمي.",
            "cta_label_en": "Explore Portal Login",
            "cta_label_ar": "دخول البوابات",
            "cta_href": "/login",
            "media_url": "/media/platform/landing/platform-online-learning-panorama.jpg",
            "media_type": "PANORAMA_IMAGE",
            "focal_point": "50% 50%",
            "overlay_opacity": 0.52,
            "transition_override": "SLIDE_PUSH",
        },
        {
            "id": "platform-ai-copilot",
            "order": 2,
            "badge_en": "Gemini & Ollama AI Copilot",
            "badge_ar": "المساعد الذكي عبر Gemini و Ollama",
            "title_en": "Maker-Checker Governed AI Across Finance & Academics",
            "title_ar": "ذكاء اصطناعي محكوم بمسارات اعتماد للمالية والأكاديمية",
            "subtitle_en": "Draft lesson plans, generate bilingual report narratives, and queue fee or grading proposals through auditable multi-stage approvals.",
            "subtitle_ar": "إعداد الخطط الدراسية وتحليل الأداء وتقديم مقترحات ذكية تمر جميعها عبر محرك الاعتمادات والتدقيق غير القابل للتعديل.",
            "cta_label_en": "Sign In to Workspace",
            "cta_label_ar": "الدخول إلى مساحة العمل",
            "cta_href": "/login",
            "media_url": "/media/platform/landing/platform-ai-copilot-panorama.jpg",
            "media_type": "PANORAMA_IMAGE",
            "focal_point": "50% 40%",
            "overlay_opacity": 0.56,
            "transition_override": "MORPH_FADE",
        },
        {
            "id": "platform-offline-edge",
            "order": 3,
            "badge_en": "Offline Campus Edge (.apk / .exe)",
            "badge_ar": "التشغيل المحلي بدون إنترنت (.apk / .exe)",
            "title_en": "Uninterrupted Campus Operations Even When Offline",
            "title_ar": "استمرارية العمل المدرسي والجامعي حتى عند انقطاع الإنترنت",
            "subtitle_en": "Run local attendance, canteen POS, and exam grading on Android tablets or Windows campus servers with signed delta sync to the cloud.",
            "subtitle_ar": "سجّل الحضور والرسوم والاختبارات محلياً عبر تطبيقات الأندرويد وخوادم الويندوز مع مزامنة سحابية آمنة فور عودة الاتصال.",
            "cta_label_en": "Request School Demo",
            "cta_label_ar": "اطلب عرضاً لمدرستك",
            "cta_href": "/apply",
            "media_url": "/media/platform/landing/platform-campus-edge-panorama.jpg",
            "media_type": "PANORAMA_IMAGE",
            "focal_point": "50% 55%",
            "overlay_opacity": 0.5,
            "transition_override": "CURTAIN_WIPE",
        },
    ],
}


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE platform_branding
            ADD COLUMN IF NOT EXISTS landing_motion_config JSONB NOT NULL DEFAULT '{}'::jsonb;
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_platform_landing_motion_is_object'
            ) THEN
                ALTER TABLE platform_branding
                    ADD CONSTRAINT chk_platform_landing_motion_is_object
                    CHECK (jsonb_typeof(landing_motion_config) = 'object');
            END IF;
        END $$;
        """
    )

    seeded_json = json.dumps(DEFAULT_PLATFORM_LANDING_MOTION_CONFIG, ensure_ascii=False).replace("'", "''")
    op.execute(
        f"""
        UPDATE platform_branding
        SET platform_name_en = CASE
                WHEN platform_name_en IN ('EduERP Cloud Platform', 'School ERP Cloud') THEN 'School Education Cloud'
                ELSE platform_name_en
            END,
            platform_name_ar = CASE
                WHEN platform_name_ar LIKE '%EduERP%' THEN 'سحابة التعليم المدرسي'
                ELSE platform_name_ar
            END,
            landing_motion_config = CASE
                WHEN landing_motion_config IS NULL OR landing_motion_config = '{{}}'::jsonb
                    THEN '{seeded_json}'::jsonb
                ELSE landing_motion_config
            END,
            updated_at = NOW()
        WHERE id = 1;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE platform_branding
            DROP CONSTRAINT IF EXISTS chk_platform_landing_motion_is_object;
        """
    )
    op.execute(
        """
        ALTER TABLE platform_branding
            DROP COLUMN IF EXISTS landing_motion_config;
        """
    )
