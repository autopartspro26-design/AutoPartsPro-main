import type { Html5QrcodeSupportedFormats } from 'html5-qrcode';

export const BARCODE_FORMAT_IDS = {
  QR_CODE: 0 as Html5QrcodeSupportedFormats,
  CODE_39: 3 as Html5QrcodeSupportedFormats,
  CODE_93: 4 as Html5QrcodeSupportedFormats,
  CODE_128: 5 as Html5QrcodeSupportedFormats,
  ITF: 8 as Html5QrcodeSupportedFormats,
  EAN_13: 9 as Html5QrcodeSupportedFormats,
  EAN_8: 10 as Html5QrcodeSupportedFormats,
  UPC_A: 14 as Html5QrcodeSupportedFormats,
  UPC_E: 15 as Html5QrcodeSupportedFormats,
} as const;

export const SUPPORTED_BARCODE_FORMATS: Html5QrcodeSupportedFormats[] = [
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

export interface CameraDeviceOption {
  id: string;
  label: string;
}

export interface ProbedCameraCapabilities {
  torchSupported: boolean;
  continuousFocusSupported: boolean;
}

/**
 * Computes a wide, horizontal scanning region suitable for 1D product barcodes
 * (EAN-13, UPC-A, CODE-128) while preserving quiet zones and fitting mobile/desktop.
 */
export function computeResponsiveBarcodeBox(
  viewfinderWidth: number,
  viewfinderHeight: number
): { width: number; height: number } {
  const safeW = Math.max(120, Math.round(Number.isFinite(viewfinderWidth) ? viewfinderWidth : 320));
  const safeH = Math.max(120, Math.round(Number.isFinite(viewfinderHeight) ? viewfinderHeight : 240));

  const maxW = Math.max(60, safeW - 24);
  const maxH = Math.max(60, safeH - 24);

  const width = Math.min(480, maxW, Math.max(Math.min(200, maxW), Math.round(safeW * 0.82)));
  const height = Math.min(
    220,
    maxH,
    Math.round(width * 0.52),
    Math.max(Math.min(110, maxH), Math.round(safeH * 0.44))
  );

  return { width, height };
}

/**
 * Normalizes a scanned or typed barcode without mutating its digits or check digits.
 * Returns null when the input is empty or contains no usable characters.
 */
export function normalizeScannedBarcode(raw: string): string | null {
  if (typeof raw !== 'string') return null;
  const cleaned = raw.replace(/[\r\n\t\0]/g, '').trim();
  if (!cleaned) return null;
  return cleaned;
}

/**
 * Selects the requested camera if available, otherwise prefers a rear/environment-facing camera.
 */
export function selectPreferredCameraId(
  cameras: ReadonlyArray<CameraDeviceOption>,
  explicitId?: string
): string {
  if (!cameras.length) return '';
  if (explicitId && cameras.some(c => c.id === explicitId)) {
    return explicitId;
  }
  const rear = cameras.find(
    c => /back|rear|environment/i.test(c.label) && !/front|user|selfie/i.test(c.label)
  );
  return rear ? rear.id : cameras[0].id;
}

/**
 * Prevents duplicate emissions for the same barcode within cooldownMs,
 * while allowing re-scans after cooldown (e.g., after a failed lookup).
 */
export function createScanCooldownGuard(cooldownMs = 1500) {
  let lastCode = '';
  let lastAt = 0;

  return {
    shouldAccept(code: string, nowMs = Date.now()): boolean {
      const normalized = normalizeScannedBarcode(code);
      if (!normalized) return false;
      if (normalized === lastCode && nowMs - lastAt < cooldownMs) {
        return false;
      }
      lastCode = normalized;
      lastAt = nowMs;
      return true;
    },
    reset() {
      lastCode = '';
      lastAt = 0;
    },
  };
}

/**
 * Safely probes torch and continuous-autofocus capabilities from a running Html5Qrcode instance.
 */
export function probeCameraCapabilities(scanner: {
  getRunningTrackCameraCapabilities?: () => { torchFeature?: () => { isSupported?: () => boolean } };
  getRunningTrackCapabilities?: () => MediaTrackCapabilities & { focusMode?: string[] };
}): ProbedCameraCapabilities {
  let torchSupported = false;
  let continuousFocusSupported = false;

  try {
    const camCaps = scanner.getRunningTrackCameraCapabilities?.();
    torchSupported = Boolean(camCaps?.torchFeature?.()?.isSupported?.());
  } catch {
    torchSupported = false;
  }

  try {
    const trackCaps = scanner.getRunningTrackCapabilities?.();
    continuousFocusSupported =
      Array.isArray(trackCaps?.focusMode) && trackCaps.focusMode.includes('continuous');
  } catch {
    continuousFocusSupported = false;
  }

  return { torchSupported, continuousFocusSupported };
}
