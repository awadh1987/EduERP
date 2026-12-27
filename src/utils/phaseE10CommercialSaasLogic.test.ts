import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {
  INITIAL_SAAS_COUPONS,
  INITIAL_SAAS_PLANS,
  INITIAL_TENANT_SUBSCRIPTIONS,
  PLATFORM_CNAME_TARGET,
  buildUsageMeterItems,
  calculatePlanAndOverageQuote,
  computePlatformCommercialAnalytics,
  createCheckoutFlightGuard,
  evaluateBillingGateUiGuard,
  isActionAllowedByBillingGate,
  validateCustomDomainFqdn,
  validateExternalDbHostConfig,
  validateSchoolSlug,
} from './phaseE10CommercialSaasLogic';

const ROOT = path.resolve(process.cwd());

test('calculatePlanAndOverageQuote computes base, student/teacher overage, coupons, and 15% VAT accurately', () => {
  const growth = INITIAL_SAAS_PLANS.find((p) => p.code === 'GROWTH')!;
  const launchCoupon = INITIAL_SAAS_COUPONS.find((c) => c.code === 'LAUNCH20')!;
  const ministryCoupon = INITIAL_SAAS_COUPONS.find((c) => c.code === 'MINISTRY50')!;

  // 1,100 students (100 over 1,000 @ $0.50 = $50) + 110 teachers (10 over 100 @ $2.00 = $20)
  // Subtotal = 249 + 70 = 319; 20% off = 63.80; Taxable = 255.20; 15% VAT = 38.28; Total = 293.48
  const qPercent = calculatePlanAndOverageQuote({
    plan: growth,
    activeStudents: 1100,
    activeTeachers: 110,
    coupon: launchCoupon,
  });
  assert.equal(qPercent.overage_students, 100);
  assert.equal(qPercent.overage_teachers, 10);
  assert.equal(qPercent.student_overage_amount, 50);
  assert.equal(qPercent.teacher_overage_amount, 20);
  assert.equal(qPercent.total_overage_amount, 70);
  assert.equal(qPercent.discount_amount, 63.8);
  assert.equal(qPercent.taxable_subtotal, 255.2);
  assert.equal(qPercent.vat_amount, 38.28);
  assert.equal(qPercent.total_due, 293.48);
  assert.equal(qPercent.seat_limit_exceeded_without_overage, false);

  // Fixed coupon ($50 off) on exact base
  const qFixed = calculatePlanAndOverageQuote({
    plan: growth,
    activeStudents: 500,
    activeTeachers: 40,
    coupon: ministryCoupon,
  });
  assert.equal(qFixed.total_overage_amount, 0);
  assert.equal(qFixed.discount_amount, 50);
  assert.equal(qFixed.taxable_subtotal, 199);
  assert.equal(qFixed.vat_amount, 29.85);
  assert.equal(qFixed.total_due, 228.85);

  // STARTER plan has allow_overage_billing=false -> triggers bilingual seat warning above 250 students
  const starter = INITIAL_SAAS_PLANS.find((p) => p.code === 'STARTER')!;
  const qStarterBlocked = calculatePlanAndOverageQuote({
    plan: starter,
    activeStudents: 300,
    activeTeachers: 20,
  });
  assert.equal(qStarterBlocked.seat_limit_exceeded_without_overage, true);
  assert.equal(qStarterBlocked.total_overage_amount, 0);
  assert.ok(qStarterBlocked.warning_en);
  assert.ok(qStarterBlocked.warning_ar);
});

test('evaluateBillingGateUiGuard and isActionAllowedByBillingGate enforce read-only grace while guaranteeing non-lockout for billing & exports', () => {
  const activeGuard = evaluateBillingGateUiGuard('ACTIVE');
  assert.equal(activeGuard.showBanner, false);
  assert.equal(activeGuard.isReadOnlyMode, false);
  assert.equal(isActionAllowedByBillingGate('ACTIVE', 'ERP_WRITE').allowed, true);

  const pastDueGuard = evaluateBillingGateUiGuard('PAST_DUE');
  assert.equal(pastDueGuard.showBanner, true);
  assert.equal(pastDueGuard.severity, 'warning');
  assert.equal(pastDueGuard.canMutateErp, true);
  assert.equal(isActionAllowedByBillingGate('PAST_DUE', 'ERP_WRITE').allowed, true);

  const graceGuard = evaluateBillingGateUiGuard('READ_ONLY_GRACE', '2027-01-03');
  assert.equal(graceGuard.showBanner, true);
  assert.equal(graceGuard.severity, 'critical');
  assert.equal(graceGuard.isReadOnlyMode, true);
  assert.equal(graceGuard.canMutateErp, false);
  assert.equal(isActionAllowedByBillingGate('READ_ONLY_GRACE', 'ERP_WRITE').allowed, false);
  assert.equal(isActionAllowedByBillingGate('READ_ONLY_GRACE', 'ERP_READ').allowed, true);
  assert.equal(isActionAllowedByBillingGate('READ_ONLY_GRACE', 'DATA_EXPORT').allowed, true);
  assert.equal(isActionAllowedByBillingGate('READ_ONLY_GRACE', 'BILLING_PAYMENT').allowed, true);

  const suspendedWrite = isActionAllowedByBillingGate('SUSPENDED', 'ERP_WRITE');
  assert.equal(suspendedWrite.allowed, false);
  assert.ok(suspendedWrite.reasonEn?.includes('HTTP 402'));
  assert.equal(isActionAllowedByBillingGate('SUSPENDED', 'BILLING_PAYMENT').allowed, true);
});

test('validateSchoolSlug and validateCustomDomainFqdn enforce subdomain safety, reserved blocks, and _sec-verify DNS records', () => {
  const okSlug = validateSchoolSlug('Al-Amal-2026', ['alnoor-academy']);
  assert.equal(okSlug.available, true);
  assert.equal(okSlug.slug, 'al-amal-2026');
  assert.equal(okSlug.previewUrl, 'https://al-amal-2026.edu-ye.online');

  const reserved = validateSchoolSlug('super-admin');
  assert.equal(reserved.available, false);
  assert.equal(reserved.reasonCode, 'RESERVED');

  const taken = validateSchoolSlug('alnoor-academy', ['alnoor-academy']);
  assert.equal(taken.available, false);
  assert.equal(taken.reasonCode, 'TAKEN');

  const badFormat = validateSchoolSlug('ab--cd');
  assert.equal(badFormat.available, false);
  assert.equal(badFormat.reasonCode, 'INVALID_FORMAT');

  // Custom domain FQDN checks
  const validDomain = validateCustomDomainFqdn('https://ERP.SchoolName.edu.ye/');
  assert.equal(validDomain.valid, true);
  assert.equal(validDomain.normalizedDomain, 'erp.schoolname.edu.ye');
  assert.equal(validDomain.dnsPreview?.cnameTarget, PLATFORM_CNAME_TARGET);
  assert.equal(validDomain.dnsPreview?.txtHost, '_sec-verify.erp.schoolname.edu.ye');
  assert.ok(validDomain.dnsPreview?.txtValue.startsWith('sec-verify-'));

  const platformDomain = validateCustomDomainFqdn('school.edu-ye.online');
  assert.equal(platformDomain.valid, false);
  assert.equal(platformDomain.reasonCode, 'PLATFORM_DOMAIN_FORBIDDEN');

  const privateHost = validateCustomDomainFqdn('192.168.1.50');
  assert.equal(privateHost.valid, false);
  assert.equal(privateHost.reasonCode, 'PRIVATE_HOST_FORBIDDEN');

  // External DB SSRF & TLS guard
  const ssrfFail = validateExternalDbHostConfig({
    db_host: '169.254.169.254',
    db_port: 5432,
    db_name: 'school_db',
    db_user: 'postgres',
    db_ssl_mode: 'require',
  });
  assert.equal(ssrfFail.valid, false);

  const sslFail = validateExternalDbHostConfig({
    db_host: 'pg.schoolname.edu.ye',
    db_port: 5432,
    db_name: 'school_db',
    db_user: 'school_owner',
    db_ssl_mode: 'disable',
  });
  assert.equal(sslFail.valid, false);

  const dbOk = validateExternalDbHostConfig({
    db_host: 'pg.schoolname.edu.ye',
    db_port: 5432,
    db_name: 'school_db',
    db_user: 'school_owner',
    db_ssl_mode: 'verify-full',
  });
  assert.equal(dbOk.valid, true);
});

test('createCheckoutFlightGuard enforces single-flight locking, post-settle cooldown, and fresh UUIDv4 Idempotency-Keys', async () => {
  let fakeNow = 10_000;
  const guard = createCheckoutFlightGuard({ cooldownMs: 350, now: () => fakeNow });

  let resolveFirst!: (val: string) => void;
  const firstPromise = guard.submitCheckout(
    () =>
      new Promise<string>((resolve) => {
        resolveFirst = resolve;
      }),
  );

  // Locked while in-flight -> duplicate click MUST be ignored
  assert.equal(guard.isLocked(), true);
  const dupDuringFlight = await guard.submitCheckout(() => 'SHOULD_NOT_RUN');
  assert.equal(dupDuringFlight.accepted, false);
  assert.equal(dupDuringFlight.idempotencyKey, null);

  resolveFirst('CHECKOUT_1_OK');
  const firstRes = await firstPromise;
  assert.equal(firstRes.accepted, true);
  assert.equal(firstRes.value, 'CHECKOUT_1_OK');
  assert.match(
    firstRes.idempotencyKey || '',
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
  );

  // Still locked inside 350ms cooldown window
  fakeNow += 150;
  const dupDuringCooldown = await guard.submitCheckout(() => 'SHOULD_NOT_RUN_COOLDOWN');
  assert.equal(dupDuringCooldown.accepted, false);

  // Accepted after cooldown with a distinct UUIDv4 Idempotency-Key
  fakeNow += 300;
  const secondRes = await guard.submitCheckout(() => 'CHECKOUT_2_OK');
  assert.equal(secondRes.accepted, true);
  assert.equal(secondRes.value, 'CHECKOUT_2_OK');
  assert.notEqual(secondRes.idempotencyKey, firstRes.idempotencyKey);
  assert.equal(guard.getIssuedIdempotencyKeys().length, 2);
});

test('Usage metering, Super Admin MRR/ARR analytics, and Phase E10.4 src/ vs frontend/ files maintain zero legacy brand refs', () => {
  const analytics = computePlatformCommercialAnalytics(
    INITIAL_TENANT_SUBSCRIPTIONS,
    INITIAL_SAAS_PLANS,
  );
  assert.ok(analytics.mrrUsd > 0);
  assert.equal(analytics.arrUsd, Math.round((analytics.mrrUsd * 12 + Number.EPSILON) * 100) / 100);
  assert.ok(analytics.totalActiveStudents > 4000);
  assert.ok(analytics.pastDueOrGraceTenants >= 1);

  const alnoorSub = INITIAL_TENANT_SUBSCRIPTIONS.find((s) => s.tenant_slug === 'alnoor-academy')!;
  const growthPlan = INITIAL_SAAS_PLANS.find((p) => p.code === 'GROWTH')!;
  const meters = buildUsageMeterItems(alnoorSub, growthPlan);
  assert.equal(meters.length, 4);
  assert.equal(meters.find((m) => m.key === 'students')?.severity, 'exceeded');

  const phaseE104Files = [
    'src/utils/phaseE10CommercialSaasLogic.ts',
    'src/components/erp/SchoolSelfRegistrationWizard.tsx',
    'src/components/erp/SuperAdminCommercialConsole.tsx',
    'src/components/erp/TenantBillingInfraHub.tsx',
    'src/components/erp/PortalPaymentsAndPayoutsPanel.tsx',
    'frontend/src/lib/phaseE10CommercialApi.ts',
    'frontend/src/app/register-school/page.tsx',
    'frontend/src/components/public/SchoolSelfRegistrationWizard.tsx',
    'frontend/src/components/super-admin/SuperAdminCommercialConsole.tsx',
    'frontend/src/components/dashboard/TenantBillingInfraHub.tsx',
    'frontend/src/components/portal/PortalPaymentsAndPayoutsPanel.tsx',
  ];
  for (const rel of phaseE104Files) {
    const abs = path.join(ROOT, rel);
    assert.ok(fs.existsSync(abs), `Missing Phase E10.4 file: ${rel}`);
    const content = fs.readFileSync(abs, 'utf-8');
    assert.equal(
      content.toLowerCase().includes('oxengl'),
      false,
      `Forbidden legacy brand string found in ${rel}`,
    );
  }
});
