import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  INITIAL_CUSTODIAN_CLEARING,
  PHASE8_BUDGET_LINES,
  PHASE8_LOCKED_FX_RATE,
  PHASE8_SEPARATED_GRADES,
  PHASE8_SHAREHOLDERS,
  convertYerToUsd,
  evaluateBudgetVsActual,
  filterSeparatedGrades,
  settleCustodianClearingEntry,
} from './phase8BudgetEquityLogic';

const ROOT = path.resolve(process.cwd());

function readWorkspaceFile(relPath: string): string {
  return fs.readFileSync(path.join(ROOT, relPath), 'utf-8');
}

test('Phase 8 annual budget, shareholders, custodian clearing & 35 grades reconcile exactly to 2026-2027 spec', () => {
  const annual = evaluateBudgetVsActual(PHASE8_BUDGET_LINES, 'ANNUAL', PHASE8_LOCKED_FX_RATE);
  assert.equal(annual.revenuePlannedYer, 36000000);
  assert.equal(annual.totalOutflowsPlannedYer, 19095000);
  assert.equal(annual.netSurplusPlannedYer, 16905000);
  assert.equal(convertYerToUsd(annual.revenuePlannedYer), 67924.53);
  assert.equal(convertYerToUsd(annual.totalOutflowsPlannedYer), 36028.3);
  assert.equal(convertYerToUsd(annual.netSurplusPlannedYer), 31896.23);

  // H1 + H2 must sum back to Annual exactly
  const h1 = evaluateBudgetVsActual(PHASE8_BUDGET_LINES, 'H1');
  const h2 = evaluateBudgetVsActual(PHASE8_BUDGET_LINES, 'H2');
  assert.equal(h1.revenuePlannedYer + h2.revenuePlannedYer, annual.revenuePlannedYer);
  assert.equal(h1.capexPlannedYer + h2.capexPlannedYer, annual.capexPlannedYer);

  // CapEx vs OpEx variance warning triggered on GL 1500 CAPEX overrun
  assert.ok(annual.warnings.some((w) => w.glCode === '1500' && w.costClass === 'CAPEX' && w.severity === 'CRITICAL'));
  assert.ok(annual.warnings.some((w) => w.glCode === '5120' && w.costClass === 'OPEX'));

  // 7 partners / 40 shares / 39,538,000 YER ($74,600.00)
  assert.equal(PHASE8_SHAREHOLDERS.length, 7);
  const totalShares = PHASE8_SHAREHOLDERS.reduce((s, p) => s + p.shares, 0);
  const totalCapital = PHASE8_SHAREHOLDERS.reduce((s, p) => s + p.capitalYer, 0);
  assert.equal(totalShares, 40);
  assert.equal(totalCapital, 39538000);
  assert.equal(convertYerToUsd(totalCapital), 74600);

  // Open Custodian Clearing (4,500,000 + 3,300,000 = 7,800,000 YER) and settlement
  const openBefore = INITIAL_CUSTODIAN_CLEARING.reduce((s, c) => s + (c.holdingYer - c.settledYer), 0);
  assert.equal(openBefore, 7800000);
  const settled = settleCustodianClearingEntry(INITIAL_CUSTODIAN_CLEARING, 'cc-1');
  const openAfter = settled.reduce((s, c) => s + (c.holdingYer - c.settledYer), 0);
  assert.equal(openAfter, 3300000);

  // 35 separated grade/section rows from Pre-0 (PRE0) through Post-College (PG-PHD)
  assert.equal(PHASE8_SEPARATED_GRADES.length, 35);
  assert.equal(filterSeparatedGrades(PHASE8_SEPARATED_GRADES, 'PRE_K', 'ALL').length, 3);
  assert.equal(filterSeparatedGrades(PHASE8_SEPARATED_GRADES, 'PRIMARY', 'MALE').length, 6);
  assert.equal(filterSeparatedGrades(PHASE8_SEPARATED_GRADES, 'PRIMARY', 'FEMALE').length, 6);
  assert.equal(filterSeparatedGrades(PHASE8_SEPARATED_GRADES, 'COLLEGE', 'MIXED').length, 5);
  assert.equal(filterSeparatedGrades(PHASE8_SEPARATED_GRADES, 'POSTGRAD', 'MIXED').length, 3);
});

test('Phase 8 migration 0003, seed_tenant.py, importer, finance GL/router, and dashboard satisfy all contracts', () => {
  const mig0003 = readWorkspaceFile('backend/alembic_tenant/versions/0003_equity_budget_fx_and_stages.py');
  assert.match(mig0003, /revision: str = "0003_equity_budget_fx_and_stages"/);
  assert.match(mig0003, /down_revision: str \| None = "0001_init_tenant_schema"/);
  for (const tbl of ['CREATE TABLE IF NOT EXISTS fx_rates', 'CREATE TABLE IF NOT EXISTS budget_lines', 'CREATE TABLE IF NOT EXISTS shareholders_equity', 'CREATE TABLE IF NOT EXISTS custodian_clearing_entries']) {
    assert.ok(mig0003.includes(tbl), `Missing DDL in 0003: ${tbl}`);
  }
  assert.match(mig0003, /ALTER TABLE student_invoices/);
  assert.match(mig0003, /ALTER TABLE payment_receipts/);
  assert.match(mig0003, /ALTER TABLE journal_lines/);
  assert.match(mig0003, /ALTER TABLE programs_or_grades/);
  assert.match(mig0003, /ALTER TABLE sections/);

  const seedPy = readWorkspaceFile('backend/seed_tenant.py');
  for (const code of ['"1150"', '"1500"', '"2200"', '"3100"', '"3110"', '"5110"', '"5120"', '"5210"', '"5300"']) {
    assert.ok(seedPy.includes(code), `Missing GL account code ${code} in seed_tenant.py`);
  }

  const importerPy = readWorkspaceFile('backend/scripts/import_budget_xlsx.py');
  assert.match(importerPy, /future-academy-ye/);
  assert.match(importerPy, /530\.000000/);
  assert.match(importerPy, /--dry-run/);
  assert.match(importerPy, /TENANT_DATABASE_URL/);

  const glPy = readWorkspaceFile('backend/app/modules/finance/gl_service.py');
  assert.match(glPy, /async def compute_budget_vs_actual/);
  assert.match(glPy, /base_currency_amount/);
  assert.match(glPy, /CAPEX_OVERRUN/);

  const routerPy = readWorkspaceFile('backend/app/modules/finance/router.py');
  assert.match(routerPy, /@finance_router\.get\("\/reports\/budget-vs-actual"\)/);
  assert.match(routerPy, /@finance_router\.get\("\/equity"\)/);
  assert.match(routerPy, /require_permission\("finance\.gl\.read"\)/);

  const dashboardTsx = readWorkspaceFile('frontend/src/components/dashboard/SchoolAdminDashboard.tsx');
  assert.match(dashboardTsx, /budget_vs_actual/);
  assert.match(dashboardTsx, /shareholders_equity/);
  assert.match(dashboardTsx, /academic_grades/);
  assert.match(dashboardTsx, /var\(--brand-primary\)/);
});
