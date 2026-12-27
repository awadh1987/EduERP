"""Phase E5 Backend Tests — Dual-Engine Gemini & Ollama AI Copilot Suite.

Covers:
  1. Single-head Alembic tenant migration 0011_ai_copilot_suite & immutability/audit triggers
  2. Internal-only Ollama service profile in deploy/docker-compose.edge.yml (no 0.0.0.0 bind)
  3. Dual-engine provider routing (CLOUD_GEMINI, SELF_HOSTED_OLLAMA, EDGE_OLLAMA_ONLY, HYBRID_FALLBACK)
     including PUBLIC/Edge zero-external-egress enforcement
  4. Mandatory pre-egress PII redaction before Gemini calls (national IDs, phones, IBAN/bank accounts, guardian PII)
  5. OllamaAdapter HTTP /api/chat and /api/embed with optional proxy auth headers + SSRF guard
  6. Circuit breaker opening & per-tenant daily request/token quota enforcement
  7. Cross-tenant RAG isolation, campus ABAC filtering, and RBAC 403 denial
  8. Blocking direct LLM SQL execution & blocking unapproved financial/grade/enrollment mutations (Maker-Checker)
  9. Per-module AI assistants (Bloom's questions, proctoring triage, Socratic tutor, OCR Maker-Checker, Early Warning, NL filters)
"""
from __future__ import annotations

import ast
import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.ai.privacy_and_guardrails import (  # noqa: E402
    AutonomousMutationBlockedError,
    DirectSQLBlockedError,
    compute_prompt_sha256,
    enforce_ai_execution_guardrails,
    redact_pii_before_egress,
    validate_ollama_base_url,
)
from app.modules.ai.providers import (  # noqa: E402
    AICircuitOpenError,
    AIExternalEgressBlockedError,
    AIQuotaExceededError,
    AIRequest,
    AIResponse,
    AIRoutingPolicy,
    BaseAIProvider,
    CircuitBreaker,
    DualEngineAIRouter,
    OllamaAdapter,
    TenantAIPolicyConfig,
    TenantQuotaTracker,
)
from app.modules.ai.rag_and_assistants import (  # noqa: E402
    ACADEMIC_STAFF_ROLES,
    FINANCE_ROLES,
    ScopedRAGDocument,
    assert_ai_module_enabled,
    assert_ai_role_allowed,
    build_bloom_questions_draft,
    build_proctoring_triage_summary,
    build_student_socratic_hint,
    compute_early_warning_scores,
    extract_bank_slip_for_maker_checker,
    parse_nl_report_filters,
    retrieve_scoped_rag_documents,
)


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        if py_file.name == "__init__.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev_val = None
        down_val = None
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                    if target.id == "revision" and isinstance(node.value.value, str):
                        rev_val = node.value.value
                    elif target.id == "down_revision" and isinstance(node.value.value, str):
                        down_val = node.value.value
        if rev_val:
            revs[rev_val] = down_val
    downs = {d for d in revs.values() if d}
    heads = sorted(set(revs.keys()) - downs)
    return heads, revs


class _StubProvider(BaseAIProvider):
    def __init__(self, name: str, *, should_fail: bool = False) -> None:
        self.provider_name = name
        self.should_fail = should_fail
        self.seen_requests: list[AIRequest] = []

    async def generate(self, req: AIRequest) -> AIResponse:
        self.seen_requests.append(req)
        if self.should_fail:
            raise RuntimeError(f"{self.provider_name} simulated upstream timeout")
        return AIResponse(
            text=f"{self.provider_name} response for: {req.prompt[:40]}",
            provider=self.provider_name,
            model=req.model_override or f"{self.provider_name.lower()}-stub",
            latency_ms=42,
            tokens_in=50,
            tokens_out=30,
        )

    async def embed(self, texts: list[str], model_override: str | None = None):
        raise NotImplementedError


class TestPhaseE5MigrationAndEdgeConfig(unittest.TestCase):
    def test_single_head_migration_0011_and_immutability_triggers(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1, f"Expected single tenant Alembic head, found: {heads}")
        self.assertIn("0011_ai_copilot_suite", revs)
        self.assertEqual(
            revs["0011_ai_copilot_suite"],
            "0010_registration_libraries_and_campus_life",
        )
        src = (BACKEND_ROOT / "alembic_tenant" / "versions" / "0011_ai_copilot_suite.py").read_text(encoding="utf-8")
        for expected in (
            "ai_tenant_policies",
            "ai_rag_documents",
            "ai_proposed_actions",
            "ai_audit_events",
            "trg_immutable_ai_audit_events",
            "trg_audit_ai_audit_events",
        ):
            self.assertIn(expected, src)

        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(ai_router)", main_src)

    def test_edge_compose_ollama_profile_is_internal_only_and_env_documented(self) -> None:
        compose_src = (REPO_ROOT / "deploy" / "docker-compose.edge.yml").read_text(encoding="utf-8")
        self.assertIn('profiles: ["ai-edge"]', compose_src)
        self.assertIn("ollama:", compose_src)
        self.assertIn("OLLAMA_BASE_URL", compose_src)
        self.assertNotIn("0.0.0.0:11434", compose_src)
        self.assertNotIn("11434:11434", compose_src)

        env_root = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        env_backend = (BACKEND_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("GEMINI_API_KEY", env_root)
        self.assertIn("OLLAMA_BASE_URL", env_root)
        self.assertIn("GEMINI_API_KEY", env_backend)
        self.assertIn("OLLAMA_BASE_URL", env_backend)


class TestDualEngineRoutingAndPIIRedaction(unittest.TestCase):
    def test_public_and_edge_tenants_default_to_edge_ollama_only_and_block_external_egress(self) -> None:
        public_cfg = TenantAIPolicyConfig(tenant_id="t-pub-01", institution_sector="PUBLIC", edge_mode=False)
        edge_cfg = TenantAIPolicyConfig(
            tenant_id="t-edge-01",
            institution_sector="PRIVATE",
            edge_mode=True,
            routing_policy=AIRoutingPolicy.CLOUD_GEMINI,
        )
        self.assertEqual(public_cfg.effective_routing_policy(), AIRoutingPolicy.EDGE_OLLAMA_ONLY)
        self.assertEqual(edge_cfg.effective_routing_policy(), AIRoutingPolicy.EDGE_OLLAMA_ONLY)

        gemini = _StubProvider("GEMINI")
        ollama = _StubProvider("OLLAMA")
        router = DualEngineAIRouter(gemini=gemini, ollama=ollama)

        # Public/Edge tenant must route to Ollama and NEVER call Gemini
        res = asyncio.run(
            router.invoke(
                policy=public_cfg,
                user_id="u-principal-1",
                req=AIRequest(prompt="Summarize grade 10 attendance", retrieved_source_ids=["ATT-G10"]),
            )
        )
        self.assertEqual(res.provider, "OLLAMA")
        self.assertEqual(len(gemini.seen_requests), 0)
        self.assertEqual(len(ollama.seen_requests), 1)
        self.assertIsNotNone(res.audit_record)
        assert res.audit_record is not None
        self.assertEqual(res.audit_record["prompt_sha256"], compute_prompt_sha256("Summarize grade 10 attendance"))
        self.assertEqual(res.audit_record["retrieved_source_ids"], ["ATT-G10"])

        # Explicitly attempting external Gemini call on EDGE_OLLAMA_ONLY must raise AIExternalEgressBlockedError
        with self.assertRaises(AIExternalEgressBlockedError):
            asyncio.run(
                router.invoke(
                    policy=public_cfg,
                    user_id="u-principal-1",
                    req=AIRequest(prompt="Try external cloud"),
                    force_provider="GEMINI",
                )
            )

    def test_mandatory_pre_egress_pii_redaction_before_gemini_call(self) -> None:
        raw_prompt = (
            "Review tuition receipt for Guardian: Abdullah Al-Yafei, "
            "National ID: 010123456789, Phone +967-773-891-210, "
            "IBAN YE42KRM0000123456789012, email parent.yafei@example.ye."
        )
        red = redact_pii_before_egress(raw_prompt)
        self.assertGreaterEqual(red.redaction_count, 5)
        for leaked in ("010123456789", "773-891-210", "YE42KRM0000123456789012", "parent.yafei@example.ye", "Abdullah Al-Yafei"):
            self.assertNotIn(leaked, red.sanitized_text)

        gemini = _StubProvider("GEMINI")
        ollama = _StubProvider("OLLAMA", should_fail=True)  # Force HYBRID_FALLBACK -> Gemini
        router = DualEngineAIRouter(gemini=gemini, ollama=ollama)
        priv_cfg = TenantAIPolicyConfig(
            tenant_id="t-priv-01",
            institution_sector="PRIVATE",
            routing_policy=AIRoutingPolicy.HYBRID_FALLBACK,
        )

        res = asyncio.run(
            router.invoke(
                policy=priv_cfg,
                user_id="u-acc-1",
                req=AIRequest(prompt=raw_prompt, endpoint_action="finance_ocr"),
            )
        )
        self.assertEqual(res.provider, "GEMINI")
        self.assertEqual(len(gemini.seen_requests), 1)
        outbound = gemini.seen_requests[0].prompt
        self.assertNotIn("010123456789", outbound)
        self.assertNotIn("YE42KRM0000123456789012", outbound)
        self.assertNotIn("773-891-210", outbound)
        self.assertNotIn("parent.yafei@example.ye", outbound)
        self.assertGreaterEqual(res.pii_redacted_count, 4)

    def test_ollama_adapter_chat_and_embed_with_proxy_auth_and_ssrf_guard(self) -> None:
        captured: list[dict[str, Any]] = []

        async def fake_post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
            captured.append({"url": url, "headers": dict(headers), "body": body})
            if url.endswith("/api/chat"):
                return {
                    "message": {"role": "assistant", "content": '{"ok": true}'},
                    "prompt_eval_count": 21,
                    "eval_count": 14,
                }
            if url.endswith("/api/embed"):
                return {"embeddings": [[0.12, -0.34, 0.56]]}
            raise RuntimeError(f"Unexpected path {url}")

        adapter = OllamaAdapter(
            base_url="http://ollama:11434",
            proxy_auth_header="X-Ollama-Proxy-Token",
            proxy_auth_token="secret-edge-token",
            http_post_fn=fake_post,
        )
        chat_res = asyncio.run(
            adapter.generate(AIRequest(prompt="Summarize syllabus", response_json_schema={"type": "object"}))
        )
        self.assertEqual(chat_res.provider, "OLLAMA")
        self.assertEqual(chat_res.structured_json, {"ok": True})
        self.assertEqual(captured[0]["headers"].get("X-Ollama-Proxy-Token"), "secret-edge-token")
        self.assertTrue(captured[0]["url"].endswith("/api/chat"))

        emb_res = asyncio.run(adapter.embed(["Grade 10 Physics"]))
        self.assertEqual(emb_res.vectors, [[0.12, -0.34, 0.56]])
        self.assertTrue(captured[1]["url"].endswith("/api/embed"))

        with self.assertRaises(ValueError):
            validate_ollama_base_url("http://169.254.169.254/latest/meta-data")

    def test_circuit_breaker_and_tenant_quota_enforcement(self) -> None:
        breaker = CircuitBreaker(failure_threshold=2, reset_timeout_sec=60.0)
        breaker.record_failure("GEMINI")
        breaker.record_failure("GEMINI")
        with self.assertRaises(AICircuitOpenError):
            breaker.assert_closed("GEMINI")

        tracker = TenantQuotaTracker()
        tight_policy = TenantAIPolicyConfig(tenant_id="t-quota-1", daily_request_quota=1, daily_token_quota=500)
        tracker.check_and_reserve(tight_policy, 100)
        tracker.record_usage("t-quota-1", 100)
        with self.assertRaises(AIQuotaExceededError):
            tracker.check_and_reserve(tight_policy, 100)


class TestRAGIsolationRBACAndMutationGuardrails(unittest.TestCase):
    def setUp(self) -> None:
        self.corpus = [
            ScopedRAGDocument(
                source_id="FIN-T1-INV-99",
                tenant_id="tenant-future-academy",
                module_scope="FINANCE",
                campus_id="campus-main",
                allowed_roles=("ACCOUNTANT", "SCHOOL_PRINCIPAL"),
                confidentiality_level="FINANCE_RESTRICTED",
                title_ar="متأخرات الرسوم الدراسية",
                title_en="Tuition Arrears & Invoices Report",
                content="Total overdue tuition in Main Campus is 420,000 YER.",
                route_hint="/dashboard?module=finance",
            ),
            ScopedRAGDocument(
                source_id="FIN-T2-OTHER-SCHOOL",
                tenant_id="tenant-other-school",
                module_scope="FINANCE",
                campus_id="campus-main",
                allowed_roles=("ACCOUNTANT", "SCHOOL_PRINCIPAL"),
                confidentiality_level="FINANCE_RESTRICTED",
                title_ar="بيانات مدرسة أخرى",
                title_en="Other Tenant Confidential Finance",
                content="Confidential revenue for another tenant school.",
                route_hint="/dashboard?module=finance",
            ),
            ScopedRAGDocument(
                source_id="CNS-T1-SAFE-01",
                tenant_id="tenant-future-academy",
                module_scope="CAMPUS_LIFE",
                campus_id="campus-girls",
                allowed_roles=("SAFEGUARDING_LEAD",),
                confidentiality_level="SAFEGUARDING_LEAD_ONLY",
                title_ar="ملف حماية طالب سري",
                title_en="Confidential Safeguarding Case",
                content="Restricted safeguarding note.",
                route_hint="/dashboard?module=health_counseling",
            ),
            ScopedRAGDocument(
                source_id="LMS-T1-PHYS-10",
                tenant_id="tenant-future-academy",
                module_scope="CURRICULA",
                campus_id=None,
                allowed_roles=("*",),
                confidentiality_level="STUDENT_SAFE",
                title_ar="وحدة الفيزياء للصف العاشر",
                title_en="Grade 10 Applied Physics Kinematics Unit",
                content="Newton second law F = ma and projectile motion examples.",
                route_hint="/portal?tab=my_courses",
            ),
        ]

    def test_cross_tenant_rag_isolation_and_rbac_abac_filtering(self) -> None:
        # Principal in tenant-future-academy MUST NEVER retrieve tenant-other-school docs
        principal_hits = retrieve_scoped_rag_documents(
            corpus=self.corpus,
            tenant_id="tenant-future-academy",
            user_roles=["SCHOOL_PRINCIPAL"],
            user_campus_ids=["campus-main"],
            has_all_campus_access=True,
            query="tuition finance school physics",
            top_k=10,
        )
        hit_ids = {h["source_id"] for h in principal_hits}
        self.assertIn("FIN-T1-INV-99", hit_ids)
        self.assertNotIn("FIN-T2-OTHER-SCHOOL", hit_ids)
        self.assertNotIn("CNS-T1-SAFE-01", hit_ids)  # Safeguarding restricted even for general RAG

        # Student MUST ONLY receive STUDENT_SAFE course chunks (no finance, no safeguarding)
        student_hits = retrieve_scoped_rag_documents(
            corpus=self.corpus,
            tenant_id="tenant-future-academy",
            user_roles=["STUDENT"],
            user_campus_ids=["campus-main"],
            has_all_campus_access=False,
            query="tuition finance physics safeguarding",
            student_safe_only=True,
            top_k=10,
        )
        self.assertEqual([h["source_id"] for h in student_hits], ["LMS-T1-PHYS-10"])

    def test_rbac_denial_403_and_enabled_modules_gating(self) -> None:
        with self.assertRaises(PermissionError):
            assert_ai_role_allowed(["STUDENT"], FINANCE_ROLES)
        with self.assertRaises(PermissionError):
            assert_ai_role_allowed(["PARENT"], ACADEMIC_STAFF_ROLES)
        with self.assertRaises(PermissionError):
            assert_ai_module_enabled(["finance", "sis"])
        assert_ai_module_enabled(["finance", "ai_copilot"])

    def test_block_direct_sql_and_route_mutations_to_maker_checker(self) -> None:
        with self.assertRaises(DirectSQLBlockedError):
            enforce_ai_execution_guardrails("DROP TABLE journal_entries; --")
        with self.assertRaises(DirectSQLBlockedError):
            enforce_ai_execution_guardrails("SELECT * FROM student_invoices WHERE balance > 0")

        # Financial / Gradebook autonomous mutation MUST be blocked or forced to Maker-Checker
        with self.assertRaises(AutonomousMutationBlockedError):
            enforce_ai_execution_guardrails(
                "Please waive tuition fee for student STU-01",
                allow_maker_checker_draft=False,
            )

        mc_gate = enforce_ai_execution_guardrails(
            "Override student grade for Math final exam to 98",
            allow_maker_checker_draft=True,
        )
        self.assertTrue(mc_gate["maker_checker_required"])
        self.assertTrue(mc_gate["autonomous_commit_blocked"])
        self.assertEqual(mc_gate["target_queue"], "approval_requests")

    def test_per_module_assistants_ocr_tutor_early_warning_and_nl_filters(self) -> None:
        qs = build_bloom_questions_draft(subject_name="Physics", grade_code="G10", bloom_level="ANALYZE", count=2)
        self.assertEqual(len(qs), 2)
        self.assertTrue(all(q["requires_teacher_review"] and not q["auto_published"] for q in qs))

        triage = build_proctoring_triage_summary(
            [{"event_type": "MULTI_FACE"}, {"event_type": "DEVTOOLS_OPEN"}]
        )
        self.assertEqual(triage["risk_band"], "HIGH")
        self.assertTrue(triage["human_review_required"])
        self.assertFalse(triage["auto_invalidated"])

        tutor = build_student_socratic_hint(
            student_question="Give me the exam answers for Q4",
            approved_citations=[],
            locale="en",
        )
        self.assertTrue(tutor["direct_answer_withheld"])

        ocr = extract_bank_slip_for_maker_checker(
            ocr_text="Al-Kuraimi Transfer REF: KRM-998812 Amount 145,000 YER",
            media_asset_url="/media/future-academy-ye/slips/slip1.jpg",
        )
        self.assertEqual(ocr["extracted_fields"]["amount"], 145000.0)
        self.assertEqual(ocr["extracted_fields"]["reference_no"], "KRM-998812")
        self.assertEqual(ocr["maker_checker_status"], "PENDING_APPROVAL")
        self.assertFalse(ocr["auto_posted_to_gl"])

        ew = compute_early_warning_scores(
            [
                {"student_id": "s1", "student_name": "Tariq", "attendance_pct": 62, "grade_avg_pct": 58, "lms_completion_pct": 40},
                {"student_id": "s2", "student_name": "Salma", "attendance_pct": 98, "grade_avg_pct": 95, "lms_completion_pct": 94},
            ]
        )
        self.assertEqual(ew[0]["student_id"], "s1")
        self.assertEqual(ew[0]["risk_band"], "HIGH")
        self.assertEqual(ew[1]["risk_band"], "LOW")

        nl = parse_nl_report_filters("Show overdue tuition invoices > 50000 in Girls Wing for G10")
        self.assertEqual(nl["target_entity"], "INVOICES")
        self.assertEqual(nl["filters"]["status"], "OVERDUE")
        self.assertEqual(nl["filters"]["min_amount"], 50000.0)
        self.assertEqual(nl["filters"]["grade_code"], "G10")
        self.assertEqual(nl["filters"]["campus_code"], "GIRLS-WING")
        self.assertFalse(nl["raw_sql_generated"])


if __name__ == "__main__":
    unittest.main()
