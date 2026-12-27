import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_PHOTO_BYTES,
  buildSeedStaff360Profiles,
  buildSeedStudent360Profiles,
  calculateDossierCompleteness,
  checkDossierRbacCampusAccess,
  evaluateDocumentExpiryFlag,
  transitionDocumentVerification,
  validateEntityMediaPath,
  validatePersonalPhotoUpload,
} from './phaseE72DossiersLogic';

test('enforces strict /media/{tenant_slug}/students/{id} and /staff/{id} photo and file confinement', () => {
  const validPhoto = validateEntityMediaPath(
    '/media/future-academy-ye/students/st-1/photo.a8f19c02.jpg',
    { tenantSlug: 'future-academy-ye', entityKind: 'students', entityId: 'st-1' },
  );
  assert.equal(validPhoto.ok, true);

  const validStaffFile = validateEntityMediaPath(
    '/media/future-academy-ye/staff/emp-1/files/teaching-license-6c33fa20.pdf',
    { tenantSlug: 'future-academy-ye', entityKind: 'staff', entityId: 'emp-1', subfolder: 'files' },
  );
  assert.equal(validStaffFile.ok, true);

  // Cross-tenant, cross-student, reserved platform namespace, and path traversal are rejected
  assert.equal(
    validateEntityMediaPath('/media/other-school/students/st-1/photo.1234.png', {
      tenantSlug: 'future-academy-ye',
      entityKind: 'students',
      entityId: 'st-1',
    }).ok,
    false,
  );
  assert.equal(
    validateEntityMediaPath('/media/future-academy-ye/students/st-2/photo.1234.png', {
      tenantSlug: 'future-academy-ye',
      entityKind: 'students',
      entityId: 'st-1',
    }).ok,
    false,
  );
  assert.equal(
    validateEntityMediaPath('/media/future-academy-ye/students/st-1/files/../photo.png', {
      tenantSlug: 'future-academy-ye',
      entityKind: 'students',
      entityId: 'st-1',
      subfolder: 'files',
    }).ok,
    false,
  );
  assert.equal(
    validateEntityMediaPath('/media/platform/staff/emp-1/photo.png', {
      tenantSlug: 'platform',
      entityKind: 'staff',
      entityId: 'emp-1',
    }).ok,
    false,
  );
});

test('validates personal photo MIME allowlist and 2 MB size cap', () => {
  assert.equal(validatePersonalPhotoUpload({ type: 'image/png', size: 150_000 }).ok, true);
  assert.equal(validatePersonalPhotoUpload({ type: 'image/webp', size: MAX_PHOTO_BYTES }).ok, true);
  assert.equal(validatePersonalPhotoUpload({ type: 'image/svg+xml', size: 1200 }).ok, false);
  assert.equal(validatePersonalPhotoUpload({ type: 'application/pdf', size: 1200 }).ok, false);
  assert.equal(validatePersonalPhotoUpload({ type: 'image/jpeg', size: MAX_PHOTO_BYTES + 1 }).ok, false);
});

test('enforces RBAC and campus ABAC 403 denial for cross-campus access', () => {
  const deniedCampus = checkDossierRbacCampusAccess({
    actorPermissions: ['sis.students.read'],
    actorCampusIds: ['campus-boys'],
    hasAllCampusAccess: false,
    targetCampusId: 'campus-girls',
    requiredPermission: 'sis.students.read',
  });
  assert.equal(deniedCampus.allowed, false);
  assert.equal(deniedCampus.statusCode, 403);

  const deniedPerm = checkDossierRbacCampusAccess({
    actorPermissions: ['library.books.read'],
    actorCampusIds: ['campus-girls'],
    hasAllCampusAccess: false,
    targetCampusId: 'campus-girls',
    requiredPermission: 'sis.students.write',
  });
  assert.equal(deniedPerm.allowed, false);
  assert.equal(deniedPerm.statusCode, 403);

  const allowedSelf = checkDossierRbacCampusAccess({
    actorPermissions: [],
    actorCampusIds: [],
    hasAllCampusAccess: false,
    targetCampusId: 'campus-boys',
    requiredPermission: 'hr.staff.read',
    isSelfOwner: true,
    allowSelfRead: true,
  });
  assert.equal(allowedSelf.allowed, true);
  assert.equal(allowedSelf.statusCode, 200);
});

test('enforces document verification state transitions and expiry alerts', () => {
  const [student] = buildSeedStudent360Profiles('future-academy-ye', '/mock-student.jpg');
  const pendingDoc = student.documents.find((d) => d.verificationStatus === 'PENDING');
  assert.ok(pendingDoc);

  // Rejecting without a reason must fail
  const badReject = transitionDocumentVerification(pendingDoc, 'REJECTED', 'Registrar');
  assert.equal(badReject.ok, false);

  // Rejecting with a reason succeeds, and later re-verifying succeeds
  const rejected = transitionDocumentVerification(
    pendingDoc,
    'REJECTED',
    'Registrar',
    'Blurred scan — please re-upload clear copy',
  );
  assert.equal(rejected.ok, true);
  if (rejected.ok) {
    assert.equal(rejected.updated.verificationStatus, 'REJECTED');
    const verified = transitionDocumentVerification(rejected.updated, 'VERIFIED', 'Registrar');
    assert.equal(verified.ok, true);
    if (verified.ok) {
      assert.equal(verified.updated.verificationStatus, 'VERIFIED');
      // VERIFIED -> PENDING is not allowed
      const illegal = transitionDocumentVerification(verified.updated, 'PENDING', 'Registrar');
      assert.equal(illegal.ok, false);
    }
  }

  // Expiry flags
  assert.equal(evaluateDocumentExpiryFlag(undefined, '2026-12-26'), 'NONE');
  assert.equal(evaluateDocumentExpiryFlag('2026-12-20', '2026-12-26'), 'EXPIRED');
  assert.equal(evaluateDocumentExpiryFlag('2027-01-10', '2026-12-26'), 'EXPIRING_SOON');
  assert.equal(evaluateDocumentExpiryFlag('2028-04-01', '2026-12-26'), 'VALID');
});

test('calculates student and staff dossier completeness accurately', () => {
  const [salma] = buildSeedStudent360Profiles('future-academy-ye', '/mock-student.jpg');
  const studentScore = calculateDossierCompleteness('students', salma.documents, {
    hasPhoto: Boolean(salma.photoUrl),
    referenceDateIso: '2026-12-26',
  });
  // 4 verified required docs + 1 photo = 5/7 = 71%
  assert.equal(studentScore.requiredDocuments, 6);
  assert.equal(studentScore.verifiedRequired, 4);
  assert.equal(studentScore.pendingCount, 1);
  assert.equal(studentScore.expiringSoonCount, 1);
  assert.equal(studentScore.completenessPct, 71);
  assert.equal(studentScore.isComplete, false);

  const [omar] = buildSeedStaff360Profiles('future-academy-ye', '/mock-teacher.jpg');
  const staffScore = calculateDossierCompleteness('staff', omar.documents, {
    hasPhoto: Boolean(omar.photoUrl),
    referenceDateIso: '2026-12-26',
  });
  // 4 verified required docs + 1 photo = 5/6 = 83%, 1 expired clearance, 1 expiring teaching license
  assert.equal(staffScore.requiredDocuments, 5);
  assert.equal(staffScore.verifiedRequired, 4);
  assert.equal(staffScore.expiredCount, 1);
  assert.equal(staffScore.expiringSoonCount, 1);
  assert.equal(staffScore.completenessPct, 83);
  assert.equal(staffScore.isComplete, false);
});
