# School ERP Seed Data — 2026/2027 (`school_erp_ready_data_2026_2027-v2`)

> **Purpose:** Text-native Markdown conversion of `school_erp_ready_data_2026_2027-v2.xlsx` for **Google AI Studio** (which does not accept binary `.xlsx` uploads). Use this file directly in **Phase 8** to generate Alembic migration `0003_equity_budget_fx_and_stages.py`, seed scripts, and Budget-vs-Actual / Equity UI views.

---

## 0. Tenant Profile & Executive Budget Summary (`00_Executive_Dashboard`)

| Key | Value |
| :--- | :--- |
| **Tenant Slug** | `future-academy-ye` |
| **Institution Type** | `MULTI_CAMPUS` (Pre-0 through Post-College) |
| **Institution Sector** | `PRIVATE` |
| **Default Locale** | `ar` (`dir="rtl"`) / `en` (`dir="ltr"`) |
| **Timezone** | `Asia/Aden` |
| **Base Currency** | `YER` |
| **Reporting Currency** | `USD` |
| **Locked FX Rate Snapshot** | `530.00 YER = 1.00 USD` |
| **Academic Year** | `2026-2027` |

### Annual Budget Totals (Summary)

| Category | Annual (YER) | Annual (USD @ 530) | Notes |
| :--- | ---: | ---: | :--- |
| **Total Partner Capital** | `39,538,000` | `$74,600.00` | 40-share valuation model |
| **Projected Tuition Revenue** | `36,000,000` | `$67,924.53` | H1 + H2 seasonal/gender-segmented |
| **Operating Expenses (OpEx)** | `7,795,000` | `$14,707.55` | Utilities, rent, taxes, Zakat, licenses |
| **Payroll & Wages** | `7,210,000` | `$13,603.77` | Staff, bus drivers, daily labor, incentives |
| **Purchases & Equipment (OpEx/CapEx)** | `4,090,000` | `$7,716.98` | Stationery, spares, IT/printers, phones |
| **Total Projected Outflows** | `19,095,000` | `$36,028.30` | Expenses + Payroll + Purchases |
| **Projected Net Surplus** | `16,905,000` | `$31,896.23` | Revenue − Outflows |

---

## 1. Tenant Chart of Accounts (`01_Tenant_GL_Accounts`)

Maps to `gl_accounts`.

| `code` | `name_en` | `name_ar` | `account_type` | `cost_class` / Notes |
| :--- | :--- | :--- | :--- | :--- |
| `1101` | Cash & Bank | الصندوق والبنك | `ASSET` | Main cashier / bank deposits |
| `1102` | Bank Transfers Clearing | تسوية الحوالات البنكية | `ASSET` | Pending slip verification |
| `1103` | Payment Gateway Clearing | تسوية بوابة الدفع | `ASSET` | Online gateway receipts |
| `1150` | Custodian / Collector Clearing | عُهد المحصلين والوسطاء | `ASSET` | Off-desk cash held by partners/collectors |
| `1200` | Accounts Receivable | الذمم المدينة | `ASSET` | Student/sponsor receivables |
| `1500` | Fixed Assets — IT & Equipment | أصول ثابتة — أجهزة ومعدات | `ASSET` | `CAPEX` (computers, printers, vehicles) |
| `2100` | Payroll Liabilities | التزامات الرواتب | `LIABILITY` | Monthly accrued salaries |
| `2200` | Taxes & Zakat Payable | ضرائب وزكاة مستحقة | `LIABILITY` | Statutory & religious accruals |
| `3100` | Paid-in Partner Capital | رأس المال المدفوع للشركاء | `EQUITY` | Shareholder equity (39,538,000 YER) |
| `4100` | Tuition Revenue | إيرادات الرسوم الدراسية | `REVENUE` | Private school tuition |
| `4200` | Ministry Grant Revenue | إيرادات المنح الحكومية | `REVENUE` | Public school grant funding |
| `5100` | Salaries & Wages Expense | مصروف الرواتب والأجور | `EXPENSE` | `OPEX` (teachers & admin) |
| `5110` | Bus Drivers & Daily Labor Wages | أجور سائقي الباصات والعمال اليوميين | `EXPENSE` | `OPEX` (separate payroll sub-code) |
| `5200` | Operating & Admin Expenses | مصروفات تشغيلية وإدارية | `EXPENSE` | `OPEX` (utilities, rent, licenses) |
| `5210` | Stationery, Supplies & Maintenance | قرطاسية ومستلزمات وصيانة | `EXPENSE` | `OPEX` (consumables & spare parts) |

---

## 2. Separated Education Hierarchy: Pre-0 to Post-College (`02_Academic_Programs_Grades`)

Maps to `programs_or_grades` and `sections` (`sequence_order` `1`–`23`, **35 separated grade/section entries**).

| `seq` | `stage_code` | `level_type` | `grade_code` | `name_en` | `name_ar` | `section_name` | `gender` |
| ---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `PRE_K` | `K12_GRADE` | `PRE0` | Pre-0 / Nursery | تمهيدي مبكر / حضانة | PRE0-A | `MIXED` |
| 2 | `PRE_K` | `K12_GRADE` | `KG1` | Kindergarten 1 | روضة 1 (KG1) | KG1-A | `MIXED` |
| 3 | `PRE_K` | `K12_GRADE` | `KG2` | Kindergarten 2 | روضة 2 (KG2) | KG2-A | `MIXED` |
| 4 | `PRIMARY` | `K12_GRADE` | `G1` | Grade 1 Primary | الصف الأول ابتدائي | 1-A (Boys) / 1-B (Girls) | `MALE` / `FEMALE` |
| 5 | `PRIMARY` | `K12_GRADE` | `G2` | Grade 2 Primary | الصف الثاني ابتدائي | 2-A (Boys) / 2-B (Girls) | `MALE` / `FEMALE` |
| 6 | `PRIMARY` | `K12_GRADE` | `G3` | Grade 3 Primary | الصف الثالث ابتدائي | 3-A (Boys) / 3-B (Girls) | `MALE` / `FEMALE` |
| 7 | `PRIMARY` | `K12_GRADE` | `G4` | Grade 4 Primary | الصف الرابع ابتدائي | 4-A (Boys) / 4-B (Girls) | `MALE` / `FEMALE` |
| 8 | `PRIMARY` | `K12_GRADE` | `G5` | Grade 5 Primary | الصف الخامس ابتدائي | 5-A (Boys) / 5-B (Girls) | `MALE` / `FEMALE` |
| 9 | `PRIMARY` | `K12_GRADE` | `G6` | Grade 6 Primary | الصف السادس ابتدائي | 6-A (Boys) / 6-B (Girls) | `MALE` / `FEMALE` |
| 10 | `PREP` | `K12_GRADE` | `G7` | Grade 7 Preparatory | الصف السابع إعدادي | 7-A (Boys) / 7-B (Girls) | `MALE` / `FEMALE` |
| 11 | `PREP` | `K12_GRADE` | `G8` | Grade 8 Preparatory | الصف الثامن إعدادي | 8-A (Boys) / 8-B (Girls) | `MALE` / `FEMALE` |
| 12 | `PREP` | `K12_GRADE` | `G9` | Grade 9 Preparatory | الصف التاسع إعدادي | 9-A (Boys) / 9-B (Girls) | `MALE` / `FEMALE` |
| 13 | `SECONDARY` | `K12_GRADE` | `G10` | Grade 10 Secondary | الصف الأول ثانوي | 10-A (Boys) / 10-B (Girls) | `MALE` / `FEMALE` |
| 14 | `SECONDARY` | `K12_GRADE` | `G11` | Grade 11 Secondary | الصف الثاني ثانوي | 11-A (Boys) / 11-B (Girls) | `MALE` / `FEMALE` |
| 15 | `SECONDARY` | `K12_GRADE` | `G12` | Grade 12 Secondary | الصف الثالث ثانوي | 12-A (Boys) / 12-B (Girls) | `MALE` / `FEMALE` |
| 16 | `COLLEGE` | `COLLEGE_PROGRAM` | `COL-FOUND` | Foundation Year | السنة التمهيدية / الدبلوم | FOUND-A | `MIXED` |
| 17 | `COLLEGE` | `COLLEGE_PROGRAM` | `COL-Y1` | College Year 1 (Freshman) | بكالوريوس — سنة أولى | Y1-A | `MIXED` |
| 18 | `COLLEGE` | `COLLEGE_PROGRAM` | `COL-Y2` | College Year 2 (Sophomore) | بكالوريوس — سنة ثانية | Y2-A | `MIXED` |
| 19 | `COLLEGE` | `COLLEGE_PROGRAM` | `COL-Y3` | College Year 3 (Junior) | بكالوريوس — سنة ثالثة | Y3-A | `MIXED` |
| 20 | `COLLEGE` | `COLLEGE_PROGRAM` | `COL-Y4` | College Year 4 (Senior) | بكالوريوس — سنة رابعة | Y4-A | `MIXED` |
| 21 | `POSTGRAD` | `COLLEGE_PROGRAM` | `PG-DIP` | Higher Diploma | الدبلوم العالي | PGDIP-A | `MIXED` |
| 22 | `POSTGRAD` | `COLLEGE_PROGRAM` | `PG-MSC` | Master's Program (MSc) | برنامج الماجستير | MSC-A | `MIXED` |
| 23 | `POSTGRAD` | `COLLEGE_PROGRAM` | `PG-PHD` | Doctoral Program (PhD) | برنامج الدكتوراه | PHD-A | `MIXED` |

---

## 3. Shareholders & Custodian Clearing (`03_Shareholders_Equity`)

- **Equity Sub-Ledger (`GL 3100`):** Total Paid-in Partner Capital = **`39,538,000 YER`** (`$74,600.00 USD`), tracked across **7 partners** on a **40-share** valuation model.
- **Custodian / Collector Clearing (`GL 1150`):** Tracks open off-desk cash balances held by individuals/collectors (including sample balances of `4,500,000 YER` and `3,300,000 YER`) until remitted to `GL 1101 Cash & Bank`.

---

## 4. Revenue, OpEx/Payroll/CapEx & Inventory Rules (`04`–`06`)

1. **`budget_lines` Schema Requirements:**
   - Columns: `academic_year_id`, `campus_id`, `gl_account_id`, `cost_class` (`OPEX` | `CAPEX`), `period_half` (`H1` | `H2`), `month_no` (`1`–`12`), `currency_code` (`YER` | `USD`), `fx_rate_used` (`530.00`), `budgeted_amount`, `gender_scope` (`MALE` | `FEMALE` | `ALL`).
2. **Seasonal Tuition Rates:**
   - Support **stepped H1/H2 monthly rates** (e.g., `15,000 YER` vs. `10,000 YER`) and **zero-revenue vacation months**.
3. **Procurement / Inventory Classification:**
   - Map `UNIFORM`, `TEXTBOOK`, `LIBRARY_BOOK`, `STATIONERY`, `SPARE_PARTS` -> `OPEX` (`GL 5210`).
   - Map `IT_EQUIPMENT`, `PRINTER`, `PHONE`, `VEHICLE` -> `CAPEX` (`GL 1500`).
4. **Payroll Sub-Codes:**
   - Standard staff salaries -> `GL 5100`.
   - Bus drivers & daily laborers -> `GL 5110`.
   - Taxes & Zakat accruals -> `GL 2200`.