import assert from 'node:assert/strict';
import test from 'node:test';

import {
  BARCODE_FORMAT_IDS,
  computeResponsiveBarcodeBox,
  createScanCooldownGuard,
  normalizeScannedBarcode,
  probeCameraCapabilities,
  selectPreferredCameraId,
  SUPPORTED_BARCODE_FORMATS,
} from '../cameraScannerUtils.ts';

test('SUPPORTED_BARCODE_FORMATS includes all required 1D and 2D formats', () => {
  const expected = [
    BARCODE_FORMAT_IDS.EAN_13,
    BARCODE_FORMAT_IDS.EAN_8,
    BARCODE_FORMAT_IDS.UPC_A,
    BARCODE_FORMAT_IDS.UPC_E,
    BARCODE_FORMAT_IDS.CODE_128,
    BARCODE_FORMAT_IDS.CODE_39,
    BARCODE_FORMAT_IDS.CODE_93,
    BARCODE_FORMAT_IDS.ITF,
    BARCODE_FORMAT_IDS.QR_CODE,
  ];
  for (const fmt of expected) {
    assert.ok(SUPPORTED_BARCODE_FORMATS.includes(fmt), `Missing format ${fmt}`);
  }
});

test('computeResponsiveBarcodeBox produces wide horizontal 1D boxes with quiet-zone margins', () => {
  const desktop = computeResponsiveBarcodeBox(1280, 720);
  assert.ok(desktop.width >= 360 && desktop.width <= 480);
  assert.ok(desktop.width > desktop.height);
  assert.ok(desktop.width < 1280 && desktop.height < 720);

  const mobilePortrait = computeResponsiveBarcodeBox(360, 480);
  assert.ok(mobilePortrait.width >= 200 && mobilePortrait.width <= 336);
  assert.ok(mobilePortrait.width > mobilePortrait.height);
  assert.ok(mobilePortrait.height >= 110);

  const tiny = computeResponsiveBarcodeBox(160, 120);
  assert.ok(tiny.width >= 60 && tiny.width < 160);
  assert.ok(tiny.height >= 60 && tiny.height < 120);
});

test('normalizeScannedBarcode trims control chars without mutating digits, and rejects invalid inputs', () => {
  assert.equal(normalizeScannedBarcode('  8901234567890\r\n '), '8901234567890');
  assert.equal(normalizeScannedBarcode('ACT-BRK-001\t'), 'ACT-BRK-001');
  assert.equal(normalizeScannedBarcode(''), null);
  assert.equal(normalizeScannedBarcode('   \n\t  '), null);
});

test('createScanCooldownGuard blocks rapid duplicate scans and allows retry after cooldown', () => {
  const guard = createScanCooldownGuard(1500);
  assert.equal(guard.shouldAccept('8901234567890', 1000), true);
  assert.equal(guard.shouldAccept('8901234567890', 1400), false); // within 1500ms cooldown
  assert.equal(guard.shouldAccept('8901234567891', 1500), true); // different code allowed
  assert.equal(guard.shouldAccept('8901234567891', 3500), true); // same code after cooldown (e.g. failed lookup retry)
  assert.equal(guard.shouldAccept('   ', 4000), false); // invalid code rejected
});

test('selectPreferredCameraId prefers rear camera and falls back safely', () => {
  const cams = [
    { id: 'cam-front', label: 'Integrated Front Camera' },
    { id: 'cam-back', label: 'Back Camera (environment)' },
  ];
  assert.equal(selectPreferredCameraId(cams), 'cam-back');
  assert.equal(selectPreferredCameraId(cams, 'cam-front'), 'cam-front');
  assert.equal(selectPreferredCameraId([{ id: 'usb-1', label: 'Logitech HD Webcam' }]), 'usb-1');
  assert.equal(selectPreferredCameraId([]), '');
});

test('probeCameraCapabilities handles supported, unsupported, and throwing camera tracks gracefully', () => {
  const full = probeCameraCapabilities({
    getRunningTrackCameraCapabilities: () => ({
      torchFeature: () => ({ isSupported: () => true }),
    }),
    getRunningTrackCapabilities: () =>
      ({ focusMode: ['manual', 'continuous'] }) as unknown as MediaTrackCapabilities & {
        focusMode?: string[];
      },
  });
  assert.deepEqual(full, { torchSupported: true, continuousFocusSupported: true });

  const unsupported = probeCameraCapabilities({
    getRunningTrackCameraCapabilities: () => ({
      torchFeature: () => ({ isSupported: () => false }),
    }),
    getRunningTrackCapabilities: () => ({}) as MediaTrackCapabilities,
  });
  assert.deepEqual(unsupported, { torchSupported: false, continuousFocusSupported: false });

  const throwing = probeCameraCapabilities({
    getRunningTrackCameraCapabilities: () => {
      throw new Error('Not supported');
    },
    getRunningTrackCapabilities: () => {
      throw new Error('Not supported');
    },
  });
  assert.deepEqual(throwing, { torchSupported: false, continuousFocusSupported: false });
});
