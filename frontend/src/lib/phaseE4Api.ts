import { clientApiFetch } from "@/lib/api";

export interface PublicApplicationStatusPayload {
  reference_no: string;
  tracking_token: string;
  status: string;
  application_type?: "UNIVERSITY" | "SCHOOL_INSTITUTE";
  institution_type?: string;
  campus_code?: string;
  campus_name_ar?: string | null;
  campus_name_en?: string | null;
  grade_code?: string;
  grade_label?: string | null;
  grade_label_ar?: string | null;
  faculty_name_ar?: string | null;
  faculty_name_en?: string | null;
  specialization_name_ar?: string | null;
  specialization_name_en?: string | null;
  degree_level?: string | null;
  academic_year_label?: string | null;
  eligibility_passed?: boolean;
  issued_academic_no?: string | null;
  reviewer_notes?: string | null;
  sector: "PRIVATE" | "PUBLIC" | "NON_PROFIT";
  waitlist_position?: number | null;
  interview_scheduled_at?: string | null;
  seat_deposit_status?: string;
  submitted_at?: string;
  updated_at?: string;
}

export async function getPublicApplicationStatusApi(token: string) {
  return clientApiFetch<PublicApplicationStatusPayload>(
    `/api/v1/sis/admissions/status/${encodeURIComponent(token)}`,
  );
}

export async function listLibraryCollectionsApi(scope?: string) {
  const qs = scope ? `?scope_type=${encodeURIComponent(scope)}` : "";
  return clientApiFetch<{ items: Array<Record<string, unknown>> }>(`/api/v1/library/collections${qs}`);
}

export async function postLibraryFineToGlApi(payload: {
  loan_id: string;
  student_id: string;
  amount_yer: number;
  reason?: string;
}) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/library/fines/post-to-gl", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function assignTeacherSubstitutionApi(payload: {
  day_code: string;
  period_no: number;
  section_code: string;
  subject_code: string;
  absent_teacher_id: string;
  substitute_teacher_id: string;
  leave_request_id?: string;
}) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/campus-life/substitutions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function createCounselingCaseApi(payload: {
  student_id: string;
  campus_code: string;
  category: "IEP_ACCOMMODATION" | "BEHAVIORAL_SUPPORT" | "SAFEGUARDING";
  summary_ar: string;
  summary_en: string;
  iep_extra_exam_minutes?: number;
}) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/campus-life/counseling/cases", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function canteenPosCheckoutApi(payload: {
  student_id: string;
  badge_qr_code: string;
  item_sku: string;
  amount_yer: number;
  allergens: string[];
}) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/campus-life/canteen/pos/checkout", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
