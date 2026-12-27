import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildIdempotentMutationHeaders,
  createSingleFlightController,
  DEFAULT_PLATFORM_BRANDING,
  INITIAL_PROCESSING_OVERLAY_STATE,
  isDarkTheme,
  normalizeThemeId,
  reduceProcessingOverlayState,
  resolveHostBrandingContext,
  resolveThemeTokens,
  UUID_V4_RE,
  validatePasswordChangePolicy,
  validatePlatformBrandingAssetPath,
} from './phaseE73ThemeAndPrimitivesLogic';

test('glassmorphic multi-theme token resolution supports all 4 glass presets, legacy aliases, and brand harmony', () => {
  assert.equal(normalizeThemeId('obsidian-glass'), 'obsidian-glass');
  assert.equal(normalizeThemeId('crystal-light-glass'), 'crystal-light-glass');
  assert.equal(normalizeThemeId('aurora-slate-glass'), 'aurora-slate-glass');
  assert.equal(normalizeThemeId('pearl-sand-glass'), 'pearl-sand-glass');
  assert.equal(normalizeThemeId('unknown-theme'), 'obsidian-glass');

  // Legacy aliases map cleanly to their glassmorphic upgrades
  assert.equal(normalizeThemeId('obsidian-midnight'), 'obsidian-glass');
  assert.equal(normalizeThemeId('classic-light'), 'crystal-light-glass');
  assert.equal(normalizeThemeId('executive-slate'), 'aurora-slate-glass');
  assert.equal(normalizeThemeId('warm-sand'), 'pearl-sand-glass');

  assert.equal(isDarkTheme('obsidian-glass'), true);
  assert.equal(isDarkTheme('aurora-slate-glass'), true);
  assert.equal(isDarkTheme('crystal-light-glass'), false);
  assert.equal(isDarkTheme('pearl-sand-glass'), false);

  const obsidian = resolveThemeTokens('obsidian-glass', {
    primaryColor: '#1E3A8A',
    secondaryColor: '#0D9488',
    accentColor: '#D97706',
  });
  assert.equal(obsidian['--theme-canvas'], '#070B14');
  assert.equal(obsidian['--glass-bg'], 'rgba(15, 23, 42, 0.62)');
  assert.equal(obsidian['--glass-border'], 'rgba(255, 255, 255, 0.09)');
  assert.match(obsidian['--theme-mesh'], /radial-gradient/);
  assert.match(obsidian['--glass-specular'], /inset 0 1px 0 0/);
  assert.equal(obsidian['--theme-cta-primary'], '#6366F1');
  assert.equal(obsidian['--theme-cta-accent'], '#F97316');
  assert.equal(obsidian['--brand-primary'], '#1E3A8A');

  const crystal = resolveThemeTokens('crystal-light-glass', {
    primaryColor: '#0F766E',
    accentColor: '#EA580C',
  });
  assert.equal(crystal['--theme-canvas'], '#F1F5F9');
  assert.equal(crystal['--glass-bg'], 'rgba(255, 255, 255, 0.72)');
  assert.equal(crystal['--glass-border'], 'rgba(15, 23, 42, 0.08)');
  assert.equal(crystal['--theme-cta-primary'], '#0F766E');
  assert.equal(crystal['--theme-cta-accent'], '#EA580C');
});

test('single-flight controller blocks double-clicks, enforces 350ms cooldown, and attaches UUIDv4 Idempotency-Key', async () => {
  let clock = 1000;
  const controller = createSingleFlightController({
    cooldownMs: 350,
    nowFn: () => clock,
  });

  let resolveFirst!: (value: string) => void;
  const firstPromise = controller.run(
    (ctx) => {
      assert.match(ctx.idempotencyKey, UUID_V4_RE);
      assert.equal(ctx.headers['Idempotency-Key'], ctx.idempotencyKey);
      return new Promise<string>((resolve) => {
        resolveFirst = resolve;
      });
    },
    { method: 'POST' },
  );

  // Rapid second click while in-flight must be blocked immediately
  assert.equal(controller.isBusy(), true);
  const blockedInFlight = await controller.run(() => 'should-not-run', { method: 'POST' });
  assert.equal(blockedInFlight.executed, false);
  if (!blockedInFlight.executed) {
    assert.equal(blockedInFlight.reason, 'IN_FLIGHT');
  }

  // Settle first call at t=1100
  clock = 1100;
  resolveFirst('saved-ok');
  const firstResult = await firstPromise;
  assert.equal(firstResult.executed, true);
  if (firstResult.executed) {
    assert.equal(firstResult.value, 'saved-ok');
    assert.match(firstResult.idempotencyKey, UUID_V4_RE);
  }

  // Click during 350ms post-settle cooldown (t=1300 < 1450) must be blocked
  clock = 1300;
  assert.equal(controller.isCoolingDown(), true);
  const blockedCooldown = await controller.run(() => 'too-fast', { method: 'PATCH' });
  assert.equal(blockedCooldown.executed, false);
  if (!blockedCooldown.executed) {
    assert.equal(blockedCooldown.reason, 'COOLDOWN');
  }

  // After 350ms cooldown (t=1500 >= 1450), next click succeeds with a fresh UUIDv4 key
  clock = 1500;
  assert.equal(controller.isBusy(), false);
  const secondResult = await controller.run(() => 'second-ok', { method: 'DELETE' });
  assert.equal(secondResult.executed, true);
  if (firstResult.executed && secondResult.executed) {
    assert.notEqual(secondResult.idempotencyKey, firstResult.idempotencyKey);
  }

  // GET requests do not auto-attach Idempotency-Key; mutations do
  const getHeaders = buildIdempotentMutationHeaders('GET', { Accept: 'application/json' });
  assert.equal('Idempotency-Key' in getHeaders, false);
  const patchHeaders = buildIdempotentMutationHeaders('PATCH');
  assert.match(patchHeaders['Idempotency-Key'], UUID_V4_RE);
});

test('12-cycle processing overlay reducer manages nested ops and Escape/timeout fallback cleanly', () => {
  let state = INITIAL_PROCESSING_OVERLAY_STATE;
  assert.equal(state.visible, false);

  state = reduceProcessingOverlayState(state, {
    type: 'START',
    messageEn: 'Generating Report PDF...',
    messageAr: 'جاري تجهيز ملف PDF...',
    nowMs: 5000,
  });
  assert.equal(state.visible, true);
  assert.equal(state.activeCount, 1);
  assert.equal(state.messageEn, 'Generating Report PDF...');

  // Nested second async op keeps overlay visible after first finishes
  state = reduceProcessingOverlayState(state, {
    type: 'START',
    messageEn: 'Syncing Records...',
    nowMs: 5100,
  });
  assert.equal(state.activeCount, 2);

  state = reduceProcessingOverlayState(state, { type: 'END' });
  assert.equal(state.visible, true);
  assert.equal(state.activeCount, 1);

  // Escape dismissal hides overlay non-blockingly
  state = reduceProcessingOverlayState(state, { type: 'DISMISS_ESCAPE' });
  assert.equal(state.visible, false);
  assert.equal(state.dismissedByUser, true);

  // Final END resets state cleanly
  state = reduceProcessingOverlayState(state, { type: 'END' });
  assert.equal(state.activeCount, 0);
  assert.equal(state.visible, false);
});

test('host branding resolver strictly isolates Platform vs. Tenant logos, favicons, and manifests', () => {
  const tenant = {
    slug: 'future-academy-ye',
    nameEn: 'Future Model Academy',
    nameAr: 'أكاديمية المستقبل النموذجية',
    logoLightUrl: '/media/future-academy-ye/branding/logo-light.png',
    logoDarkUrl: '/media/future-academy-ye/branding/logo-dark.png',
    faviconUrl: '/media/future-academy-ye/branding/favicon.ico',
    primaryColor: '#1E3A8A',
    accentColor: '#D97706',
  };

  // Super Admin route -> strictly Platform Branding
  const superAdminBrand = resolveHostBrandingContext({
    hostname: 'future-academy-ye.edu-ye.online',
    pathname: '/super-admin',
    isDark: true,
    platform: DEFAULT_PLATFORM_BRANDING,
    tenant,
  });
  assert.equal(superAdminBrand.scope, 'PLATFORM');
  assert.equal(superAdminBrand.logoUrl, DEFAULT_PLATFORM_BRANDING.logoDarkUrl);
  assert.equal(superAdminBrand.faviconUrl, DEFAULT_PLATFORM_BRANDING.faviconUrl);
  assert.equal(superAdminBrand.manifestUrl, '/api/v1/platform/manifest.webmanifest');

  // Root domain -> Platform Branding
  const rootBrand = resolveHostBrandingContext({
    hostname: 'edu-ye.online',
    pathname: '/',
    isDark: false,
    platform: DEFAULT_PLATFORM_BRANDING,
    tenant,
  });
  assert.equal(rootBrand.scope, 'PLATFORM');
  assert.equal(rootBrand.logoUrl, DEFAULT_PLATFORM_BRANDING.logoLightUrl);

  // Tenant subdomain /dashboard -> strictly Tenant Branding
  const tenantBrand = resolveHostBrandingContext({
    hostname: 'future-academy-ye.edu-ye.online',
    pathname: '/dashboard',
    isDark: true,
    platform: DEFAULT_PLATFORM_BRANDING,
    tenant,
  });
  assert.equal(tenantBrand.scope, 'TENANT');
  assert.equal(tenantBrand.logoUrl, '/media/future-academy-ye/branding/logo-dark.png');
  assert.equal(tenantBrand.faviconUrl, '/media/future-academy-ye/branding/favicon.ico');
  assert.equal(tenantBrand.manifestUrl, '/api/v1/branding/manifest.webmanifest');

  // Platform branding asset path confinement check
  assert.equal(validatePlatformBrandingAssetPath('/media/platform/branding/logo-dark.png').ok, true);
  assert.equal(validatePlatformBrandingAssetPath('/media/future-academy-ye/branding/logo.png').ok, false);
  assert.equal(validatePlatformBrandingAssetPath('/media/platform/branding/../secret.png').ok, false);

  // Password policy validation
  assert.equal(
    validatePasswordChangePolicy({
      currentPassword: 'OldPassword#2025',
      newPassword: 'short',
      confirmPassword: 'short',
    }).ok,
    false,
  );
  assert.equal(
    validatePasswordChangePolicy({
      currentPassword: 'OldPassword#2025',
      newPassword: 'NewStrong!Password2026',
      confirmPassword: 'NewStrong!Password2026',
    }).ok,
    true,
  );
});
