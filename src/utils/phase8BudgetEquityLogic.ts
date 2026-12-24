export type BudgetPeriodScope = 'ANNUAL' | 'H1' | 'H2';
export type DisplayCurrency = 'YER' | 'USD';
export type BudgetCostClass = 'REVENUE' | 'OPEX' | 'CAPEX';
export type EducationStageCode =
  | 'PRE_K'
  | 'PRIMARY'
  | 'PREP'
  | 'SECONDARY'
  | 'COLLEGE'
  | 'POSTGRAD';
export type SectionGenderScope = 'MALE' | 'FEMALE' | 'MIXED';

export interface BudgetLineRow {
  glCode: string;
  category: string;
  labelEn: string;
  labelAr: string;
  costClass: BudgetCostClass;
  h1PlannedYer: number;
  h1ActualYer: number;
  h2PlannedYer: number;
  h2ActualYer: number;
}

export interface BudgetVarianceWarning {
  glCode: string;
  costClass: BudgetCostClass;
  severity: 'WARNING' | 'CRITICAL';
  labelEn: string;
  labelAr: string;
  varianceYer: number;
  varianceUsd: number;
  variancePct: number;
}

export interface ShareholderRow {
  partnerCode: string;
  nameEn: string;
  nameAr: string;
  roleType: string;
  shares: number;
  capitalYer: number;
  ownershipPct: number;
  glAccountCode: string;
  status: 'ACTIVE' | 'PENDING' | 'SETTLED';
}

export interface CustodianClearingRow {
  id: string;
  entryCode: string;
  partnerCode: string;
  nameEn: string;
  nameAr: string;
  holdingYer: number;
  settledYer: number;
  status: 'OPEN' | 'PARTIAL' | 'SETTLED';
  glAccountCode: string;
}

export interface SeparatedGradeSectionRow {
  seq: number;
  stageCode: EducationStageCode;
  levelType: 'K12_GRADE' | 'COLLEGE_PROGRAM';
  gradeCode: string;
  nameEn: string;
  nameAr: string;
  sectionCode: string;
  sectionName: string;
  genderScope: SectionGenderScope;
}

export const PHASE8_LOCKED_FX_RATE = 530;

export const PHASE8_BUDGET_LINES: BudgetLineRow[] = [
  {
    glCode: '4100',
    category: 'TUITION_REVENUE',
    labelEn: 'Tuition Revenue (Stepped H1/H2)',
    labelAr: 'إيرادات الرسوم الدراسية (فصل 1 و 2)',
    costClass: 'REVENUE',
    h1PlannedYer: 20400000,
    h1ActualYer: 19650000,
    h2PlannedYer: 15600000,
    h2ActualYer: 14820000,
  },
  {
    glCode: '5400',
    category: 'OPERATING_EXPENSE',
    labelEn: 'Rent, Utilities & Campus Maintenance',
    labelAr: 'الإيجار والكهرباء وصيانة المباني',
    costClass: 'OPEX',
    h1PlannedYer: 2880000,
    h1ActualYer: 2940000,
    h2PlannedYer: 2880000,
    h2ActualYer: 2790000,
  },
  {
    glCode: '5210',
    category: 'OPERATING_EXPENSE',
    labelEn: 'Taxes, Zakat & Licensing',
    labelAr: 'الضرائب والزكاة والتراخيص',
    costClass: 'OPEX',
    h1PlannedYer: 1017500,
    h1ActualYer: 1017500,
    h2PlannedYer: 1017500,
    h2ActualYer: 1017500,
  },
  {
    glCode: '5200',
    category: 'PAYROLL_WAGES',
    labelEn: 'Academic & Admin Salaries',
    labelAr: 'رواتب الكادر التعليمي والإداري',
    costClass: 'OPEX',
    h1PlannedYer: 2700000,
    h1ActualYer: 2700000,
    h2PlannedYer: 2700000,
    h2ActualYer: 2680000,
  },
  {
    glCode: '5110',
    category: 'PAYROLL_WAGES',
    labelEn: 'Bus Drivers Wages',
    labelAr: 'أجور سائقي الحافلات',
    costClass: 'OPEX',
    h1PlannedYer: 720000,
    h1ActualYer: 720000,
    h2PlannedYer: 480000,
    h2ActualYer: 480000,
  },
  {
    glCode: '5120',
    category: 'PAYROLL_WAGES',
    labelEn: 'Daily Laborers & Incentives',
    labelAr: 'أجور العمال اليوميين والحوافز',
    costClass: 'OPEX',
    h1PlannedYer: 305000,
    h1ActualYer: 342000,
    h2PlannedYer: 305000,
    h2ActualYer: 318000,
  },
  {
    glCode: '5300',
    category: 'PURCHASES_EQUIPMENT',
    labelEn: 'Consumables, Stationery & Spares',
    labelAr: 'القرطاسية والمستلزمات وقطع الغيار',
    costClass: 'OPEX',
    h1PlannedYer: 945000,
    h1ActualYer: 910000,
    h2PlannedYer: 945000,
    h2ActualYer: 925000,
  },
  {
    glCode: '1500',
    category: 'PURCHASES_EQUIPMENT',
    labelEn: 'Fixed Assets — IT, Printers & Phones',
    labelAr: 'أصول ثابتة — أجهزة حاسوب وطابعات وهواتف',
    costClass: 'CAPEX',
    h1PlannedYer: 1450000,
    h1ActualYer: 1680000,
    h2PlannedYer: 750000,
    h2ActualYer: 820000,
  },
];

export const PHASE8_SHAREHOLDERS: ShareholderRow[] = [
  { partnerCode: 'PRT-01', nameEn: 'Sheikh Khalid Al-Mansoor', nameAr: 'الشيخ خالد المنصور', roleType: 'FOUNDER', shares: 10, capitalYer: 9884500, ownershipPct: 25.0, glAccountCode: '3100', status: 'ACTIVE' },
  { partnerCode: 'PRT-02', nameEn: 'Dr. Tariq Al-Haddad', nameAr: 'د. طارق الحداد', roleType: 'MANAGING_PARTNER', shares: 8, capitalYer: 7907600, ownershipPct: 20.0, glAccountCode: '3100', status: 'ACTIVE' },
  { partnerCode: 'PRT-03', nameEn: 'Eng. Rami Al-Sadiq', nameAr: 'م. رامي الصادق', roleType: 'CUSTODIAN_PARTNER', shares: 6, capitalYer: 5930700, ownershipPct: 15.0, glAccountCode: '3100', status: 'ACTIVE' },
  { partnerCode: 'PRT-04', nameEn: 'Ms. Huda Al-Sharif', nameAr: 'أ. هدى الشريف', roleType: 'CUSTODIAN_PARTNER', shares: 5, capitalYer: 4942250, ownershipPct: 12.5, glAccountCode: '3100', status: 'ACTIVE' },
  { partnerCode: 'PRT-05', nameEn: 'Dr. Nadia Al-Ghamdi', nameAr: 'د. نادية الغامدي', roleType: 'INVESTOR', shares: 4, capitalYer: 3953800, ownershipPct: 10.0, glAccountCode: '3100', status: 'ACTIVE' },
  { partnerCode: 'PRT-06', nameEn: 'Mr. Faisal Al-Harbi', nameAr: 'أ. فيصل الحربي', roleType: 'INVESTOR', shares: 4, capitalYer: 3953800, ownershipPct: 10.0, glAccountCode: '3100', status: 'ACTIVE' },
  { partnerCode: 'PRT-07', nameEn: 'Al-Noor Endowment Fund', nameAr: 'صندوق النور الوقفي', roleType: 'INSTITUTIONAL', shares: 3, capitalYer: 2965350, ownershipPct: 7.5, glAccountCode: '3100', status: 'ACTIVE' },
];

export const INITIAL_CUSTODIAN_CLEARING: CustodianClearingRow[] = [
  {
    id: 'cc-1',
    entryCode: 'CC-2026-001',
    partnerCode: 'PRT-03',
    nameEn: 'Eng. Rami Al-Sadiq (Boys Campus Collections)',
    nameAr: 'م. رامي الصادق (تحصيلات فرع البنين)',
    holdingYer: 4500000,
    settledYer: 0,
    status: 'OPEN',
    glAccountCode: '1150',
  },
  {
    id: 'cc-2',
    entryCode: 'CC-2026-002',
    partnerCode: 'PRT-04',
    nameEn: 'Ms. Huda Al-Sharif (Girls Campus Collections)',
    nameAr: 'أ. هدى الشريف (تحصيلات فرع البنات)',
    holdingYer: 3300000,
    settledYer: 0,
    status: 'OPEN',
    glAccountCode: '1150',
  },
];

export const PHASE8_SEPARATED_GRADES: SeparatedGradeSectionRow[] = [
  { seq: 1, stageCode: 'PRE_K', levelType: 'K12_GRADE', gradeCode: 'PRE0', nameEn: 'Pre-0 / Nursery', nameAr: 'تمهيدي مبكر / حضانة', sectionCode: 'PRE0-A', sectionName: 'PRE0-A', genderScope: 'MIXED' },
  { seq: 2, stageCode: 'PRE_K', levelType: 'K12_GRADE', gradeCode: 'KG1', nameEn: 'Kindergarten 1', nameAr: 'روضة 1 (KG1)', sectionCode: 'KG1-A', sectionName: 'KG1-A', genderScope: 'MIXED' },
  { seq: 3, stageCode: 'PRE_K', levelType: 'K12_GRADE', gradeCode: 'KG2', nameEn: 'Kindergarten 2', nameAr: 'روضة 2 (KG2)', sectionCode: 'KG2-A', sectionName: 'KG2-A', genderScope: 'MIXED' },
  ...[
    { seq: 4, stageCode: 'PRIMARY' as const, num: 1, nameEn: 'Grade 1 Primary', nameAr: 'الصف الأول ابتدائي' },
    { seq: 5, stageCode: 'PRIMARY' as const, num: 2, nameEn: 'Grade 2 Primary', nameAr: 'الصف الثاني ابتدائي' },
    { seq: 6, stageCode: 'PRIMARY' as const, num: 3, nameEn: 'Grade 3 Primary', nameAr: 'الصف الثالث ابتدائي' },
    { seq: 7, stageCode: 'PRIMARY' as const, num: 4, nameEn: 'Grade 4 Primary', nameAr: 'الصف الرابع ابتدائي' },
    { seq: 8, stageCode: 'PRIMARY' as const, num: 5, nameEn: 'Grade 5 Primary', nameAr: 'الصف الخامس ابتدائي' },
    { seq: 9, stageCode: 'PRIMARY' as const, num: 6, nameEn: 'Grade 6 Primary', nameAr: 'الصف السادس ابتدائي' },
    { seq: 10, stageCode: 'PREP' as const, num: 7, nameEn: 'Grade 7 Preparatory', nameAr: 'الصف السابع إعدادي' },
    { seq: 11, stageCode: 'PREP' as const, num: 8, nameEn: 'Grade 8 Preparatory', nameAr: 'الصف الثامن إعدادي' },
    { seq: 12, stageCode: 'PREP' as const, num: 9, nameEn: 'Grade 9 Preparatory', nameAr: 'الصف التاسع إعدادي' },
    { seq: 13, stageCode: 'SECONDARY' as const, num: 10, nameEn: 'Grade 10 Secondary', nameAr: 'الصف الأول ثانوي' },
    { seq: 14, stageCode: 'SECONDARY' as const, num: 11, nameEn: 'Grade 11 Secondary', nameAr: 'الصف الثاني ثانوي' },
    { seq: 15, stageCode: 'SECONDARY' as const, num: 12, nameEn: 'Grade 12 Secondary', nameAr: 'الصف الثالث ثانوي' },
  ].flatMap((g) => [
    { seq: g.seq, stageCode: g.stageCode, levelType: 'K12_GRADE' as const, gradeCode: `G${g.num}`, nameEn: g.nameEn, nameAr: g.nameAr, sectionCode: `${g.num}-A`, sectionName: `${g.num}-A (Boys)`, genderScope: 'MALE' as const },
    { seq: g.seq, stageCode: g.stageCode, levelType: 'K12_GRADE' as const, gradeCode: `G${g.num}`, nameEn: g.nameEn, nameAr: g.nameAr, sectionCode: `${g.num}-B`, sectionName: `${g.num}-B (Girls)`, genderScope: 'FEMALE' as const },
  ]),
  { seq: 16, stageCode: 'COLLEGE', levelType: 'COLLEGE_PROGRAM', gradeCode: 'COL-FOUND', nameEn: 'Foundation Year', nameAr: 'السنة التمهيدية / الدبلوم', sectionCode: 'FOUND-A', sectionName: 'FOUND-A', genderScope: 'MIXED' },
  { seq: 17, stageCode: 'COLLEGE', levelType: 'COLLEGE_PROGRAM', gradeCode: 'COL-Y1', nameEn: 'College Year 1 (Freshman)', nameAr: 'بكالوريوس — سنة أولى', sectionCode: 'Y1-A', sectionName: 'Y1-A', genderScope: 'MIXED' },
  { seq: 18, stageCode: 'COLLEGE', levelType: 'COLLEGE_PROGRAM', gradeCode: 'COL-Y2', nameEn: 'College Year 2 (Sophomore)', nameAr: 'بكالوريوس — سنة ثانية', sectionCode: 'Y2-A', sectionName: 'Y2-A', genderScope: 'MIXED' },
  { seq: 19, stageCode: 'COLLEGE', levelType: 'COLLEGE_PROGRAM', gradeCode: 'COL-Y3', nameEn: 'College Year 3 (Junior)', nameAr: 'بكالوريوس — سنة ثالثة', sectionCode: 'Y3-A', sectionName: 'Y3-A', genderScope: 'MIXED' },
  { seq: 20, stageCode: 'COLLEGE', levelType: 'COLLEGE_PROGRAM', gradeCode: 'COL-Y4', nameEn: 'College Year 4 (Senior)', nameAr: 'بكالوريوس — سنة رابعة', sectionCode: 'Y4-A', sectionName: 'Y4-A', genderScope: 'MIXED' },
  { seq: 21, stageCode: 'POSTGRAD', levelType: 'COLLEGE_PROGRAM', gradeCode: 'PG-DIP', nameEn: 'Higher Diploma', nameAr: 'الدبلوم العالي', sectionCode: 'PGDIP-A', sectionName: 'PGDIP-A', genderScope: 'MIXED' },
  { seq: 22, stageCode: 'POSTGRAD', levelType: 'COLLEGE_PROGRAM', gradeCode: 'PG-MSC', nameEn: "Master's Program (MSc)", nameAr: 'برنامج الماجستير', sectionCode: 'MSC-A', sectionName: 'MSC-A', genderScope: 'MIXED' },
  { seq: 23, stageCode: 'POSTGRAD', levelType: 'COLLEGE_PROGRAM', gradeCode: 'PG-PHD', nameEn: 'Doctoral Program (PhD)', nameAr: 'برنامج الدكتوراه', sectionCode: 'PHD-A', sectionName: 'PHD-A', genderScope: 'MIXED' },
];

export function convertYerToUsd(amountYer: number, fxRate: number = PHASE8_LOCKED_FX_RATE): number {
  if (fxRate <= 0) throw new Error('FX rate must be positive');
  return Number((amountYer / fxRate).toFixed(2));
}

export function formatPhase8Currency(
  amountYer: number,
  currency: DisplayCurrency,
  fxRate: number = PHASE8_LOCKED_FX_RATE,
): string {
  if (currency === 'USD') {
    return `$${convertYerToUsd(amountYer, fxRate).toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }
  return `${Math.round(amountYer).toLocaleString('en-US')} YER`;
}

export function evaluateBudgetVsActual(
  lines: BudgetLineRow[],
  period: BudgetPeriodScope,
  fxRate: number = PHASE8_LOCKED_FX_RATE,
) {
  const getPlanned = (row: BudgetLineRow) =>
    period === 'H1' ? row.h1PlannedYer : period === 'H2' ? row.h2PlannedYer : row.h1PlannedYer + row.h2PlannedYer;
  const getActual = (row: BudgetLineRow) =>
    period === 'H1' ? row.h1ActualYer : period === 'H2' ? row.h2ActualYer : row.h1ActualYer + row.h2ActualYer;

  let revenuePlannedYer = 0;
  let revenueActualYer = 0;
  let opexPlannedYer = 0;
  let opexActualYer = 0;
  let capexPlannedYer = 0;
  let capexActualYer = 0;
  const warnings: BudgetVarianceWarning[] = [];

  const rows = lines.map((line) => {
    const plannedYer = getPlanned(line);
    const actualYer = getActual(line);
    const varianceYer = actualYer - plannedYer;
    const variancePct = plannedYer > 0 ? Number(((varianceYer / plannedYer) * 100).toFixed(2)) : 0;

    if (line.costClass === 'REVENUE') {
      revenuePlannedYer += plannedYer;
      revenueActualYer += actualYer;
    } else if (line.costClass === 'CAPEX') {
      capexPlannedYer += plannedYer;
      capexActualYer += actualYer;
    } else {
      opexPlannedYer += plannedYer;
      opexActualYer += actualYer;
    }

    if (line.costClass !== 'REVENUE' && actualYer > plannedYer && plannedYer > 0) {
      warnings.push({
        glCode: line.glCode,
        costClass: line.costClass,
        severity: variancePct >= 10 ? 'CRITICAL' : 'WARNING',
        labelEn: line.labelEn,
        labelAr: line.labelAr,
        varianceYer,
        varianceUsd: convertYerToUsd(varianceYer, fxRate),
        variancePct,
      });
    }

    return {
      ...line,
      plannedYer,
      actualYer,
      varianceYer,
      variancePct,
    };
  });

  const totalOutflowsPlannedYer = opexPlannedYer + capexPlannedYer;
  const totalOutflowsActualYer = opexActualYer + capexActualYer;

  return {
    period,
    fxRate,
    revenuePlannedYer,
    revenueActualYer,
    opexPlannedYer,
    opexActualYer,
    capexPlannedYer,
    capexActualYer,
    totalOutflowsPlannedYer,
    totalOutflowsActualYer,
    netSurplusPlannedYer: revenuePlannedYer - totalOutflowsPlannedYer,
    netSurplusActualYer: revenueActualYer - totalOutflowsActualYer,
    rows,
    warnings,
  };
}

export function settleCustodianClearingEntry(
  entries: CustodianClearingRow[],
  entryId: string,
): CustodianClearingRow[] {
  return entries.map((e) =>
    e.id === entryId ? { ...e, settledYer: e.holdingYer, status: 'SETTLED' } : e,
  );
}

export function filterSeparatedGrades(
  rows: SeparatedGradeSectionRow[],
  stage: 'ALL' | EducationStageCode,
  gender: 'ALL' | SectionGenderScope,
): SeparatedGradeSectionRow[] {
  return rows.filter(
    (row) =>
      (stage === 'ALL' || row.stageCode === stage) &&
      (gender === 'ALL' || row.genderScope === gender),
  );
}
