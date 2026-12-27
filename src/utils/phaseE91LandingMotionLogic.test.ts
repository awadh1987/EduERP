import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildDefaultPlatformDeck,
  buildDefaultTenantDeck,
  evaluateAutoplayState,
  reorderLandingSlides,
  resolveDirectionalTransition,
  resolveEffectiveTransition,
  shouldEagerLoadSlideMedia,
  validateConfinedLandingMediaUrl,
  validateSafeCtaHref,
  wrapSlideIndex,
} from './phaseE91LandingMotionLogic';

test('Phase E9.1: rejects unsafe cta_href schemes and allows safe routes', () => {
  assert.equal(validateSafeCtaHref('/apply').valid, true);
  assert.equal(validateSafeCtaHref('/login').valid, true);
  assert.equal(validateSafeCtaHref('#admissions').valid, true);
  assert.equal(validateSafeCtaHref('https://edu-ye.online/demo').valid, true);
  assert.equal(validateSafeCtaHref('').valid, true);

  for (const bad of [
    'javascript:alert(1)',
    'JAVASCRIPT:alert(1)',
    'j a v a s c r i p t:alert(1)',
    'vbscript:msgbox(1)',
    'data:text/html,<script>alert(1)</script>',
    '//evil.example.com/phish',
    'file:///etc/passwd',
  ]) {
    assert.equal(validateSafeCtaHref(bad).valid, false, `Expected reject for ${bad}`);
  }
});

test('Phase E9.1: enforces strict /media/platform/landing/ vs /media/{tenant_slug}/landing/ confinement', () => {
  assert.equal(
    validateConfinedLandingMediaUrl('/media/platform/landing/hero.jpg', 'platform').valid,
    true,
  );
  assert.equal(
    validateConfinedLandingMediaUrl('/media/future-academy-ye/landing/campus.mp4', 'tenant', 'future-academy-ye').valid,
    true,
  );
  // Cross-scope & traversal rejected
  assert.equal(
    validateConfinedLandingMediaUrl('/media/platform/landing/hero.jpg', 'tenant', 'future-academy-ye').valid,
    false,
  );
  assert.equal(
    validateConfinedLandingMediaUrl('/media/sanaa-public-01/landing/hero.jpg', 'tenant', 'future-academy-ye').valid,
    false,
  );
  assert.equal(
    validateConfinedLandingMediaUrl('/media/platform/landing/../branding/logo.png', 'platform').valid,
    false,
  );
});

test('Phase E9.1: slide reorder normalizes order indices cleanly and builds bilingual platform & school decks', () => {
  const platformDeck = buildDefaultPlatformDeck();
  assert.equal(platformDeck.slides.length, 4);
  const reordered = reorderLandingSlides(platformDeck.slides, 0, 2);
  assert.equal(reordered[2].id, 'platform-isolation');
  assert.deepEqual(
    reordered.map((s) => s.order),
    [0, 1, 2, 3],
  );

  const pub = buildDefaultTenantDeck('sanaa-public-01', 'PUBLIC', 'Sanaa Public 01', 'صنعاء الحكومية 01');
  assert.equal(pub.slides.length, 3);
  assert.ok(pub.slides.every((s) => s.media_url?.startsWith('/media/sanaa-public-01/landing/')));
});

test('Phase E9.2: wrapSlideIndex wraps forward and backward cleanly across bounds', () => {
  assert.equal(wrapSlideIndex(0, 1, 4), 1);
  assert.equal(wrapSlideIndex(3, 1, 4), 0);
  assert.equal(wrapSlideIndex(0, -1, 4), 3);
  assert.equal(wrapSlideIndex(1, -3, 4), 2);
  assert.equal(wrapSlideIndex(0, 1, 1), 0);
  assert.equal(wrapSlideIndex(0, -1, 0), 0);
});

test('Phase E9.2: RTL transition direction mirroring reverses SLIDE_PUSH, CUBE_3D, and CURTAIN_WIPE vectors', () => {
  const ltrForward = resolveDirectionalTransition('SLIDE_PUSH', 1, false);
  const rtlForward = resolveDirectionalTransition('SLIDE_PUSH', 1, true);
  assert.equal(ltrForward.visualSign, 1);
  assert.equal(rtlForward.visualSign, -1);
  assert.equal(ltrForward.enterTranslateX, '100%');
  assert.equal(rtlForward.enterTranslateX, '-100%');
  assert.equal(ltrForward.cubeEnterRotateY, '68deg');
  assert.equal(rtlForward.cubeEnterRotateY, '-68deg');
  assert.equal(ltrForward.curtainClipFrom, 'inset(0% 0% 0% 100%)');
  assert.equal(rtlForward.curtainClipFrom, 'inset(0% 100% 0% 0%)');

  const rtlPrev = resolveDirectionalTransition('CUBE_3D', -1, true);
  assert.equal(rtlPrev.visualSign, 1);
  assert.equal(rtlPrev.cubeEnterRotateY, '68deg');
});

test('Phase E9.2: autoplay/pause state machine respects tab visibility, user pause, single slide, and reduced motion', () => {
  assert.deepEqual(
    evaluateAutoplayState({
      configAutoPlay: true,
      userPaused: false,
      tabHidden: false,
      reducedMotion: false,
      slideCount: 4,
    }),
    { isPlaying: true, reason: 'ACTIVE' },
  );

  assert.deepEqual(
    evaluateAutoplayState({
      configAutoPlay: true,
      userPaused: true,
      tabHidden: false,
      reducedMotion: false,
      slideCount: 4,
    }),
    { isPlaying: false, reason: 'USER_PAUSED' },
  );

  assert.deepEqual(
    evaluateAutoplayState({
      configAutoPlay: true,
      userPaused: false,
      tabHidden: true,
      reducedMotion: false,
      slideCount: 4,
    }),
    { isPlaying: false, reason: 'TAB_HIDDEN' },
  );

  assert.deepEqual(
    evaluateAutoplayState({
      configAutoPlay: true,
      userPaused: false,
      tabHidden: false,
      reducedMotion: true,
      slideCount: 4,
    }),
    { isPlaying: false, reason: 'REDUCED_MOTION' },
  );

  assert.deepEqual(
    evaluateAutoplayState({
      configAutoPlay: true,
      userPaused: false,
      tabHidden: false,
      reducedMotion: false,
      slideCount: 1,
    }),
    { isPlaying: false, reason: 'SINGLE_SLIDE' },
  );
});

test('Phase E9.2: reduced-motion fallback overrides 3D/slide transitions and lazy-loading targets active neighbors', () => {
  const platformDeck = buildDefaultPlatformDeck();
  assert.equal(resolveEffectiveTransition(platformDeck.slides[1], platformDeck, false), 'SLIDE_PUSH');
  assert.equal(resolveEffectiveTransition(platformDeck.slides[0], platformDeck, false), 'ZOOM_PANORAMA');
  assert.equal(resolveEffectiveTransition(platformDeck.slides[1], platformDeck, true), 'REDUCED_FADE');

  const reducedVec = resolveDirectionalTransition('REDUCED_FADE', 1, true);
  assert.equal(reducedVec.enterTranslateX, '0%');
  assert.equal(reducedVec.cubeEnterRotateY, '0deg');

  // With 4 slides and active index 0: eager-load 0, 1, and wrapped prev (3); lazy-load index 2
  assert.equal(shouldEagerLoadSlideMedia(0, 0, 4), true);
  assert.equal(shouldEagerLoadSlideMedia(1, 0, 4), true);
  assert.equal(shouldEagerLoadSlideMedia(3, 0, 4), true);
  assert.equal(shouldEagerLoadSlideMedia(2, 0, 4), false);
});
