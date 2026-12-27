"""Expand institution_type constraints & allow nullable OTP columns for reversible OTP bypass.

Revision ID: 0008_expanded_institution_types
Revises: 0007_platform_payment_gateways
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op

revision = "0008_expanded_institution_types"
down_revision = "0007_platform_payment_gateways"
branch_labels = None
depends_on = None

_EXPANDED_TYPES_SQL = (
    "'K12', 'COLLEGE', 'MULTI_CAMPUS', "
    "'K12_SCHOOL', 'COLLEGE_UNIVERSITY', 'MULTI_CAMPUS_GROUP', "
    "'TRAINING_INSTITUTE', 'KINDERGARTEN_NURSERY'"
)
_LEGACY_TYPES_SQL = "'K12', 'COLLEGE', 'MULTI_CAMPUS'"


def upgrade() -> None:
    op.execute(
        f"""
        ALTER TABLE tenants
            DROP CONSTRAINT IF EXISTS tenants_institution_type_check;
        ALTER TABLE tenants
            ADD CONSTRAINT tenants_institution_type_check
            CHECK (institution_type IN ({_EXPANDED_TYPES_SQL}));

        ALTER TABLE tenant_registrations
            DROP CONSTRAINT IF EXISTS tenant_registrations_institution_type_check;
        ALTER TABLE tenant_registrations
            ADD CONSTRAINT tenant_registrations_institution_type_check
            CHECK (institution_type IN ({_EXPANDED_TYPES_SQL}));

        ALTER TABLE tenant_registrations
            ALTER COLUMN otp_code_hash DROP NOT NULL,
            ALTER COLUMN otp_expires_at DROP NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE tenants
        SET institution_type = CASE institution_type
            WHEN 'K12_SCHOOL' THEN 'K12'
            WHEN 'COLLEGE_UNIVERSITY' THEN 'COLLEGE'
            WHEN 'MULTI_CAMPUS_GROUP' THEN 'MULTI_CAMPUS'
            ELSE 'K12'
        END
        WHERE institution_type NOT IN ({_LEGACY_TYPES_SQL});

        UPDATE tenant_registrations
        SET institution_type = CASE institution_type
            WHEN 'K12_SCHOOL' THEN 'K12'
            WHEN 'COLLEGE_UNIVERSITY' THEN 'COLLEGE'
            WHEN 'MULTI_CAMPUS_GROUP' THEN 'MULTI_CAMPUS'
            ELSE 'K12'
        END
        WHERE institution_type NOT IN ({_LEGACY_TYPES_SQL});

        ALTER TABLE tenants
            DROP CONSTRAINT IF EXISTS tenants_institution_type_check;
        ALTER TABLE tenants
            ADD CONSTRAINT tenants_institution_type_check
            CHECK (institution_type IN ({_LEGACY_TYPES_SQL}));

        ALTER TABLE tenant_registrations
            DROP CONSTRAINT IF EXISTS tenant_registrations_institution_type_check;
        ALTER TABLE tenant_registrations
            ADD CONSTRAINT tenant_registrations_institution_type_check
            CHECK (institution_type IN ({_LEGACY_TYPES_SQL}));
        """
    )
