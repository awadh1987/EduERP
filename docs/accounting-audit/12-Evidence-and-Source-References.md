# 12 — Evidence & Source References / الأدلة والمراجع المصدرية

All paths are relative to the repository root `/opt/school-erp`. Line numbers refer to `main` @ `fafe1c2` (2026-12-27). Abbreviations as in file 03.

## 1. Audit Execution Log

| Step | Command / action | Result |
|---|---|---|
| Repo state | `git status`, `git log` | Clean tree on `main`, HEAD `fafe1c2` |
| Code inventory | `find backend -type f`, `wc -l` | 51,584 lines in `backend/app/modules`; 16 tenant + 7 control migrations; 23 backend test files |
| Endpoint discovery | `grep "_router.(get|post|patch|delete)"` across finance, payments, hr, library, campus_life, operations | 53 finance/subledger routes catalogued (32 in `finance/router.py`, 21 in `subledgers_router.py`; file 02) |
| GL call-site discovery | `grep -rln "post_journal_entry|journal_entries"` | Only `finance/*`, `payments/service.py`, `operations/router.py`, `sync/cloud_sync_router.py`, `hr/router.py` post to GL |
| Feature-presence scan | keyword scan (`reconcil`, `petty`, `credit_note`, `refund`, `write_off`, `withholding`, `cost_center`, `consolidat`, `recurring`, `cash_flow`, `opening_balance`, `impairment`) | Absent in tenant finance code (file 04) |
| Frontend trace | `grep "/api/v1/finance"` in `frontend/src` | 15 distinct finance endpoints used by UI |
| Tests | `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest tests.test_accounting_remediation tests.test_release_contracts tests.test_phase_e10_3_payment_gateways tests.test_phase_e8_2_approval_wiring_and_sla tests.test_edge_sync_chaos` | `Ran 55 tests … OK`; no DB; tree still clean |
| DB | **Not accessed** (read-only rule) | Trigger/runtime presence classified NOT VERIFIED (Q-16) |

## 2. Backend Source: Functions & Endpoints

### 2.1 `backend/app/modules/finance/gl_service.py`
| Symbol | Lines | Used for findings |
|---|---|---|
| Constants: `DEFAULT_BASE_CURRENCY='YER'`, `DEFAULT_FX_RATE=530` | L26–28 | H11, M13 |
| Account constants (`ACCOUNT_SHAREHOLDER_CONTRIBUTIONS="3110"`, `ACCOUNT_RETAINED_SURPLUS="3110"`, …) | L50–80 (L64–65) | H05, A-07 |
| `PAYMENT_METHOD_ASSET_ACCOUNT` | L82–88 | C07 |
| `quantize_money`, `quantize_fx` | L91–97 | Q-01 |
| `compute_base_currency_amount` | L100–117 | F-05 |
| `resolve_locked_fx_rate` (fallback L149) | L120–150 | H11 |
| `validate_balanced_lines` | L159–199 | B-01 |
| `_resolve_account_ids` (allow_posting) | L205–243 | A-05, C05 |
| `_assert_open_fiscal_period` (`if not period: return` L265) | L246–275 | H06 |
| `post_journal_entry` (entry_no L308; per-line base L338–352) | L278–390 | M05, M06 |
| `reverse_journal_entry` (status flip L473) | L393–481 | C01 |
| `post_invoice_journal` (discount → 5100 L519–523) | L483–538 | C04, M01 |
| `post_receipt_journal` | L541–580 | P-03 |
| `post_payroll_journal` (deductions → 2200 L612) | L583–626 | H12 |
| `post_payroll_disbursement_journal` | L629–660 | P-05 |
| `post_inventory_sale_journal` (credit → 1200 L682) | L663–705 | L03 |
| `post_inventory_stock_in_journal` | L708–736 | P-07 |
| `compute_trial_balance` (`status='POSTED'` L746; `is_active` L770) | L739–811 | C01, M07 |
| `compute_income_statement` (`status='POSTED'` L823; no CLOSING filter) | L814–899 | C01, H05 |
| `compute_balance_sheet` | L902–952 | L-02 |
| `compute_ar_aging` | L955–1047 | C-23 |
| `compute_budget_vs_actual` (`status='POSTED'` L1129) | L1050–1375 | I-06, C01 |

### 2.2 `backend/app/modules/finance/router.py` (prefix `/api/v1/finance`)
| Endpoint | Function | Lines | Findings |
|---|---|---|---|
| — | `verify_webhook_hmac_and_timestamp` | L77–128 | N-14 |
| — | `_calculate_discount_for_student` | L321–398 | C-06/07 |
| POST `/fee-structures` | `create_fee_structure` | L455–528 | C-01/02 |
| GET `/fee-structures` | `list_fee_structures` | L531–584 | — |
| POST `/fee-structures/{id}/installments/generate` | `generate_installment_schedule` (DELETE L641) | L587–688 | M04 |
| POST/GET `/scholarships` | `create_scholarship_or_grant`, `list_scholarships` | L691–782 | C-06 |
| POST `/invoices` | `create_student_invoice` (inv no L846) | L785–938 | C04, M02 |
| POST `/invoices/generate-batch` | `generate_batch_installment_invoices` | L942–1115 | C04 |
| GET `/invoices` | `list_student_invoices` | L1117–1185 | — |
| POST `/invoices/{id}/issue` | `issue_draft_student_invoice` | L1188–1240 | C-13 |
| POST `/approvals`, PATCH `/approvals/{id}/decide` | maker-checker | L1243–1342 | N-04 |
| POST `/invoices/{id}/void` | `void_student_invoice` (approval checks L1369–1420) | L1344–1470 | C01, H01, M08 |
| POST `/receipts` | `collect_payment_receipt` (auto-verify L1573) | L1474–1674 | C-17 |
| POST `/receipts/{id}/proof` | `upload_bank_transfer_proof` | L1677–1787 | C-19 |
| GET `/receipts/pending-verification` | list | L1789–1843 | — |
| PATCH `/receipts/{id}/verify` | `verify_bank_transfer_receipt` (SoD L1879) | L1845–1983 | N-03 |
| POST `/webhooks/{gateway}` | `handle_payment_gateway_webhook` (secret L1997; `PARTIAL` L2109) | L1986–2178 | C06, L06 |
| GET `/receipts/{id}/pdf` | `export_bilingual_fee_receipt_pdf` | L2184–2364 | C-29 |
| GET `/reports/trial-balance` | `get_trial_balance_report` | L2370–2379 | C01, H08 |
| GET `/reports/income-statement` | `get_income_statement_report` | L2382–2399 | H05, H08 |
| GET `/reports/budget-vs-actual` | `get_budget_vs_actual_report` | L2402–2420 | I-06 |
| GET `/equity` | `get_shareholders_and_custodian_equity` | L2423–2512 | L-15 |
| GET `/receipts` | `list_all_receipts` (no campus filter) | L2515–2554 | H08 |
| GET `/journals` | `list_recent_journals` (headers only) | L2557–2583 | B-11, H08 |
| POST `/budgets` | `create_budget_line` (fallback L2608–2611; rate 1.0 L2623) | L2599–2656 | H14 |
| PATCH/DELETE `/budgets/{id}` | update/delete | L2658–2716 | I-04 |
| PATCH/DELETE `/fee-structures/{id}` | update/delete | L2718–2765 | M14 |
| POST/PATCH/DELETE `/equity/shareholders` | CRUD (no GL) | L2767–2870 | H04 |

### 2.3 `backend/app/modules/finance/subledgers_router.py` (prefix `/api/v1/finance`)
| Endpoint | Function | Lines | Findings |
|---|---|---|---|
| — | `validate_three_way_match` | L59–98 | D-06 |
| — | `compute_monthly_depreciation` | L101–119 | G-05 |
| — | `compute_asset_disposal_gain_loss` | L122–140 | G-09 |
| POST `/journals` | `create_manual_journal_entry` | L310–345 | C05 |
| POST `/journals/{id}/reverse` | `reverse_posted_journal` | L347–375 | C01, C05 |
| GET `/reports/balance-sheet` | `get_balance_sheet_report` | L378–387 | H08 |
| GET `/reports/ar-aging` | `get_ar_aging_report` | L390–402 | H08 |
| POST `/equity/contributions` | `record_partner_equity_contribution` (enum L169; `'CREDIT'` L437) | L405–480 | H04 |
| POST `/custodian-clearing/{id}/settle` | `settle_custodian_clearing_entry` | L483–577 | E-08 |
| POST `/portal/bank-transfer` | `submit_portal_bank_transfer_receipt` (`CANCELLED` L635) | L579–718 | L02 |
| POST/GET `/ap/vendors` | `create_vendor`, `list_vendors` | L723–778 | D-01 |
| POST `/ap/purchase-orders` | `create_purchase_order` | L781–864 | D-03 |
| POST `/ap/grns` | `create_goods_received_note` | L867–939 | D-04 |
| POST `/ap/invoices` | `create_ap_vendor_bill` (tax L961; DR L1057) | L942–1078 | H09, H10 |
| POST `/ap/invoices/{id}/pay` | `pay_ap_vendor_bill` (UUID L1091; SoD L1123; bill rate L1141) | L1081–1219 | D-10, H11, L01 |
| GET `/ap/aging` | `get_ap_aging_report` | L1222–1277 | D-14 |
| POST `/fixed-assets` | `capitalize_fixed_asset` (1500 L1351) | L1280–1372 | G-02 |
| POST `/fixed-assets/depreciation/run` | `run_monthly_depreciation` | L1375–1478 | M10 |
| POST `/fixed-assets/{id}/dispose` | `dispose_fixed_asset` (FX accts L1522–1525) | L1480–1570 | H13 |
| POST/GET `/periods` | `create_fiscal_period`, `list_fiscal_periods` | L1573–1644 | A-11 |
| POST `/periods/{id}/close` | `close_fiscal_period` | L1647–1695 | K-01/04 |
| POST `/periods/year-end-close` | `execute_year_end_closing` (bypass L1750; lock all L1755–1768) | L1697–1775 | H05 |

### 2.4 Other modules
| File | Symbol / endpoint | Lines | Findings |
|---|---|---|---|
| `backend/app/modules/payments/service.py` | `PAYROLL_LIABILITY_GL_ACCOUNT = ACCOUNT_UNEARNED_TUITION` | L57 | C02 |
| same | `build_payroll_disbursement_gl_lines` | L330–374 | C02 |
| same | `build_student_payment_gl_lines` (wallet default 2150; exam → 4100 L403–405) | L377–420 | H02, L04 |
| same | `process_tenant_payment_webhook` (wallet liability L1839; `PARTIAL` L1808; post without FX L1906–1917) | L1609–1965 | C06, H02 |
| same | `disburse_payroll_run_with_payouts` | L2109–2371 | C02 |
| `backend/app/modules/payments/router.py` | POST `/hr/payroll/{run_id}/disburse` | L635–666 | C02 |
| `backend/app/modules/hr/router.py` | `generate_monthly_payroll_run` (deductions L611–618) | L481–684 | H12 |
| same | `post_payroll_run_to_gl` (SoD L795) | L760–851 | P-04 |
| same | `disburse_approved_payroll_run` | L854–906 | P-05 |
| same | `delete_draft_payroll_run` | L1588–1606 | — |
| `backend/app/modules/approvals/wiring.py` | `build_financial_gl_lines_for_approval` | L116–176 | C03 |
| same | `execute_approved_entity_db` | L431–533 | C03 |
| `backend/app/modules/approvals/seed_workflows.py` | finance workflows with thresholds | L31–170, L385–411 | N-05 |
| `backend/app/modules/campus_life/router.py` | `build_wallet_gl_journal` (1110/4160) | L160–195 | H02 |
| same | `canteen_pos_wallet_checkout` | L327–418 | H02 |
| same | `upsert_student_wallet` | L556–580 | H02 |
| `backend/app/modules/library/router.py` | `build_library_fine_gl_entry` | L67–110 | H03 |
| same | `post_overdue_fine_to_ar_and_gl` | L300–341 | H03 |
| `backend/app/modules/operations/router.py` | `record_inventory_transaction` | L607–740 | P-07 |
| `backend/app/modules/sync/cloud_sync_router.py` | payment receipt apply (YER L258–264; post L338) | L200–345 | M13, P-13 |
| `backend/app/core/security.py` | `has_permission` L181; `assert_campus_access` L207; `set_config` L363–377; `require_permission` L545 | — | N-01/02/09 |
| `backend/app/core/state_machines.py` | `INVOICE_TRANSITIONS` L56–62; `validate_invoice_transition` L180–203; `validate_approval_transition` L216–242 | — | H01, N-04 |
| `backend/app/core/tenancy.py` | `resolve_tenant` L236+; `get_tenant_db` L321–331 | — | Q-10 |
| `backend/seed_tenant.py` | `BILINGUAL_CHART_OF_ACCOUNTS` L241–281; roles L283+; CoA insert L480–500 | — | A-01, H07, M12 |
| `backend/app/modules/onboarding/service.py` | migrate (L1653–1690) then seed (L1716–1734) | — | H07, L07 |
| `backend/scripts/import_budget_xlsx.py` | FX insert L441; shareholders L528; custodians L568; budgets L617; opening JEs L650–750 | — | H19 |

## 3. Database Schema & Migrations

| Migration | Objects | Lines | Findings |
|---|---|---|---|
| `backend/alembic_tenant/versions/0001_init_tenant_schema.py` | `gl_accounts`, `journal_entries`, `journal_lines` | L431–470 | A-01, B-01 |
| same | `fee_structures`, `fee_installment_schedules`, `scholarships_and_grants`, `student_invoices`, `payment_receipts` | L479–570 | C-domain |
| same | `payroll_runs`, `payroll_items` | L617–644 | P-04 |
| same | `inventory_items`, `library_loans`, `inventory_transactions` | L696–742 | P-07 |
| same | `outbox_sync_events`, `processed_sync_events` | L745–775 | Q-07 |
| same | `approval_requests`, `audit_logs`, immutability + row audit triggers | L853–970 | N-04, N-09 |
| `0003_equity_budget_fx_and_stages.py` | `fx_rates` | L23–37 | F-03 |
| same | `budget_lines` (`period_half IN ('H1','H2')` L54) | L46–71 | H14 |
| same | `shareholders_equity` (role_type L85–86; direction L92–93) | L78–104 | H04 |
| same | `custodian_clearing_entries` | L110–140 | E-08 |
| same | FX columns on invoices, receipts, journal lines | L145–200 | F-05 |
| `0004_accounting_remediation_and_subledgers.py` | `allow_posting` + header update | L23–28 | H07 |
| same | reference-type CHECK, `reversed_entry_id`, `program_grade_id`, FK RESTRICT | L64–114 | B-07, M11 |
| same | `enforce_journal_entry_balanced` + constraint trigger | L122–181 | B-01 |
| same | `prevent_posted_journal_mutation`, `prevent_posted_journal_line_mutation` | L183–240 | B-16 |
| same | `chk_approval_maker_checker` (L270), `chk_student_invoices_paid_bounds` | L250–290 | N-04 |
| same | `fiscal_periods` | L299–317 | H06 |
| same | `vendors`, `purchase_orders` (PO SoD CHECK L357), `po_lines`, `goods_received_notes`, `grn_lines`, `ap_invoices` (L391–418), `ap_payments` | L325–440 | D-domain, H09 |
| same | `fixed_assets` (L447–476), `asset_depreciation_entries` | L443–495 | G-domain |
| same | row-audit trigger loop | L496–530 | N-09 |
| `0005_state_machines_and_35_grades.py` | invoice v2 statuses, `void_approval_request_id` | L21–50 | C-13/14 |
| `0010_registration_libraries_and_campus_life.py` | `library_fines` (default credit 4150 L167) | L160–176 | H03 |
| same | `student_wallets` (`liability_gl_code DEFAULT '2150'` L245), `canteen_pos_transactions` | L239–264 | H02 |
| `0014_enterprise_approval_engine.py` | approval engine tables | whole file | C03 |
| `0016_tenant_payment_gateways_and_payouts.py` | `tenant_payment_gateways`, `tenant_payment_webhook_events`, `staff_payout_methods`, `payroll_disbursement_batches` | L42–170 | C02, C06 |
| `backend/alembic_control/versions/0005_saas_billing_and_gates.py` | `saas_plans`, `saas_coupons`, `saas_usage_snapshots`, `saas_invoices`, `saas_payments` | L197–470 | L08 |

## 4. Frontend Evidence

| File | Lines | Finance interaction |
|---|---|---|
| `frontend/src/components/dashboard/SchoolAdminDashboard.tsx` | L84–94 | Finance-ops module list (no statements/AP/FA/periods modules) |
| same | L293–330 | Loads receipts, fee structures, invoices, journals, BvA, equity |
| same | L475–497 | Verify bank receipt (PATCH `/receipts/{id}/verify`) |
| same | L499–538 | Fee structure create/edit (no `revenue_account_code`) |
| same | L540–560 | Issue invoice (gross amount + due date only) |
| same | L570–600 | Budget CRUD |
| same | L605–640 | Shareholder CRUD (off-ledger) |
| same | L650–660 | Custodian settle |
| `frontend/src/components/dashboard/LiveModulePanels.tsx` | L1899–2090, L2279 | Payroll list, generate, post-GL, delete draft |
| `frontend/src/components/dashboard/LiveOperationsPanels.tsx` | L810–870 | Canteen wallets list/upsert (no GL) |
| `frontend/src/components/dashboard/TenantBillingInfraHub.tsx` | L174, L632 | Payment gateway config |
| `frontend/src/components/portal/ParentStudentPortal.tsx` | L232–255 | Portal bank transfer + proof upload |
| `frontend/src/lib/phaseE4Api.ts` | L33, L68–80 | Library fine post, canteen POS checkout |
| `frontend/src/lib/phaseE10CommercialApi.ts` | L658, L674 | Gateways, online checkout |
| `frontend/tests/smoke.spec.ts` | whole | Route render smoke only |

**Not called by any UI:** `/invoices/generate-batch`, `/invoices/{id}/issue`, `/invoices/{id}/void`, `/fee-structures/{id}/installments/generate`, `/scholarships`, `POST /receipts`, `/approvals` (finance legacy), `/journals` POST and reverse, all `/reports/*` except BvA, all `/ap/*`, all `/fixed-assets/*`, all `/periods/*`, `/equity/contributions`, `/hr/payroll/runs/{id}/disburse`, `/hr/payroll/{run_id}/disburse`.

## 5. Test Evidence

| File | Key tests (lines) |
|---|---|
| `backend/tests/test_accounting_remediation.py` | `test_migration_0004_defines_double_entry_triggers_and_subledgers` L265; `test_runtime_sql_eliminates_all_audit_schema_drift_defects` L297; `test_post_journal_entry_rejects_locked_fiscal_period` L389; `test_post_journal_entry_rejects_non_postable_header_account` L417; `test_gross_to_net_payroll_posting_and_disbursement` L451; `test_trial_balance_uses_inner_join_and_base_currency_amount` L541; `test_budget_vs_actual_prevents_sibling_gl_double_counting` L579; `test_balance_sheet_and_ar_aging_contracts` L634; `test_ap_three_way_match_rules` L674; `test_fixed_asset_monthly_depreciation_and_disposal` L705; `test_cloud_sync_payment_receipt_rejects_overpayment_and_propagates_fx` L762 |
| `backend/tests/test_release_contracts.py` | `test_balanced_double_entry_journal_passes` L276; `test_unbalanced_or_malformed_journal_entries_rejected` L289; `test_fx_rate_positive_validation_and_base_conversion` L314; `test_webhook_hmac_and_timestamp_replay_protection` L365; `test_budget_vs_actual_opex_capex_and_fx_report_contract` L496; `test_equity_and_custodian_clearing_query_contract` L572 |
| `backend/tests/test_phase_e10_3_payment_gateways.py` | `test_student_payment_gl_lines_for_all_purposes` L875; `test_student_checkout_and_webhook_posts_balanced_gl_rejects_401_and_ignores_duplicate` L895; `test_staff_payout_encryption_and_mixed_channel_payroll_disbursement_with_balanced_gl` L1136; `test_canteen_wallet_webhook_router_mounting_and_payroll_idempotency` L1352 |
| `backend/tests/test_phase_e8_2_approval_wiring_and_sla.py` | `test_finance_workflows_preserve_double_entry_gl_balance_on_final_execution` L181 |
| `backend/tests/test_edge_sync_chaos.py` | `InMemoryTenantLedger` L30; `test_bank_transfer_pending_verification_to_verified_gl_gate` L414 |

## 6. Finding → Evidence Cross-Reference (CRITICAL/HIGH)

| Finding | Primary evidence |
|---|---|
| C01 | `gl_service.py` L473, L746, L823, L1129; `finance/router.py` L1344–1470 |
| C02 | `payments/service.py` L57, L330–374, L2299–2310; `gl_service.py` L612–616 |
| C03 | `approvals/wiring.py` L431–462 |
| C04 | `gl_service.py` L483–538; `finance/router.py` L908–922, L1091–1105 |
| C05 | `subledgers_router.py` L310–375; `gl_service.py` L205–243 |
| C06 | `finance/router.py` L2050–2125; `payments/service.py` L1743–1810, L1906–1917 |
| C07 | absence: no bank tables in any migration; `gl_service.py` L82–88 |
| H01 | `core/state_machines.py` L56–62; `finance/router.py` L1422–1455 |
| H02 | `0010` L245; `payments/service.py` L1839, L1901; `campus_life/router.py` L160–195, L327–418, L556–580 |
| H03 | `library/router.py` L300–341; `0010` L160–176 |
| H04 | `subledgers_router.py` L169, L437; `0003` L85–93; `finance/router.py` L2767–2870 |
| H05 | `subledgers_router.py` L1697–1775; `gl_service.py` L64–65, L823 |
| H06 | `gl_service.py` L265; `0004` L299–317 |
| H07 | `0004` L23–28; `seed_tenant.py` L480–500; `onboarding/service.py` L1653–1734 |
| H08 | `finance/router.py` L2370–2420, L2515–2583; `subledgers_router.py` L378–402, L1222 |
| H09 | `0004` L391–418; `subledgers_router.py` L979–1003 |
| H10 | `subledgers_router.py` L961, L1057 |
| H11 | `gl_service.py` L28, L149; `subledgers_router.py` L1141 |
| H12 | `hr/router.py` L611–618; `gl_service.py` L612 |
| H13 | `subledgers_router.py` L1522–1525 |
| H14 | `finance/router.py` L2586–2656; `0003` L54 |
| H15 | absence (file 04) |
| H16 | absence; `gl_service.py` report set L739–1375 |
| H17 | frontend evidence §4 |
| H18 | `tests/test_accounting_remediation.py` L27, L264–372 |
| H19 | `scripts/import_budget_xlsx.py` L650–750 |
