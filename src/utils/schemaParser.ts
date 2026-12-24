export interface ParsedColumn {
  name: string;
  dataType: string;
  nullable: boolean;
  isPrimaryKey: boolean;
  isUnique: boolean;
  references: string | null;
  defaultValue: string | null;
}

export interface ParsedTable {
  name: string;
  plane: 'control' | 'tenant';
  domain: string;
  columns: ParsedColumn[];
  constraints: string[];
  rawSql: string;
}

export interface ParsedTrigger {
  name: string;
  table: string;
  timing: string;
  functionName: string;
}

export interface ParsedSchema {
  tables: ParsedTable[];
  indexes: string[];
  triggers: ParsedTrigger[];
  functions: string[];
}

export interface TenantRecord {
  id: string;
  slug: string;
  customDomain: string | null;
  nameEn: string;
  nameAr: string;
  institutionType: 'K12' | 'COLLEGE' | 'MULTI_CAMPUS';
  institutionSector: 'PRIVATE' | 'PUBLIC';
  deploymentMode: 'CLOUD' | 'SELF_HOSTED' | 'HYBRID_EDGE';
  dbProvisioningMode: 'MANAGED_CLUSTER' | 'EXTERNAL_DEDICATED';
  dbHost: string;
  dbPort: number;
  dbName: string;
  dbSslMode: 'disable' | 'allow' | 'prefer' | 'require' | 'verify-ca' | 'verify-full';
  status: 'ACTIVE' | 'SUSPENDED' | 'PROVISIONING';
  hidePlatformBranding: boolean;
  storageQuotaMb: number;
  defaultLocale: 'ar' | 'en';
  currencyCode: string;
  schemaVersion: string;
}

export interface TenantFormInput {
  slug: string;
  customDomain: string;
  nameEn: string;
  nameAr: string;
  institutionType: 'K12' | 'COLLEGE' | 'MULTI_CAMPUS';
  institutionSector: 'PRIVATE' | 'PUBLIC';
  deploymentMode: 'CLOUD' | 'SELF_HOSTED' | 'HYBRID_EDGE';
  useExternalDb: boolean;
  extDbHost: string;
  extDbPort: number;
  extDbName: string;
  extDbUser: string;
  extDbSslMode: 'disable' | 'allow' | 'prefer' | 'require' | 'verify-ca' | 'verify-full';
  hidePlatformBranding: boolean;
  storageQuotaMb: number;
  defaultLocale: 'ar' | 'en';
  currencyCode: string;
}

const TENANT_DOMAIN_MAP: Record<string, string> = {
  campuses: 'Campuses & Branding',
  school_branding_settings: 'Campuses & Branding',
  users: 'RBAC & Identity',
  roles: 'RBAC & Identity',
  role_permissions: 'RBAC & Identity',
  user_role_assignments: 'RBAC & Identity',
  academic_years: 'Admissions & SIS',
  academic_terms: 'Admissions & SIS',
  programs_or_grades: 'Admissions & SIS',
  sections: 'Admissions & SIS',
  guardians: 'Admissions & SIS',
  admission_applications: 'Admissions & SIS',
  students: 'Admissions & SIS',
  student_guardians: 'Admissions & SIS',
  student_enrollments: 'Admissions & SIS',
  student_transfers: 'Admissions & SIS',
  subjects_courses: 'Academics & LMS',
  timetable_slots: 'Academics & LMS',
  lesson_plans: 'Academics & LMS',
  exams: 'Academics & LMS',
  exam_results: 'Academics & LMS',
  lms_activities: 'Academics & LMS',
  lms_submissions: 'Academics & LMS',
  student_attendance: 'Attendance & Behavior',
  behavior_logs: 'Attendance & Behavior',
  gl_accounts: 'Double-Entry GL',
  journal_entries: 'Double-Entry GL',
  journal_lines: 'Double-Entry GL',
  fee_structures: 'Tuition & Grants',
  fee_installment_schedules: 'Tuition & Grants',
  scholarships_and_grants: 'Tuition & Grants',
  student_invoices: 'Tuition & Grants',
  payment_receipts: 'Tuition & Grants',
  staff_profiles: 'HR & Payroll',
  staff_attendance: 'HR & Payroll',
  staff_leaves: 'HR & Payroll',
  payroll_runs: 'HR & Payroll',
  payroll_items: 'HR & Payroll',
  transport_routes: 'Transport & Fleet',
  student_transport_assignments: 'Transport & Fleet',
  transport_boarding_logs: 'Transport & Fleet',
  inventory_items: 'Library & Inventory',
  library_loans: 'Library & Inventory',
  inventory_transactions: 'Library & Inventory',
  outbox_sync_events: 'Edge Outbox Sync',
  processed_sync_events: 'Edge Outbox Sync',
  communication_channels: 'CMS, Comms & Audit',
  communication_templates: 'CMS, Comms & Audit',
  notification_outbox: 'CMS, Comms & Audit',
  school_landing_pages: 'CMS, Comms & Audit',
  media_assets: 'CMS, Comms & Audit',
  approval_requests: 'CMS, Comms & Audit',
  audit_logs: 'CMS, Comms & Audit',
};

const CONTROL_DOMAIN_MAP: Record<string, string> = {
  public_districts: 'Ministry & Governance',
  tenants: 'Tenant Registry & Routing',
  tenant_subscriptions: 'SaaS Billing & Quotas',
  global_user_directory: 'Identity & SSO',
  platform_users: 'Identity & SSO',
  edge_sync_nodes: 'Hybrid Edge Sync',
  tenant_migrations: 'Fleet Migrations',
  platform_audit_logs: 'Immutable Security Audit',
};

function splitTopLevelCommas(body: string): string[] {
  const parts: string[] = [];
  let current = '';
  let depth = 0;
  let inSingleQuote = false;

  for (let i = 0; i < body.length; i += 1) {
    const ch = body[i];
    if (ch === "'" && body[i - 1] !== '\\') {
      inSingleQuote = !inSingleQuote;
      current += ch;
      continue;
    }
    if (!inSingleQuote) {
      if (ch === '(') depth += 1;
      else if (ch === ')') depth = Math.max(0, depth - 1);
      else if (ch === ',' && depth === 0) {
        parts.push(current.trim());
        current = '';
        continue;
      }
    }
    current += ch;
  }

  if (current.trim()) {
    parts.push(current.trim());
  }
  return parts;
}

function stripSqlComments(sqlBlock: string): string {
  return sqlBlock
    .split('\n')
    .map((line) => {
      let inQuote = false;
      for (let i = 0; i < line.length - 1; i += 1) {
        if (line[i] === "'") inQuote = !inQuote;
        if (!inQuote && line[i] === '-' && line[i + 1] === '-') {
          return line.slice(0, i);
        }
      }
      return line;
    })
    .join('\n');
}

function parseTableBody(
  name: string,
  body: string,
  plane: 'control' | 'tenant',
  rawSql: string,
): ParsedTable {
  const cleaned = stripSqlComments(body);
  const items = splitTopLevelCommas(cleaned);
  const columns: ParsedColumn[] = [];
  const constraints: string[] = [];

  for (const item of items) {
    const collapsed = item.replace(/\s+/g, ' ').trim();
    if (!collapsed) continue;

    if (/^(PRIMARY KEY|UNIQUE|CHECK|FOREIGN KEY|CONSTRAINT)\b/i.test(collapsed)) {
      constraints.push(collapsed);
      continue;
    }

    const colMatch = collapsed.match(
      /^([a-zA-Z_][a-zA-Z0-9_]*)\s+([A-Z0-9_]+(?:\s*\([^)]+\))?)\s*(.*)$/i,
    );
    if (!colMatch) continue;

    const [, colName, rawType, rest] = colMatch;
    const upperRest = rest.toUpperCase();
    const refMatch = rest.match(/REFERENCES\s+([a-zA-Z_][a-zA-Z0-9_]*\s*\([^)]+\))/i);
    const defaultMatch = rest.match(
      /DEFAULT\s+((?:'[^']*'(?:::[a-z]+)?)|(?:[A-Za-z0-9_().]+))/i,
    );

    columns.push({
      name: colName,
      dataType: rawType.toUpperCase(),
      nullable: !upperRest.includes('NOT NULL') && !upperRest.includes('PRIMARY KEY'),
      isPrimaryKey: upperRest.includes('PRIMARY KEY'),
      isUnique: upperRest.includes('UNIQUE'),
      references: refMatch ? refMatch[1].replace(/\s+/g, '') : null,
      defaultValue: defaultMatch ? defaultMatch[1] : null,
    });
  }

  const domainMap = plane === 'control' ? CONTROL_DOMAIN_MAP : TENANT_DOMAIN_MAP;
  return {
    name,
    plane,
    domain: domainMap[name] ?? (plane === 'control' ? 'Control Plane' : 'Tenant Core'),
    columns,
    constraints,
    rawSql: rawSql.trim(),
  };
}

export function parseAlembicMigrationSql(
  source: string,
  plane: 'control' | 'tenant',
): ParsedSchema {
  const tables: ParsedTable[] = [];
  const indexes: string[] = [];
  const triggers: ParsedTrigger[] = [];
  const functions: string[] = [];

  // Match CREATE TABLE [IF NOT EXISTS] name ( ... ); using balanced parentheses
  const tableHeaderRe = /CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*\(/gi;
  let match: RegExpExecArray | null;
  while ((match = tableHeaderRe.exec(source)) !== null) {
    const tableName = match[1];
    const startIdx = match.index;
    let cursor = tableHeaderRe.lastIndex;
    let depth = 1;
    let inQuote = false;

    while (cursor < source.length && depth > 0) {
      const ch = source[cursor];
      if (ch === "'" && source[cursor - 1] !== '\\') {
        inQuote = !inQuote;
      } else if (!inQuote) {
        if (ch === '(') depth += 1;
        else if (ch === ')') depth -= 1;
      }
      cursor += 1;
    }

    const body = source.slice(tableHeaderRe.lastIndex, cursor - 1);
    const rawSql = source.slice(startIdx, cursor) + ';';
    tables.push(parseTableBody(tableName, body, plane, rawSql));
  }

  const indexRe = /CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z_][a-zA-Z0-9_]*)/gi;
  while ((match = indexRe.exec(source)) !== null) {
    indexes.push(match[1]);
  }

  const fnRe = /CREATE\s+OR\s+REPLACE\s+FUNCTION\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(/gi;
  while ((match = fnRe.exec(source)) !== null) {
    functions.push(match[1]);
  }

  const trgRe =
    /CREATE\s+TRIGGER\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+(BEFORE|AFTER)\s+([A-Z\s]+?)\s+ON\s+([a-zA-Z_][a-zA-Z0-9_]*)[\s\S]*?EXECUTE\s+FUNCTION\s+([a-zA-Z_][a-zA-Z0-9_]*)\(\)/gi;
  while ((match = trgRe.exec(source)) !== null) {
    triggers.push({
      name: match[1],
      timing: `${match[2].toUpperCase()} ${match[3].replace(/\s+/g, ' ').trim()}`,
      table: match[4],
      functionName: match[5],
    });
  }

  return { tables, indexes, triggers, functions };
}

export function extractRegisteredRouters(mainPySource: string): string[] {
  const routers: string[] = [];
  const re = /app\.include_router\(\s*([a-zA-Z_][a-zA-Z0-9_]*)/g;
  let match: RegExpExecArray | null;
  while ((match = re.exec(mainPySource)) !== null) {
    routers.push(match[1]);
  }
  return routers;
}

export function validateTenantForm(
  input: TenantFormInput,
  existingSlugs: string[],
): Record<string, string> {
  const errors: Record<string, string> = {};
  const slug = input.slug.trim().toLowerCase();

  if (!slug) {
    errors.slug = 'Subdomain slug is required.';
  } else if (!/^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/.test(slug)) {
    errors.slug = 'Use 3–63 lowercase letters, numbers, or internal hyphens.';
  } else if (existingSlugs.includes(slug)) {
    errors.slug = `Slug "${slug}" is already registered in Control Plane.`;
  }

  if (input.nameEn.trim().length < 2) {
    errors.nameEn = 'English institution name is required.';
  }
  if (input.nameAr.trim().length < 2) {
    errors.nameAr = 'Arabic institution name is required.';
  }

  const domain = input.customDomain.trim().toLowerCase();
  if (domain && !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/.test(domain)) {
    errors.customDomain = 'Enter a valid FQDN such as erp.school.edu.ye.';
  }

  if (!Number.isFinite(input.storageQuotaMb) || input.storageQuotaMb < 256) {
    errors.storageQuotaMb = 'Storage quota must be at least 256 MB.';
  }

  if (!/^[A-Za-z]{3}$/.test(input.currencyCode.trim())) {
    errors.currencyCode = 'Use a 3-letter ISO currency code (e.g. USD, YER, SAR).';
  }

  if (input.useExternalDb) {
    if (!input.extDbHost.trim()) errors.extDbHost = 'External DB host is required.';
    if (!input.extDbName.trim()) errors.extDbName = 'External DB name is required.';
    if (!input.extDbUser.trim()) errors.extDbUser = 'External DB user is required.';
    if (!Number.isInteger(input.extDbPort) || input.extDbPort < 1 || input.extDbPort > 65535) {
      errors.extDbPort = 'Port must be between 1 and 65535.';
    }
  }

  return errors;
}

export function buildTenantProvisionCommands(tenant: TenantRecord): {
  alembicUpgradeCmd: string;
  seedCmd: string;
  controlInsertSql: string;
} {
  const dbUser =
    tenant.dbProvisioningMode === 'EXTERNAL_DEDICATED'
      ? 'ext_school_user'
      : `usr_${tenant.slug.replace(/-/g, '_')}`;
  const tenantUrl = `postgresql+asyncpg://${dbUser}:<ENCRYPTED_SECRET>@${tenant.dbHost}:${tenant.dbPort}/${tenant.dbName}`;
  const sslFlag =
    tenant.dbSslMode !== 'prefer' ? ` -x db_ssl_mode=${tenant.dbSslMode}` : '';

  const alembicUpgradeCmd = `alembic -c alembic_tenant.ini -x tenant_db_url="${tenantUrl}"${sslFlag} upgrade head`;
  const seedCmd = `python seed_tenant.py "${tenantUrl}"`;
  const customDomainSql = tenant.customDomain ? `'${tenant.customDomain}'` : 'NULL';
  const controlInsertSql = [
    `INSERT INTO tenants (slug, custom_domain, name_en, name_ar, institution_type, institution_sector, db_provisioning_mode, db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode, hide_platform_branding, storage_quota_mb, status)`,
    `VALUES ('${tenant.slug}', ${customDomainSql}, '${tenant.nameEn.replace(/'/g, "''")}', '${tenant.nameAr.replace(/'/g, "''")}', '${tenant.institutionType}', '${tenant.institutionSector}', '${tenant.dbProvisioningMode}', '${tenant.dbHost}', ${tenant.dbPort}, '${tenant.dbName}', '${dbUser}', '<FERNET_AES256_TOKEN>', '${tenant.dbSslMode}', ${tenant.hidePlatformBranding ? 'TRUE' : 'FALSE'}, ${tenant.storageQuotaMb}, '${tenant.status}');`,
  ].join('\n');

  return { alembicUpgradeCmd, seedCmd, controlInsertSql };
}
