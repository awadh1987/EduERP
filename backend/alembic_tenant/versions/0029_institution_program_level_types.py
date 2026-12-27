"""Multi-Institution Program Level Types & Curriculum Framework Types.

Revision ID: 0029_institution_program_level_types
Revises: 0028_phase_s2_nursery_care_and_group_ops
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Widen `programs_or_grades.level_type` to `VARCHAR(30)` and expand its CHECK
     constraint to support all canonical institution workspace taxonomies:
     `K12_GRADE`, `COLLEGE_PROGRAM`, `UNIVERSITY_PROGRAM`, `TRAINING_PROGRAM`,
     and `EARLY_CHILDHOOD`.
  2. Expand `programs_or_grades.stage_code` CHECK constraint to also accept
     `UNIVERSITY`, `TRAINING`, and `EARLY_CHILDHOOD` alongside legacy K-12/College stages.
  3. Expand `curriculum_frameworks.framework_type` CHECK constraint to also accept
     `VOCATIONAL` and `EARLY_CHILDHOOD` for Training Institutes and Kindergartens.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0029_institution_program_level_types"
down_revision: Union[str, None] = "0028_phase_s2_nursery_care_and_group_ops"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Widen programs_or_grades.level_type and allow all institution level types
        ALTER TABLE programs_or_grades
            ALTER COLUMN level_type TYPE VARCHAR(30);

        ALTER TABLE programs_or_grades
            DROP CONSTRAINT IF EXISTS programs_or_grades_level_type_check;
        ALTER TABLE programs_or_grades
            ADD CONSTRAINT programs_or_grades_level_type_check
            CHECK (level_type IN (
                'K12_GRADE',
                'COLLEGE_PROGRAM',
                'UNIVERSITY_PROGRAM',
                'TRAINING_PROGRAM',
                'EARLY_CHILDHOOD'
            ));

        -- 2. Expand stage_code check constraint for Training / University / Early Childhood
        ALTER TABLE programs_or_grades
            DROP CONSTRAINT IF EXISTS chk_programs_stage_code_v2;
        ALTER TABLE programs_or_grades
            ADD CONSTRAINT chk_programs_stage_code_v2
            CHECK (
                stage_code IS NULL OR stage_code IN (
                    'PRE_K', 'PRIMARY', 'PREP', 'SECONDARY',
                    'COLLEGE', 'POSTGRAD',
                    'UNIVERSITY', 'TRAINING', 'EARLY_CHILDHOOD'
                )
            );

        -- 3. Expand curriculum_frameworks.framework_type check constraint if table exists
        DO $$
        BEGIN
            IF to_regclass('public.curriculum_frameworks') IS NOT NULL THEN
                ALTER TABLE curriculum_frameworks
                    DROP CONSTRAINT IF EXISTS curriculum_frameworks_framework_type_check;
                ALTER TABLE curriculum_frameworks
                    ADD CONSTRAINT curriculum_frameworks_framework_type_check
                    CHECK (framework_type IN (
                        'NATIONAL', 'IGCSE', 'IB', 'BRITISH', 'AMERICAN',
                        'UNIVERSITY', 'VOCATIONAL', 'EARLY_CHILDHOOD', 'CUSTOM'
                    ));
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.curriculum_frameworks') IS NOT NULL THEN
                UPDATE curriculum_frameworks
                SET framework_type = 'CUSTOM'
                WHERE framework_type IN ('VOCATIONAL', 'EARLY_CHILDHOOD');

                ALTER TABLE curriculum_frameworks
                    DROP CONSTRAINT IF EXISTS curriculum_frameworks_framework_type_check;
                ALTER TABLE curriculum_frameworks
                    ADD CONSTRAINT curriculum_frameworks_framework_type_check
                    CHECK (framework_type IN (
                        'NATIONAL', 'IGCSE', 'IB', 'BRITISH', 'AMERICAN',
                        'UNIVERSITY', 'CUSTOM'
                    ));
            END IF;
        END $$;

        UPDATE programs_or_grades
        SET level_type = 'COLLEGE_PROGRAM'
        WHERE level_type IN ('UNIVERSITY_PROGRAM', 'TRAINING_PROGRAM');

        UPDATE programs_or_grades
        SET level_type = 'K12_GRADE'
        WHERE level_type = 'EARLY_CHILDHOOD';

        UPDATE programs_or_grades
        SET stage_code = 'COLLEGE'
        WHERE stage_code IN ('UNIVERSITY', 'TRAINING');

        UPDATE programs_or_grades
        SET stage_code = 'PRE_K'
        WHERE stage_code = 'EARLY_CHILDHOOD';

        ALTER TABLE programs_or_grades
            DROP CONSTRAINT IF EXISTS chk_programs_stage_code_v2;
        ALTER TABLE programs_or_grades
            ADD CONSTRAINT chk_programs_stage_code_v2
            CHECK (
                stage_code IS NULL OR stage_code IN (
                    'PRE_K', 'PRIMARY', 'PREP', 'SECONDARY', 'COLLEGE', 'POSTGRAD'
                )
            );

        ALTER TABLE programs_or_grades
            DROP CONSTRAINT IF EXISTS programs_or_grades_level_type_check;
        ALTER TABLE programs_or_grades
            ADD CONSTRAINT programs_or_grades_level_type_check
            CHECK (level_type IN ('K12_GRADE', 'COLLEGE_PROGRAM'));
        """
    )
