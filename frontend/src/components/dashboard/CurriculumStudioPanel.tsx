"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface FrameworkRow {
  id: string;
  code: string;
  framework_type: string;
  name_en: string;
  name_ar: string;
  authority_name: string | null;
  description_en: string | null;
  description_ar: string | null;
  cover_image_url: string | null;
  standards_tags: string[];
  is_default: boolean;
  curricula_count: number;
}

interface CurriculumRow {
  id: string;
  framework_id: string;
  framework_code?: string;
  framework_type?: string;
  framework_name_en?: string;
  framework_name_ar?: string;
  program_grade_id: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  subject_id: string | null;
  subject_code?: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  subject_color_hex?: string | null;
  grade_code: string;
  sector_scope: string;
  code: string;
  title_en: string;
  title_ar: string;
  overview_en: string | null;
  overview_ar: string | null;
  cover_image_url: string | null;
  standards_tags: string[];
  approval_status: string;
  units_count?: number;
  resources_count?: number;
  avg_completion_pct?: number;
}

interface UnitRow {
  id: string;
  curriculum_id: string;
  parent_unit_id: string | null;
  unit_no: number;
  sort_order: number;
  title_en: string;
  title_ar: string;
  description_en: string | null;
  description_ar: string | null;
  planned_week_start: number;
  planned_week_end: number;
  actual_completion_pct: number;
  lesson_plan_status: string;
  learning_objectives: string[];
  standards_codes: string[];
}

interface ResourceRow extends PreviewableDocument {
  curriculum_id: string;
  unit_id: string | null;
  resource_type: string;
  size_bytes: number;
  visibility: string;
  created_at?: string;
}

interface PacingRow {
  id: string;
  unit_id: string;
  section_id: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  week_number: number;
  planned_date: string | null;
  completed_date: string | null;
  status: string;
  notes: string | null;
}

interface CurriculumDetail extends CurriculumRow {
  units: UnitRow[];
  resources: ResourceRow[];
  pacing_guides: PacingRow[];
}

const FRAMEWORK_TYPES = [
  { code: "NATIONAL", en: "National", ar: "الوطني" },
  { code: "IGCSE", en: "IGCSE", ar: "كامبريدج IGCSE" },
  { code: "IB", en: "IB International", ar: "البكالوريا الدولية IB" },
  { code: "BRITISH", en: "British", ar: "البريطاني" },
  { code: "AMERICAN", en: "American", ar: "الأمريكي" },
  { code: "UNIVERSITY", en: "University", ar: "الجامعي" },
  { code: "CUSTOM", en: "Custom", ar: "مخصص" },
];

const RESOURCE_TYPES = [
  { code: "TEXTBOOK", en: "Textbook (PDF/EPUB)", ar: "كتاب مدرسي" },
  { code: "TEACHER_GUIDE", en: "Teacher Guide", ar: "دليل المعلم" },
  { code: "SYLLABUS", en: "Syllabus", ar: "توصيف المقرر" },
  { code: "SLIDES", en: "Presentation Slides", ar: "عروض تقديمية" },
  { code: "WORKSHEET", en: "Worksheet / Exercises", ar: "أوراق عمل وتدريبات" },
  { code: "AUDIO", en: "Audio Recording", ar: "ملف صوتي" },
  { code: "EXTERNAL_LINK", en: "External HTTPS Link", ar: "رابط خارجي" },
];

const CANONICAL_GRADES = [
  "PRE0", "KG1", "KG2", "G1", "G2", "G3", "G4", "G5", "G6",
  "G7", "G8", "G9", "G10", "G11", "G12", "UG1", "UG2", "UG3", "UG4", "PG-MSC", "PG-PHD",
];

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function CurriculumStudioPanel() {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [frameworks, setFrameworks] = useState<FrameworkRow[]>([]);
  const [curricula, setCurricula] = useState<CurriculumRow[]>([]);
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);

  const [selectedFwId, setSelectedFwId] = useState<string>("");
  const [gradeFilter, setGradeFilter] = useState<string>("");
  const [search, setSearch] = useState("");
  const [selectedCurId, setSelectedCurId] = useState<string>("");
  const [detail, setDetail] = useState<CurriculumDetail | null>(null);
  const [detailTab, setDetailTab] = useState<"units" | "resources" | "pacing">("units");
  const [expandedUnits, setExpandedUnits] = useState<Record<string, boolean>>({});

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  // Drawers / Modals
  const [fwModalOpen, setFwModalOpen] = useState(false);
  const [editingFw, setEditingFw] = useState<FrameworkRow | null>(null);
  const [fwCoverFile, setFwCoverFile] = useState<File | null>(null);
  const [fwForm, setFwForm] = useState({
    code: "",
    framework_type: "NATIONAL",
    name_en: "",
    name_ar: "",
    authority_name: "",
    description_en: "",
    description_ar: "",
    standards_tags_str: "",
    is_default: false,
  });

  const [curModalOpen, setCurModalOpen] = useState(false);
  const [editingCur, setEditingCur] = useState<CurriculumRow | null>(null);
  const [curCoverFile, setCurCoverFile] = useState<File | null>(null);
  const [curSyllabusFile, setCurSyllabusFile] = useState<File | null>(null);
  const [curForm, setCurForm] = useState({
    framework_id: "",
    program_grade_id: "",
    subject_id: "",
    grade_code: "G1",
    sector_scope: "BOTH",
    code: "",
    title_en: "",
    title_ar: "",
    overview_en: "",
    overview_ar: "",
    standards_tags_str: "",
  });

  const [unitModalOpen, setUnitModalOpen] = useState(false);
  const [editingUnit, setEditingUnit] = useState<UnitRow | null>(null);
  const [unitForm, setUnitForm] = useState({
    parent_unit_id: "",
    unit_no: 1,
    sort_order: 1,
    title_en: "",
    title_ar: "",
    description_en: "",
    description_ar: "",
    planned_week_start: 1,
    planned_week_end: 3,
    objectives_str: "",
    standards_str: "",
  });

  // Resource Upload & Link State
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadMeta, setUploadMeta] = useState({
    unit_id: "",
    resource_type: "TEXTBOOK",
    visibility: "STUDENT_PARENT",
    is_downloadable: true,
    title_en: "",
    title_ar: "",
  });
  const [uploadCoverFile, setUploadCoverFile] = useState<File | null>(null);
  const [linkModalOpen, setLinkModalOpen] = useState(false);
  const [linkForm, setLinkForm] = useState({
    unit_id: "",
    title_en: "",
    title_ar: "",
    external_url: "",
    visibility: "STUDENT_PARENT",
  });

  // Pacing Form
  const [pacingModalOpen, setPacingModalOpen] = useState(false);
  const [pacingForm, setPacingForm] = useState({
    unit_id: "",
    section_id: "",
    week_number: 1,
    planned_date: "",
    status: "ON_TRACK",
    notes: "",
  });

  // Preview Modal & Confirm Delete
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string; after?: () => void } | null>(null);

  const loadMaster = useCallback(async () => {
    setError(null);
    const [fwRes, curRes, progRes, subRes, secRes] = await Promise.all([
      clientApiFetch<{ frameworks?: FrameworkRow[] } | FrameworkRow[]>("/api/v1/curricula/frameworks", { locale }).catch(() => ({ frameworks: [] })),
      clientApiFetch<CurriculumRow[]>("/api/v1/curricula", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
    ]);
    const fwList = Array.isArray(fwRes) ? fwRes : Array.isArray(fwRes?.frameworks) ? fwRes.frameworks : [];
    const curList = Array.isArray(curRes) ? curRes : [];
    setFrameworks(fwList);
    setCurricula(curList);
    setPrograms(Array.isArray(progRes) ? progRes : []);
    setSubjects(Array.isArray(subRes) ? subRes : []);
    setSections(Array.isArray(secRes) ? secRes : []);

    setSelectedCurId((prev) => {
      if (prev && curList.some((c) => c.id === prev)) return prev;
      return curList[0]?.id || "";
    });
  }, [locale]);

  const loadDetail = useCallback(
    async (cid: string) => {
      if (!cid) {
        setDetail(null);
        return;
      }
      try {
        const d = await clientApiFetch<CurriculumDetail>(`/api/v1/curricula/${cid}`, { locale });
        setDetail(d);
        const exp: Record<string, boolean> = {};
        for (const u of d.units || []) {
          if (!u.parent_unit_id) exp[u.id] = true;
        }
        setExpandedUnits((prev) => ({ ...exp, ...prev }));
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Failed to load curriculum details.");
      }
    },
    [locale],
  );

  useEffect(() => {
    loadMaster();
  }, [loadMaster]);

  useEffect(() => {
    if (selectedCurId) loadDetail(selectedCurId);
    else setDetail(null);
  }, [selectedCurId, loadDetail]);

  const filteredCurricula = useMemo(() => {
    const q = search.trim().toLowerCase();
    return curricula.filter((c) => {
      if (selectedFwId && c.framework_id !== selectedFwId) return false;
      if (gradeFilter && c.grade_code !== gradeFilter) return false;
      if (
        q &&
        !(
          c.code.toLowerCase().includes(q) ||
          c.title_en.toLowerCase().includes(q) ||
          c.title_ar.toLowerCase().includes(q) ||
          (c.subject_name_en || "").toLowerCase().includes(q) ||
          (c.subject_name_ar || "").toLowerCase().includes(q)
        )
      ) {
        return false;
      }
      return true;
    });
  }, [curricula, selectedFwId, gradeFilter, search]);

  const topUnits = useMemo(
    () => (detail?.units || []).filter((u) => !u.parent_unit_id),
    [detail],
  );

  const childrenByParent = useMemo(() => {
    const map: Record<string, UnitRow[]> = {};
    for (const u of detail?.units || []) {
      if (u.parent_unit_id) {
        map[u.parent_unit_id] = [...(map[u.parent_unit_id] || []), u];
      }
    }
    return map;
  }, [detail]);

  // --- Framework CRUD ---
  function openAddFramework() {
    setEditingFw(null);
    setFwCoverFile(null);
    setModalErr(null);
    setFwForm({
      code: "",
      framework_type: "NATIONAL",
      name_en: "",
      name_ar: "",
      authority_name: "",
      description_en: "",
      description_ar: "",
      standards_tags_str: "",
      is_default: false,
    });
    setFwModalOpen(true);
  }

  function openEditFramework(fw: FrameworkRow) {
    setEditingFw(fw);
    setFwCoverFile(null);
    setModalErr(null);
    setFwForm({
      code: fw.code,
      framework_type: fw.framework_type,
      name_en: fw.name_en,
      name_ar: fw.name_ar,
      authority_name: fw.authority_name || "",
      description_en: fw.description_en || "",
      description_ar: fw.description_ar || "",
      standards_tags_str: (fw.standards_tags || []).join(", "),
      is_default: fw.is_default,
    });
    setFwModalOpen(true);
  }

  async function handleSaveFramework() {
    setBusy(true);
    setModalErr(null);
    try {
      const tags = fwForm.standards_tags_str
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      let fwId = editingFw?.id || "";
      if (editingFw) {
        await clientApiFetch(`/api/v1/curricula/frameworks/${editingFw.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            framework_type: fwForm.framework_type,
            name_en: fwForm.name_en.trim(),
            name_ar: fwForm.name_ar.trim(),
            authority_name: fwForm.authority_name.trim() || null,
            description_en: fwForm.description_en.trim() || null,
            description_ar: fwForm.description_ar.trim() || null,
            standards_tags: tags,
            is_default: fwForm.is_default,
          }),
        });
      } else {
        const created = await clientApiFetch<{ id: string }>("/api/v1/curricula/frameworks", {
          method: "POST",
          locale,
          body: JSON.stringify({
            code: fwForm.code.trim().toUpperCase(),
            framework_type: fwForm.framework_type,
            name_en: fwForm.name_en.trim(),
            name_ar: fwForm.name_ar.trim(),
            authority_name: fwForm.authority_name.trim() || null,
            description_en: fwForm.description_en.trim() || null,
            description_ar: fwForm.description_ar.trim() || null,
            standards_tags: tags,
            is_default: fwForm.is_default,
          }),
        });
        fwId = created.id;
      }
      if (fwCoverFile && fwId) {
        const fd = new FormData();
        fd.append("file", fwCoverFile);
        await clientApiFetch(`/api/v1/curricula/frameworks/${fwId}/cover`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
      setFwModalOpen(false);
      setNotice(isAr ? "تم حفظ الإطار المنهجي بنجاح." : "Curriculum framework saved.");
      await loadMaster();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save framework.");
    } finally {
      setBusy(false);
    }
  }

  // --- Curriculum CRUD ---
  function openAddCurriculum() {
    setEditingCur(null);
    setCurCoverFile(null);
    setCurSyllabusFile(null);
    setModalErr(null);
    setCurForm({
      framework_id: selectedFwId || frameworks[0]?.id || "",
      program_grade_id: String(programs[0]?.id || ""),
      subject_id: String(subjects[0]?.id || ""),
      grade_code: String(programs[0]?.code || "G1").toUpperCase(),
      sector_scope: "BOTH",
      code: "",
      title_en: "",
      title_ar: "",
      overview_en: "",
      overview_ar: "",
      standards_tags_str: "",
    });
    setCurModalOpen(true);
  }

  function openEditCurriculum(cur: CurriculumRow) {
    setEditingCur(cur);
    setCurCoverFile(null);
    setCurSyllabusFile(null);
    setModalErr(null);
    setCurForm({
      framework_id: cur.framework_id,
      program_grade_id: cur.program_grade_id || "",
      subject_id: cur.subject_id || "",
      grade_code: cur.grade_code,
      sector_scope: cur.sector_scope || "BOTH",
      code: cur.code,
      title_en: cur.title_en,
      title_ar: cur.title_ar,
      overview_en: cur.overview_en || "",
      overview_ar: cur.overview_ar || "",
      standards_tags_str: (cur.standards_tags || []).join(", "),
    });
    setCurModalOpen(true);
  }

  async function handleSaveCurriculum() {
    setBusy(true);
    setModalErr(null);
    try {
      const tags = curForm.standards_tags_str
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      let cid = editingCur?.id || "";
      if (editingCur) {
        await clientApiFetch(`/api/v1/curricula/${editingCur.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            framework_id: curForm.framework_id,
            program_grade_id: curForm.program_grade_id || null,
            subject_id: curForm.subject_id || null,
            grade_code: curForm.grade_code.trim().toUpperCase(),
            sector_scope: curForm.sector_scope,
            title_en: curForm.title_en.trim(),
            title_ar: curForm.title_ar.trim(),
            overview_en: curForm.overview_en.trim() || null,
            overview_ar: curForm.overview_ar.trim() || null,
            standards_tags: tags,
          }),
        });
      } else {
        const created = await clientApiFetch<{ id: string }>("/api/v1/curricula", {
          method: "POST",
          locale,
          body: JSON.stringify({
            framework_id: curForm.framework_id,
            program_grade_id: curForm.program_grade_id || null,
            subject_id: curForm.subject_id || null,
            grade_code: curForm.grade_code.trim().toUpperCase(),
            sector_scope: curForm.sector_scope,
            code: curForm.code.trim().toUpperCase(),
            title_en: curForm.title_en.trim(),
            title_ar: curForm.title_ar.trim(),
            overview_en: curForm.overview_en.trim() || null,
            overview_ar: curForm.overview_ar.trim() || null,
            standards_tags: tags,
          }),
        });
        cid = created.id;
      }
      if (curCoverFile && cid) {
        const fd = new FormData();
        fd.append("file", curCoverFile);
        await clientApiFetch(`/api/v1/curricula/${cid}/cover`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
      if (curSyllabusFile && cid) {
        const fd = new FormData();
        fd.append("files", curSyllabusFile);
        fd.append("resource_type", "SYLLABUS");
        fd.append("title_en", `${curForm.title_en.trim()} — Syllabus`);
        fd.append("title_ar", `${curForm.title_ar.trim()} — توصيف المنهج`);
        await clientApiFetch(`/api/v1/curricula/${cid}/resources/upload`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
      setCurModalOpen(false);
      setNotice(isAr ? "تم حفظ المنهج الدراسي بنجاح." : "Curriculum saved.");
      await loadMaster();
      if (cid) {
        setSelectedCurId(cid);
        await loadDetail(cid);
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save curriculum.");
    } finally {
      setBusy(false);
    }
  }

  // --- Unit / Chapter Tree CRUD ---
  function openAddUnit(parentId: string = "") {
    if (!detail) return;
    setEditingUnit(null);
    setModalErr(null);
    const siblings = parentId ? childrenByParent[parentId] || [] : topUnits;
    const nextNo = siblings.length + 1;
    setUnitForm({
      parent_unit_id: parentId,
      unit_no: nextNo,
      sort_order: nextNo,
      title_en: "",
      title_ar: "",
      description_en: "",
      description_ar: "",
      planned_week_start: Math.min(50, (nextNo - 1) * 2 + 1),
      planned_week_end: Math.min(52, nextNo * 2),
      objectives_str: "",
      standards_str: "",
    });
    setUnitModalOpen(true);
  }

  function openEditUnit(u: UnitRow) {
    setEditingUnit(u);
    setModalErr(null);
    setUnitForm({
      parent_unit_id: u.parent_unit_id || "",
      unit_no: u.unit_no,
      sort_order: u.sort_order || u.unit_no,
      title_en: u.title_en,
      title_ar: u.title_ar,
      description_en: u.description_en || "",
      description_ar: u.description_ar || "",
      planned_week_start: u.planned_week_start,
      planned_week_end: u.planned_week_end,
      objectives_str: (u.learning_objectives || []).join("\n"),
      standards_str: (u.standards_codes || []).join(", "),
    });
    setUnitModalOpen(true);
  }

  async function handleSaveUnit() {
    if (!detail) return;
    setBusy(true);
    setModalErr(null);
    try {
      const learning_objectives = unitForm.objectives_str
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);
      const standards_codes = unitForm.standards_str
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      if (editingUnit) {
        await clientApiFetch(`/api/v1/curricula/units/${editingUnit.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            unit_no: Number(unitForm.unit_no),
            sort_order: Number(unitForm.sort_order),
            title_en: unitForm.title_en.trim(),
            title_ar: unitForm.title_ar.trim(),
            description_en: unitForm.description_en.trim() || null,
            description_ar: unitForm.description_ar.trim() || null,
            planned_week_start: Number(unitForm.planned_week_start),
            planned_week_end: Number(unitForm.planned_week_end),
            learning_objectives,
            standards_codes,
          }),
        });
      } else {
        await clientApiFetch(`/api/v1/curricula/${detail.id}/units`, {
          method: "POST",
          locale,
          body: JSON.stringify({
            parent_unit_id: unitForm.parent_unit_id || null,
            unit_no: Number(unitForm.unit_no),
            sort_order: Number(unitForm.sort_order),
            title_en: unitForm.title_en.trim(),
            title_ar: unitForm.title_ar.trim(),
            description_en: unitForm.description_en.trim() || null,
            description_ar: unitForm.description_ar.trim() || null,
            planned_week_start: Number(unitForm.planned_week_start),
            planned_week_end: Number(unitForm.planned_week_end),
            learning_objectives,
            standards_codes,
          }),
        });
      }
      setUnitModalOpen(false);
      setNotice(isAr ? "تم حفظ الوحدة/الفصل الدراسي." : "Unit/chapter saved.");
      await loadDetail(detail.id);
      await loadMaster();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save unit.");
    } finally {
      setBusy(false);
    }
  }

  // --- Multi-File Resource Upload ---
  async function handleUploadFiles(fileList: FileList | File[]) {
    if (!detail) return;
    const arr = Array.from(fileList);
    if (arr.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      for (const f of arr) fd.append("files", f);
      fd.append("resource_type", uploadMeta.resource_type);
      fd.append("visibility", uploadMeta.visibility);
      fd.append("is_downloadable", String(uploadMeta.is_downloadable));
      if (uploadMeta.unit_id) fd.append("unit_id", uploadMeta.unit_id);
      if (uploadMeta.title_en.trim()) fd.append("title_en", uploadMeta.title_en.trim());
      if (uploadMeta.title_ar.trim()) fd.append("title_ar", uploadMeta.title_ar.trim());
      if (uploadCoverFile) fd.append("cover_image", uploadCoverFile);

      const res = await clientApiFetch<{ uploaded_count: number }>(
        `/api/v1/curricula/${detail.id}/resources/upload`,
        { method: "POST", locale, body: fd },
      );
      setUploadCoverFile(null);
      setUploadMeta((m) => ({ ...m, title_en: "", title_ar: "" }));
      setNotice(
        isAr
          ? `تم رفع ${res.uploaded_count} ملف/كتاب بنجاح.`
          : `Uploaded ${res.uploaded_count} resource file(s).`,
      );
      await loadDetail(detail.id);
      await loadMaster();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAddExternalLink() {
    if (!detail) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/curricula/${detail.id}/resources/link`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          unit_id: linkForm.unit_id || null,
          resource_type: "EXTERNAL_LINK",
          title_en: linkForm.title_en.trim(),
          title_ar: linkForm.title_ar.trim() || linkForm.title_en.trim(),
          external_url: linkForm.external_url.trim(),
          visibility: linkForm.visibility,
        }),
      });
      setLinkModalOpen(false);
      setNotice(isAr ? "تمت إضافة الرابط التعليمي." : "External resource link added.");
      await loadDetail(detail.id);
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to add link.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAddPacing() {
    if (!detail || !pacingForm.unit_id) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/curricula/pacing", {
        method: "POST",
        locale,
        body: JSON.stringify({
          curriculum_id: detail.id,
          unit_id: pacingForm.unit_id,
          section_id: pacingForm.section_id || null,
          week_number: Number(pacingForm.week_number),
          planned_date: pacingForm.planned_date || null,
          status: pacingForm.status,
          notes: pacingForm.notes.trim() || null,
        }),
      });
      setPacingModalOpen(false);
      setNotice(isAr ? "تم تسجيل خطة التوزيع الأسبوعي." : "Pacing plan entry added.");
      await loadDetail(detail.id);
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save pacing entry.");
    } finally {
      setBusy(false);
    }
  }

  async function handleExportPdf(cur: CurriculumRow) {
    setError(null);
    try {
      await downloadBulkBinary(`/api/v1/curricula/${cur.id}/export-pdf?lang=${locale}`, {
        method: "GET",
        locale,
        fallbackFilename: `curriculum_${cur.code}_${locale}.pdf`,
        openInTab: true,
      });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to export curriculum PDF.");
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      const afterFn = deleting.after;
      setDeleting(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Deleted successfully.");
      await loadMaster();
      if (afterFn) afterFn();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-5">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {terms.curriculumStudioTitle}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "إدارة الأطر المنهجية، شجرة الوحدات والفصول، مكتبة الكتب والملفات، القارئ التفاعلي، وتصدير خريطة المنهج PDF."
              : "Manage curriculum frameworks, unit/chapter trees, textbook resource libraries, inline book reader, and branded syllabus PDFs."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={openAddFramework}
            className="rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200"
          >
            {isAr ? "+ إضافة إطار منهجي" : "+ Add Framework"}
          </button>
          <button
            type="button"
            onClick={openAddCurriculum}
            className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm hover:bg-indigo-500"
          >
            {isAr ? "+ إضافة منهج دراسي" : "+ Add Curriculum"}
          </button>
        </div>
      </div>

      {/* Step 1: Framework Cards Carousel / Grid */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <button
          type="button"
          onClick={() => setSelectedFwId("")}
          className={`flex flex-col justify-between rounded-2xl border p-4 text-start transition ${
            selectedFwId === ""
              ? "border-indigo-500 bg-indigo-50/70 ring-2 ring-indigo-500/20 dark:bg-indigo-500/15"
              : "border-slate-200 bg-white hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="rounded-lg bg-slate-900 px-2 py-0.5 font-mono text-[10px] font-bold text-white dark:bg-slate-700">
              ALL
            </span>
            <span className="text-xs font-extrabold text-indigo-600">{curricula.length}</span>
          </div>
          <div className="mt-3">
            <div className="text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr ? "جميع الأطر المنهجية" : "All Frameworks"}
            </div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              {isAr ? `${frameworks.length} إطار معتمد` : `${frameworks.length} active frameworks`}
            </div>
          </div>
        </button>

        {frameworks.map((fw) => {
          const active = selectedFwId === fw.id;
          return (
            <div
              key={fw.id}
              onClick={() => setSelectedFwId(active ? "" : fw.id)}
              className={`group relative flex cursor-pointer flex-col justify-between overflow-hidden rounded-2xl border p-4 transition ${
                active
                  ? "border-indigo-500 bg-indigo-50/70 ring-2 ring-indigo-500/20 dark:bg-indigo-500/15"
                  : "border-slate-200 bg-white hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="rounded-lg bg-indigo-600/10 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                  {fw.framework_type} · {fw.code}
                </span>
                <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={() => openEditFramework(fw)}
                    className="rounded-lg border px-1.5 py-0.5 text-[10px] font-semibold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
                  >
                    {isAr ? "تعديل" : "Edit"}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setDeleting({
                        url: `/api/v1/curricula/frameworks/${fw.id}`,
                        label: isAr ? fw.name_ar : fw.name_en,
                      })
                    }
                    className="rounded-lg border border-rose-200 px-1.5 py-0.5 text-[10px] font-semibold text-rose-600 hover:bg-rose-50"
                  >
                    ✕
                  </button>
                </div>
              </div>
              <div className="mt-2.5 flex items-center gap-3">
                {fw.cover_image_url && (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={fw.cover_image_url}
                    alt={fw.name_en}
                    className="h-10 w-10 rounded-lg object-cover ring-1 ring-slate-200"
                  />
                )}
                <div className="min-w-0">
                  <div className="truncate text-sm font-extrabold text-slate-900 dark:text-white">
                    {isAr ? fw.name_ar : fw.name_en}
                  </div>
                  <div className="truncate text-[11px] text-slate-500">
                    {fw.authority_name || (isAr ? "جهة اعتماد" : "Accrediting Authority")} ·{" "}
                    <strong>{fw.curricula_count}</strong> {isAr ? "منهج" : "curricula"}
                  </div>
                </div>
              </div>
              {fw.standards_tags && fw.standards_tags.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {fw.standards_tags.slice(0, 3).map((t) => (
                    <span
                      key={t}
                      className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                    >
                      #{t}
                    </span>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Master-Detail Split Layout */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left Master Pane: Curricula List */}
        <div className="space-y-3 lg:col-span-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="flex gap-2">
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={isAr ? "بحث بالمنهج أو المادة..." : "Search curricula or subjects..."}
                className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-white/10 dark:bg-slate-950"
              />
              <select
                value={gradeFilter}
                onChange={(e) => setGradeFilter(e.target.value)}
                className="w-24 rounded-xl border border-slate-200 px-2 py-2 font-mono text-xs dark:border-white/10 dark:bg-slate-950"
              >
                <option value="">{terms.allPrograms}</option>
                {CANONICAL_GRADES.map((g) => (
                  <option key={g} value={g}>
                    {g}
                  </option>
                ))}
              </select>
            </div>

            <div className="mt-3 max-h-[600px] space-y-2 overflow-y-auto">
              {filteredCurricula.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد مناهج مطابقة"
                  titleEn="No curricula found"
                  ctaLabelAr="إضافة منهج جديد"
                  ctaLabelEn="Create Curriculum"
                  onAdd={openAddCurriculum}
                />
              ) : (
                filteredCurricula.map((cur) => {
                  const selected = cur.id === selectedCurId;
                  return (
                    <div
                      key={cur.id}
                      onClick={() => setSelectedCurId(cur.id)}
                      className={`cursor-pointer rounded-xl border p-3 transition ${
                        selected
                          ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-500/15"
                          : "border-slate-200 hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800/60"
                      }`}
                    >
                      <div className="flex items-start gap-2.5">
                        {cur.cover_image_url ? (
                          /* eslint-disable-next-line @next/next/no-img-element */
                          <img
                            src={cur.cover_image_url}
                            alt={cur.title_en}
                            className="h-12 w-10 shrink-0 rounded-lg object-cover ring-1 ring-slate-200"
                          />
                        ) : (
                          <div
                            className="flex h-12 w-10 shrink-0 items-center justify-center rounded-lg text-sm font-bold text-white"
                            style={{ backgroundColor: cur.subject_color_hex || "#4F46E5" }}
                          >
                            {cur.grade_code}
                          </div>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-1">
                            <span className="font-mono text-[10px] font-bold text-indigo-600 dark:text-indigo-300">
                              {cur.code} · {cur.grade_code}
                            </span>
                            <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                              {cur.approval_status}
                            </span>
                          </div>
                          <div className="mt-0.5 truncate text-xs font-extrabold text-slate-900 dark:text-white">
                            {isAr ? cur.title_ar : cur.title_en}
                          </div>
                          <div className="mt-1 flex items-center gap-2 text-[10px] text-slate-500">
                            <span>{isAr ? `${cur.units_count ?? 0} وحدة` : `${cur.units_count ?? 0} units`}</span>
                            <span>·</span>
                            <span>{isAr ? `${cur.resources_count ?? 0} كتاب/ملف` : `${cur.resources_count ?? 0} files`}</span>
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>

        {/* Right Detail Pane: Units Tree, Resource Library & Pacing */}
        <div className="space-y-4 lg:col-span-8">
          {!detail ? (
            <div className="flex min-h-[320px] items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
              {terms.curriculumEmptyHint}
            </div>
          ) : (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-white/10 dark:bg-slate-900">
              {/* Curriculum Detail Header */}
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4 dark:border-white/10">
                <div className="flex items-start gap-3">
                  {detail.cover_image_url && (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img
                      src={detail.cover_image_url}
                      alt={detail.title_en}
                      className="h-16 w-12 rounded-xl object-cover shadow-sm ring-1 ring-slate-200"
                    />
                  )}
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-lg bg-indigo-600 px-2 py-0.5 font-mono text-[11px] font-bold text-white">
                        {detail.code}
                      </span>
                      <span className="rounded-lg bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                        {isAr ? detail.framework_name_ar : detail.framework_name_en}
                      </span>
                      <span className="rounded-lg bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-700">
                        {detail.grade_code}
                      </span>
                    </div>
                    <h3 className="mt-1.5 text-base font-extrabold text-slate-900 dark:text-white">
                      {isAr ? detail.title_ar : detail.title_en}
                    </h3>
                    {(detail.overview_ar || detail.overview_en) && (
                      <p className="mt-1 max-w-2xl text-xs text-slate-500 dark:text-slate-400">
                        {isAr ? detail.overview_ar || detail.overview_en : detail.overview_en || detail.overview_ar}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <button
                    type="button"
                    onClick={() => handleExportPdf(detail)}
                    className="rounded-xl bg-emerald-600 px-3 py-1.5 font-bold text-white hover:bg-emerald-500"
                  >
                    🖨️ {isAr ? "تصدير خريطة المنهج PDF" : "Export Syllabus PDF"}
                  </button>
                  <button
                    type="button"
                    onClick={() => openEditCurriculum(detail)}
                    className="rounded-xl border px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800"
                  >
                    {isAr ? "تعديل" : "Edit"}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setDeleting({
                        url: `/api/v1/curricula/${detail.id}`,
                        label: isAr ? detail.title_ar : detail.title_en,
                        after: () => setSelectedCurId(""),
                      })
                    }
                    className="rounded-xl border border-rose-200 px-3 py-1.5 font-semibold text-rose-600 hover:bg-rose-50"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              </div>

              {/* Detail Sub-Tabs */}
              <div className="mt-4 flex flex-wrap gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
                {(
                  [
                    ["units", `Units & Chapters (${detail.units.length})`, `شجرة الوحدات والفصول (${detail.units.length})`],
                    ["resources", `Textbooks & Resources (${detail.resources.length})`, `الكتب والمصادر (${detail.resources.length})`],
                    ["pacing", `Pacing Plans (${detail.pacing_guides.length})`, `خطة التوزيع الأسبوعي (${detail.pacing_guides.length})`],
                  ] as const
                ).map(([id, en, ar]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setDetailTab(id)}
                    className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                      detailTab === id
                        ? "bg-indigo-600 text-white shadow-sm"
                        : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
                    }`}
                  >
                    {isAr ? ar : en}
                  </button>
                ))}
              </div>

              {/* TAB 1: Expandable Units / Chapters Tree */}
              {detailTab === "units" && (
                <div className="mt-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "هيكل الوحدات والدروس والأهداف التعليمية" : "Hierarchical Units, Chapters & Learning Objectives"}
                    </span>
                    <button
                      type="button"
                      onClick={() => openAddUnit("")}
                      className="rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-500"
                    >
                      {isAr ? "+ إضافة وحدة رئيسية" : "+ Add Unit"}
                    </button>
                  </div>

                  {topUnits.length === 0 ? (
                    <CrudEmptyState
                      isAr={isAr}
                      titleAr="لا توجد وحدات مضافة لهذا المنهج بعد"
                      titleEn="No units added to this curriculum yet"
                      ctaLabelAr="إضافة أول وحدة"
                      ctaLabelEn="Add First Unit"
                      onAdd={() => openAddUnit("")}
                    />
                  ) : (
                    <div className="space-y-2.5">
                      {topUnits.map((u) => {
                        const subChapters = childrenByParent[u.id] || [];
                        const isOpen = expandedUnits[u.id] !== false;
                        return (
                          <div
                            key={u.id}
                            className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5 dark:border-white/10 dark:bg-slate-800/40"
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div className="flex items-start gap-2">
                                <button
                                  type="button"
                                  onClick={() => setExpandedUnits((e) => ({ ...e, [u.id]: !isOpen }))}
                                  className="mt-0.5 flex h-6 w-6 items-center justify-center rounded-lg border bg-white text-[10px] font-bold dark:border-white/10 dark:bg-slate-900"
                                >
                                  {isOpen ? "▾" : "▸"}
                                </button>
                                <div>
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="rounded bg-indigo-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                                      U{u.unit_no}
                                    </span>
                                    <span className="text-xs font-extrabold text-slate-900 dark:text-white">
                                      {isAr ? u.title_ar : u.title_en}
                                    </span>
                                    <span className="rounded-full bg-blue-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-blue-700 dark:bg-blue-500/20 dark:text-blue-200">
                                      W{u.planned_week_start}–W{u.planned_week_end}
                                    </span>
                                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                                      {u.lesson_plan_status}
                                    </span>
                                  </div>
                                  {u.standards_codes.length > 0 && (
                                    <div className="mt-1.5 flex flex-wrap gap-1">
                                      {u.standards_codes.map((sc) => (
                                        <span key={sc} className="rounded bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-800">
                                          {sc}
                                        </span>
                                      ))}
                                    </div>
                                  )}
                                  {u.learning_objectives.length > 0 && (
                                    <ul className="mt-1.5 list-disc space-y-0.5 ps-4 text-[11px] text-slate-600 dark:text-slate-300">
                                      {u.learning_objectives.map((obj, idx) => (
                                        <li key={idx}>{obj}</li>
                                      ))}
                                    </ul>
                                  )}
                                </div>
                              </div>

                              <div className="flex flex-wrap items-center gap-1 text-[11px]">
                                <button
                                  type="button"
                                  onClick={() => openAddUnit(u.id)}
                                  className="rounded-lg border border-indigo-200 bg-white px-2 py-1 font-semibold text-indigo-700 hover:bg-indigo-50"
                                >
                                  {isAr ? "+ فصل فرعي" : "+ Chapter"}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => openEditUnit(u)}
                                  className="rounded-lg border bg-white px-2 py-1 font-semibold hover:bg-slate-100 dark:border-white/10 dark:bg-slate-900"
                                >
                                  {isAr ? "تعديل" : "Edit"}
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDeleting({
                                      url: `/api/v1/curricula/units/${u.id}`,
                                      label: isAr ? u.title_ar : u.title_en,
                                      after: () => void loadDetail(detail.id),
                                    })
                                  }
                                  className="rounded-lg border border-rose-200 bg-white px-2 py-1 font-semibold text-rose-600 hover:bg-rose-50"
                                >
                                  ✕
                                </button>
                              </div>
                            </div>

                            {/* Nested Chapters */}
                            {isOpen && subChapters.length > 0 && (
                              <div className="mt-3 space-y-2 border-s-2 border-indigo-200 ps-4 dark:border-indigo-500/30">
                                {subChapters.map((ch) => (
                                  <div
                                    key={ch.id}
                                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white p-2.5 text-xs dark:border-white/10 dark:bg-slate-900"
                                  >
                                    <div>
                                      <span className="font-mono text-[10px] font-bold text-slate-400">
                                        {u.unit_no}.{ch.unit_no}
                                      </span>{" "}
                                      <span className="font-bold text-slate-800 dark:text-slate-100">
                                        {isAr ? ch.title_ar : ch.title_en}
                                      </span>
                                      <span className="ms-2 font-mono text-[10px] text-blue-600">
                                        W{ch.planned_week_start}–W{ch.planned_week_end}
                                      </span>
                                    </div>
                                    <div className="flex gap-1">
                                      <button
                                        type="button"
                                        onClick={() => openEditUnit(ch)}
                                        className="rounded border px-2 py-0.5 text-[10px] font-semibold"
                                      >
                                        {isAr ? "تعديل" : "Edit"}
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() =>
                                          setDeleting({
                                            url: `/api/v1/curricula/units/${ch.id}`,
                                            label: isAr ? ch.title_ar : ch.title_en,
                                            after: () => void loadDetail(detail.id),
                                          })
                                        }
                                        className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-semibold text-rose-600"
                                      >
                                        ✕
                                      </button>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: Resource Library with Drag-and-Drop Multi-File Upload & Book Preview */}
              {detailTab === "resources" && (
                <div className="mt-4 space-y-4">
                  {/* Upload Metadata Bar + Drag-and-Drop Zone */}
                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-800/40">
                    <div className="grid gap-2.5 text-xs sm:grid-cols-2 lg:grid-cols-4">
                      <select
                        value={uploadMeta.resource_type}
                        onChange={(e) => setUploadMeta({ ...uploadMeta, resource_type: e.target.value })}
                        className="rounded-lg border bg-white px-2.5 py-2 dark:border-white/10 dark:bg-slate-900"
                      >
                        {RESOURCE_TYPES.filter((r) => r.code !== "EXTERNAL_LINK").map((r) => (
                          <option key={r.code} value={r.code}>
                            {isAr ? r.ar : r.en}
                          </option>
                        ))}
                      </select>
                      <select
                        value={uploadMeta.unit_id}
                        onChange={(e) => setUploadMeta({ ...uploadMeta, unit_id: e.target.value })}
                        className="rounded-lg border bg-white px-2.5 py-2 dark:border-white/10 dark:bg-slate-900"
                      >
                        <option value="">{isAr ? "على مستوى المنهج بالكامل" : "Whole Curriculum"}</option>
                        {detail.units.map((u) => (
                          <option key={u.id} value={u.id}>
                            U{u.unit_no} — {isAr ? u.title_ar : u.title_en}
                          </option>
                        ))}
                      </select>
                      <select
                        value={uploadMeta.visibility}
                        onChange={(e) => setUploadMeta({ ...uploadMeta, visibility: e.target.value })}
                        className="rounded-lg border bg-white px-2.5 py-2 dark:border-white/10 dark:bg-slate-900"
                      >
                        <option value="STUDENT_PARENT">{isAr ? "الطلاب وأولياء الأمور" : "Students & Parents"}</option>
                        <option value="TEACHER_ONLY">{isAr ? "المعلمون فقط" : "Teachers Only"}</option>
                        <option value="ADMIN_ONLY">{isAr ? "الإدارة فقط" : "Admin Only"}</option>
                      </select>
                      <label className="flex items-center gap-2 rounded-lg border bg-white px-2.5 py-2 font-semibold dark:border-white/10 dark:bg-slate-900">
                        <input
                          type="checkbox"
                          checked={uploadMeta.is_downloadable}
                          onChange={(e) => setUploadMeta({ ...uploadMeta, is_downloadable: e.target.checked })}
                        />
                        <span>{isAr ? "السماح بالتحميل" : "Allow Download"}</span>
                      </label>
                    </div>

                    <div
                      onDragOver={(e) => {
                        e.preventDefault();
                        setDragOver(true);
                      }}
                      onDragLeave={() => setDragOver(false)}
                      onDrop={(e) => {
                        e.preventDefault();
                        setDragOver(false);
                        if (e.dataTransfer.files?.length) void handleUploadFiles(e.dataTransfer.files);
                      }}
                      className={`mt-3 flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-5 text-center transition ${
                        dragOver
                          ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-500/20"
                          : "border-slate-300 bg-white dark:border-white/15 dark:bg-slate-900"
                      }`}
                    >
                      <div className="text-2xl">📚</div>
                      <div className="mt-1 text-xs font-bold text-slate-800 dark:text-slate-100">
                        {isAr
                          ? `اسحب وأفلت ${terms.textbooksLabel} والملفات هنا (PDF, DOCX, PPTX, EPUB, JPG/PNG, MP3)`
                          : "Drag & drop textbooks or resources here (PDF, DOCX, PPTX, EPUB, JPG/PNG, MP3)"}
                      </div>
                      <div className="mt-2.5 flex flex-wrap items-center justify-center gap-2">
                        <input
                          ref={fileInputRef}
                          type="file"
                          multiple
                          accept=".pdf,.docx,.pptx,.epub,.jpg,.jpeg,.png,.webp,.mp3,.wav,.m4a"
                          className="hidden"
                          onChange={(e) => {
                            if (e.target.files?.length) void handleUploadFiles(e.target.files);
                            e.target.value = "";
                          }}
                        />
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => fileInputRef.current?.click()}
                          className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-500 disabled:opacity-50"
                        >
                          {busy ? (isAr ? "جارٍ الرفع..." : "Uploading...") : isAr ? "اختيار ملفات متعددة" : "Choose Files"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setModalErr(null);
                            setLinkForm({ unit_id: "", title_en: "", title_ar: "", external_url: "https://", visibility: "STUDENT_PARENT" });
                            setLinkModalOpen(true);
                          }}
                          className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
                        >
                          {isAr ? "+ إضافة رابط خارجي" : "+ Add External Link"}
                        </button>
                      </div>
                    </div>
                  </div>

                  {/* Resource Cards Grid */}
                  {detail.resources.length === 0 ? (
                    <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                      {isAr ? "لا توجد كتب أو ملفات مرفوعة لهذا المنهج بعد." : "No textbooks or files uploaded yet."}
                    </div>
                  ) : (
                    <div className="grid gap-3 sm:grid-cols-2">
                      {detail.resources.map((res) => (
                        <div
                          key={res.id}
                          className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900"
                        >
                          <div className="flex items-start gap-3">
                            {res.cover_image_url ? (
                              /* eslint-disable-next-line @next/next/no-img-element */
                              <img
                                src={res.cover_image_url}
                                alt={res.title_en}
                                className="h-14 w-11 shrink-0 rounded-lg object-cover ring-1 ring-slate-200"
                              />
                            ) : (
                              <div className="flex h-14 w-11 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-xl dark:bg-indigo-500/15">
                                {res.mime_type === "application/pdf" ? "📖" : res.external_url ? "🌐" : "📄"}
                              </div>
                            )}
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                                  {res.resource_type}
                                </span>
                                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                  {res.visibility}
                                </span>
                                {!res.is_downloadable && (
                                  <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700">
                                    {isAr ? "قراءة فقط" : "Read-Only"}
                                  </span>
                                )}
                              </div>
                              <div className="mt-1 truncate text-xs font-extrabold text-slate-900 dark:text-white">
                                {isAr ? res.title_ar : res.title_en}
                              </div>
                              <div className="mt-0.5 text-[10px] text-slate-500">
                                {formatBytes(res.size_bytes)}
                                {res.page_count ? ` · ${res.page_count} ${isAr ? "صفحة" : "pages"}` : ""}
                              </div>
                            </div>
                          </div>

                          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-xs dark:border-white/10">
                            <button
                              type="button"
                              onClick={() => setPreviewDoc(res)}
                              className="rounded-lg bg-indigo-600 px-3 py-1 font-bold text-white hover:bg-indigo-500"
                            >
                              👁️ {isAr ? "قراءة ومعاينة" : "Read / Preview"}
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setDeleting({
                                  url: `/api/v1/curricula/resources/${res.id}`,
                                  label: isAr ? res.title_ar : res.title_en,
                                  after: () => void loadDetail(detail.id),
                                })
                              }
                              className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-600 hover:bg-rose-50"
                            >
                              {isAr ? "حذف" : "Delete"}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 3: Weekly Pacing Plans */}
              {detailTab === "pacing" && (
                <div className="mt-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "متابعة التوزيع الأسبوعي للوحدات" : "Weekly Pacing Tracker"}
                    </span>
                    <button
                      type="button"
                      disabled={detail.units.length === 0}
                      onClick={() => {
                        setModalErr(null);
                        setPacingForm({
                          unit_id: detail.units[0]?.id || "",
                          section_id: String(sections[0]?.id || ""),
                          week_number: 1,
                          planned_date: "",
                          status: "ON_TRACK",
                          notes: "",
                        });
                        setPacingModalOpen(true);
                      }}
                      className="rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-500 disabled:opacity-40"
                    >
                      {isAr ? "+ إضافة خطة أسبوعية" : "+ Add Pacing Entry"}
                    </button>
                  </div>
                  {detail.pacing_guides.length === 0 ? (
                    <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                      {isAr ? "لم يتم تسجيل خطط توزيع أسبوعية بعد." : "No pacing entries recorded yet."}
                    </div>
                  ) : (
                    <div className="divide-y rounded-xl border text-xs dark:divide-white/10 dark:border-white/10">
                      {detail.pacing_guides.map((p) => {
                        const unit = detail.units.find((u) => u.id === p.unit_id);
                        return (
                          <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                            <div>
                              <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700">
                                W{p.week_number}
                              </span>
                              <span className="ms-2 font-bold">
                                {unit ? (isAr ? unit.title_ar : unit.title_en) : p.unit_id.slice(0, 8)}
                              </span>
                              {p.section_name_en && (
                                <span className="ms-2 text-slate-500">
                                  ({isAr ? p.section_name_ar : p.section_name_en})
                                </span>
                              )}
                              {p.notes && <div className="mt-0.5 text-[11px] text-slate-500">{p.notes}</div>}
                            </div>
                            <div className="flex items-center gap-2">
                              <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                                {p.status}
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  setDeleting({
                                    url: `/api/v1/curricula/pacing/${p.id}`,
                                    label: `Week ${p.week_number}`,
                                    after: () => void loadDetail(detail.id),
                                  })
                                }
                                className="text-rose-600 hover:underline"
                              >
                                {isAr ? "حذف" : "Delete"}
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Add/Edit Framework Drawer Modal */}
      <CrudModal
        open={fwModalOpen}
        isAr={isAr}
        title={editingFw ? (isAr ? "تعديل الإطار المنهجي" : "Edit Curriculum Framework") : isAr ? "إضافة إطار منهجي جديد" : "Add Curriculum Framework"}
        onClose={() => setFwModalOpen(false)}
        onSubmit={handleSaveFramework}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            disabled={Boolean(editingFw)}
            value={fwForm.code}
            onChange={(e) => setFwForm({ ...fwForm, code: e.target.value.toUpperCase() })}
            placeholder="IGCSE-2026"
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <select
            value={fwForm.framework_type}
            onChange={(e) => setFwForm({ ...fwForm, framework_type: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            {FRAMEWORK_TYPES.map((ft) => (
              <option key={ft.code} value={ft.code}>
                {isAr ? `${ft.ar} (${ft.code})` : `${ft.en} (${ft.code})`}
              </option>
            ))}
          </select>
          <input
            required
            value={fwForm.name_en}
            onChange={(e) => setFwForm({ ...fwForm, name_en: e.target.value })}
            placeholder="Framework Name (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={fwForm.name_ar}
            onChange={(e) => setFwForm({ ...fwForm, name_ar: e.target.value })}
            placeholder="اسم الإطار المنهجي (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            value={fwForm.authority_name}
            onChange={(e) => setFwForm({ ...fwForm, authority_name: e.target.value })}
            placeholder={isAr ? "الجهة المانحة / الوزارة (مثل Cambridge)" : "Accrediting Authority (e.g. Cambridge)"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <input
            value={fwForm.standards_tags_str}
            onChange={(e) => setFwForm({ ...fwForm, standards_tags_str: e.target.value })}
            placeholder={
              terms.type === "COLLEGE_UNIVERSITY"
                ? isAr
                  ? "وسوم المعايير مفصولة بفاصلة: ABET, AACSB, MOHE"
                  : "Standards tags (comma-separated): ABET, AACSB, MOHE"
                : terms.type === "TRAINING_INSTITUTE"
                  ? isAr
                    ? "وسوم المعايير مفصولة بفاصلة: TVET, CEFR, ISO"
                    : "Standards tags (comma-separated): TVET, CEFR, ISO"
                  : isAr
                    ? "وسوم المعايير مفصولة بفاصلة: STEM, CCSS, MOE"
                    : "Standards tags (comma-separated): STEM, CCSS, MOE"
            }
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <textarea
            rows={2}
            value={fwForm.description_en}
            onChange={(e) => setFwForm({ ...fwForm, description_en: e.target.value })}
            placeholder="Description (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <textarea
            rows={2}
            dir="rtl"
            value={fwForm.description_ar}
            onChange={(e) => setFwForm({ ...fwForm, description_ar: e.target.value })}
            placeholder="الوصف (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <div className="sm:col-span-2">
            <label className="block font-semibold text-slate-600">
              {isAr ? "صورة الغلاف (JPG/PNG)" : "Cover Image (JPG/PNG)"}
            </label>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={(e) => setFwCoverFile(e.target.files?.[0] || null)}
              className="mt-1 w-full text-xs"
            />
          </div>
          <label className="flex items-center gap-2 sm:col-span-2">
            <input
              type="checkbox"
              checked={fwForm.is_default}
              onChange={(e) => setFwForm({ ...fwForm, is_default: e.target.checked })}
            />
            <span>{isAr ? "تعيين كإطار منهجي افتراضي للمؤسسة" : "Set as default framework"}</span>
          </label>
        </div>
      </CrudModal>

      {/* Add/Edit Curriculum Drawer Modal */}
      <CrudModal
        open={curModalOpen}
        isAr={isAr}
        title={editingCur ? (isAr ? "تعديل المنهج الدراسي" : "Edit Curriculum") : isAr ? "إضافة منهج دراسي جديد" : "Add Curriculum"}
        onClose={() => setCurModalOpen(false)}
        onSubmit={handleSaveCurriculum}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={curForm.framework_id}
            onChange={(e) => setCurForm({ ...curForm, framework_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر الإطار المنهجي..." : "Select Framework..."}</option>
            {frameworks.map((f) => (
              <option key={f.id} value={f.id}>
                {f.code} — {isAr ? f.name_ar : f.name_en}
              </option>
            ))}
          </select>
          <input
            required
            disabled={Boolean(editingCur)}
            value={curForm.code}
            onChange={(e) => setCurForm({ ...curForm, code: e.target.value.toUpperCase() })}
            placeholder="CUR-MATH-G5"
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <select
            required
            value={curForm.grade_code}
            onChange={(e) => setCurForm({ ...curForm, grade_code: e.target.value })}
            className="rounded-lg border px-3 py-2 font-mono"
          >
            {CANONICAL_GRADES.map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
          <select
            value={curForm.program_grade_id}
            onChange={(e) => setCurForm({ ...curForm, program_grade_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? `ربط بـ${terms.programSingular} (اختياري)` : `Link ${terms.programSingular} (optional)`}</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>
                {String(p.code)} — {String(isAr ? p.name_ar : p.name_en)}
              </option>
            ))}
          </select>
          <select
            value={curForm.subject_id}
            onChange={(e) => setCurForm({ ...curForm, subject_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? `ربط بـ${terms.subjectSingular} (اختياري)` : `Link ${terms.subjectSingular} (optional)`}</option>
            {subjects.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>
                {String(s.code)} — {String(isAr ? s.name_ar : s.name_en)}
              </option>
            ))}
          </select>
          <input
            required
            value={curForm.title_en}
            onChange={(e) => setCurForm({ ...curForm, title_en: e.target.value })}
            placeholder="Curriculum Title (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={curForm.title_ar}
            onChange={(e) => setCurForm({ ...curForm, title_ar: e.target.value })}
            placeholder="عنوان المنهج (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <textarea
            rows={2}
            value={curForm.overview_en}
            onChange={(e) => setCurForm({ ...curForm, overview_en: e.target.value })}
            placeholder="Overview (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <textarea
            rows={2}
            dir="rtl"
            value={curForm.overview_ar}
            onChange={(e) => setCurForm({ ...curForm, overview_ar: e.target.value })}
            placeholder="نبذة عن المنهج (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            value={curForm.standards_tags_str}
            onChange={(e) => setCurForm({ ...curForm, standards_tags_str: e.target.value })}
            placeholder={isAr ? "وسوم المعايير: MATH-5, PROBLEM-SOLVING" : "Standards tags: MATH-5, PROBLEM-SOLVING"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <div>
            <label className="block font-semibold text-slate-600">{isAr ? "غلاف المنهج (JPG/PNG)" : "Cover Image (JPG/PNG)"}</label>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={(e) => setCurCoverFile(e.target.files?.[0] || null)}
              className="mt-1 w-full text-xs"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-600">{isAr ? "ملف التوصيف PDF (اختياري)" : "Syllabus PDF (optional)"}</label>
            <input
              type="file"
              accept=".pdf,.docx"
              onChange={(e) => setCurSyllabusFile(e.target.files?.[0] || null)}
              className="mt-1 w-full text-xs"
            />
          </div>
        </div>
      </CrudModal>

      {/* Add/Edit Unit or Chapter Modal */}
      <CrudModal
        open={unitModalOpen}
        isAr={isAr}
        title={
          editingUnit
            ? isAr
              ? "تعديل الوحدة / الفصل"
              : "Edit Unit / Chapter"
            : unitForm.parent_unit_id
              ? isAr
                ? "إضافة فصل فرعي"
                : "Add Sub-Chapter"
              : isAr
                ? "إضافة وحدة دراسية"
                : "Add Curriculum Unit"
        }
        onClose={() => setUnitModalOpen(false)}
        onSubmit={handleSaveUnit}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            type="number"
            min={1}
            value={unitForm.unit_no}
            onChange={(e) => setUnitForm({ ...unitForm, unit_no: Number(e.target.value) })}
            placeholder="Unit No"
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={1}
            value={unitForm.sort_order}
            onChange={(e) => setUnitForm({ ...unitForm, sort_order: Number(e.target.value) })}
            placeholder="Sort Order"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            value={unitForm.title_en}
            onChange={(e) => setUnitForm({ ...unitForm, title_en: e.target.value })}
            placeholder="Unit / Chapter Title (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={unitForm.title_ar}
            onChange={(e) => setUnitForm({ ...unitForm, title_ar: e.target.value })}
            placeholder="عنوان الوحدة / الفصل (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            type="number"
            min={1}
            max={52}
            value={unitForm.planned_week_start}
            onChange={(e) => setUnitForm({ ...unitForm, planned_week_start: Number(e.target.value) })}
            placeholder="Week Start"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            type="number"
            min={1}
            max={52}
            value={unitForm.planned_week_end}
            onChange={(e) => setUnitForm({ ...unitForm, planned_week_end: Number(e.target.value) })}
            placeholder="Week End"
            className="rounded-lg border px-3 py-2"
          />
          <input
            value={unitForm.standards_str}
            onChange={(e) => setUnitForm({ ...unitForm, standards_str: e.target.value })}
            placeholder={isAr ? "رموز المعايير مفصولة بفاصلة: STD-1.1, STD-1.2" : "Standards codes: STD-1.1, STD-1.2"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <textarea
            rows={3}
            value={unitForm.objectives_str}
            onChange={(e) => setUnitForm({ ...unitForm, objectives_str: e.target.value })}
            placeholder={isAr ? "أهداف التعلم (هدف واحد في كل سطر)" : "Learning objectives (one per line)"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* External Link Modal */}
      <CrudModal
        open={linkModalOpen}
        isAr={isAr}
        title={isAr ? "إضافة رابط تعليمي خارجي" : "Add External Resource Link"}
        onClose={() => setLinkModalOpen(false)}
        onSubmit={handleAddExternalLink}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            value={linkForm.title_en}
            onChange={(e) => setLinkForm({ ...linkForm, title_en: e.target.value })}
            placeholder="Title (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            dir="rtl"
            value={linkForm.title_ar}
            onChange={(e) => setLinkForm({ ...linkForm, title_ar: e.target.value })}
            placeholder="العنوان (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            type="url"
            value={linkForm.external_url}
            onChange={(e) => setLinkForm({ ...linkForm, external_url: e.target.value })}
            placeholder="https://..."
            className="rounded-lg border px-3 py-2 font-mono sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* Pacing Modal */}
      <CrudModal
        open={pacingModalOpen}
        isAr={isAr}
        title={isAr ? "إضافة خطة توزيع أسبوعي" : "Add Pacing Plan Entry"}
        onClose={() => setPacingModalOpen(false)}
        onSubmit={handleAddPacing}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={pacingForm.unit_id}
            onChange={(e) => setPacingForm({ ...pacingForm, unit_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            {(detail?.units || []).map((u) => (
              <option key={u.id} value={u.id}>
                U{u.unit_no} — {isAr ? u.title_ar : u.title_en}
              </option>
            ))}
          </select>
          <input
            required
            type="number"
            min={1}
            max={52}
            value={pacingForm.week_number}
            onChange={(e) => setPacingForm({ ...pacingForm, week_number: Number(e.target.value) })}
            placeholder="Week #"
            className="rounded-lg border px-3 py-2"
          />
          <select
            value={pacingForm.status}
            onChange={(e) => setPacingForm({ ...pacingForm, status: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="ON_TRACK">ON_TRACK</option>
            <option value="AHEAD">AHEAD</option>
            <option value="DELAYED">DELAYED</option>
            <option value="COMPLETED">COMPLETED</option>
          </select>
          <input
            type="date"
            value={pacingForm.planned_date}
            onChange={(e) => setPacingForm({ ...pacingForm, planned_date: e.target.value })}
            className="rounded-lg border px-3 py-2"
          />
          <select
            value={pacingForm.section_id}
            onChange={(e) => setPacingForm({ ...pacingForm, section_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{terms.allSections}</option>
            {sections.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>
                {String(isAr ? s.name_ar : s.name_en)}
              </option>
            ))}
          </select>
          <textarea
            rows={2}
            value={pacingForm.notes}
            onChange={(e) => setPacingForm({ ...pacingForm, notes: e.target.value })}
            placeholder={isAr ? "ملاحظات التوزيع الأسبوعي" : "Pacing notes"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* Interactive Book & Document Preview Modal */}
      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        allowDownloadOverride
        onClose={() => setPreviewDoc(null)}
      />

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
