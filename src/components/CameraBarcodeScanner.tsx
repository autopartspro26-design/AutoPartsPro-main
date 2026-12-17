import { useCallback, useEffect, useRef, useState } from 'react';
import { Html5Qrcode } from 'html5-qrcode';
import { Icon, primary, secondary } from './UI';
import {
  computeResponsiveBarcodeBox,
  createScanCooldownGuard,
  normalizeScannedBarcode,
  probeCameraCapabilities,
  selectPreferredCameraId,
  SUPPORTED_BARCODE_FORMATS,
  type CameraDeviceOption,
} from './cameraScannerUtils';

interface CameraBarcodeScannerProps {
  onScan: (barcode: string) => void;
  onClose: () => void;
}

export function CameraBarcodeScanner({ onScan, onClose }: CameraBarcodeScannerProps) {
  const [cameras, setCameras] = useState<CameraDeviceOption[]>([]);
  const [selectedCameraId, setSelectedCameraId] = useState<string>('');
  const [status, setStatus] = useState<
    'idle' | 'requesting' | 'scanning' | 'detected' | 'error' | 'unsupported'
  >('idle');
  const [errorMessage, setErrorMessage] = useState<string>('');
  const [detectedCode, setDetectedCode] = useState<string | null>(null);
  const [manualCode, setManualCode] = useState<string>('');
  const [torchSupported, setTorchSupported] = useState(false);
  const [torchOn, setTorchOn] = useState(false);

  const html5QrCodeRef = useRef<Html5Qrcode | null>(null);
  const isScanningRef = useRef<boolean>(false);
  const torchOnRef = useRef<boolean>(false);
  const mountedRef = useRef<boolean>(true);
  const startSeqRef = useRef<number>(0);
  const emitTimerRef = useRef<number | null>(null);
  const cooldownGuardRef = useRef(createScanCooldownGuard(1500));
  const scannerContainerId = 'autoparts-html5-camera-scanner';

  const turnOffTorchSafely = useCallback(async () => {
    if (!torchOnRef.current || !html5QrCodeRef.current) {
      torchOnRef.current = false;
      if (mountedRef.current) setTorchOn(false);
      return;
    }
    try {
      const caps = html5QrCodeRef.current.getRunningTrackCameraCapabilities();
      const torch = caps.torchFeature();
      if (torch.isSupported()) {
        await torch.apply(false);
      }
    } catch {
      // Ignore torch reset errors on unsupported or already-stopped tracks
    } finally {
      torchOnRef.current = false;
      if (mountedRef.current) setTorchOn(false);
    }
  }, []);

  const stopScanning = useCallback(async (): Promise<void> => {
    await turnOffTorchSafely();
    if (mountedRef.current) {
      setTorchSupported(false);
    }
    if (html5QrCodeRef.current && isScanningRef.current) {
      try {
        await html5QrCodeRef.current.stop();
      } catch (err) {
        console.warn('Error while stopping Html5Qrcode scanner:', err);
      } finally {
        isScanningRef.current = false;
      }
    }
  }, [turnOffTorchSafely]);

  const startScannerWithCamera = useCallback(
    async (cameraId?: string) => {
      const seq = ++startSeqRef.current;
      setErrorMessage('');
      setStatus('requesting');
      setDetectedCode(null);
      setTorchSupported(false);
      setTorchOn(false);
      torchOnRef.current = false;

      try {
        const devices = await Html5Qrcode.getCameras();
        if (!mountedRef.current || seq !== startSeqRef.current) return;

        if (!devices || devices.length === 0) {
          setStatus('error');
          setErrorMessage(
            'No camera device detected on your system. Please plug in a webcam or use manual input below.'
          );
          return;
        }

        const formattedDevices: CameraDeviceOption[] = devices.map(d => ({
          id: d.id,
          label: d.label || `Camera ${d.id.slice(0, 5)}...`,
        }));
        setCameras(formattedDevices);

        const activeCamId = selectPreferredCameraId(formattedDevices, cameraId);
        setSelectedCameraId(activeCamId);

        if (!html5QrCodeRef.current) {
          html5QrCodeRef.current = new Html5Qrcode(scannerContainerId, {
            formatsToSupport: SUPPORTED_BARCODE_FORMATS,
            useBarCodeDetectorIfSupported: true,
            experimentalFeatures: {
              useBarCodeDetectorIfSupported: true,
            },
            verbose: false,
          });
        } else if (isScanningRef.current) {
          await stopScanning();
          if (!mountedRef.current || seq !== startSeqRef.current) return;
        }

        const handleDecoded = (decodedText: string) => {
          if (!isScanningRef.current || !mountedRef.current) return;
          const normalized = normalizeScannedBarcode(decodedText);
          if (!normalized) return;
          if (!cooldownGuardRef.current.shouldAccept(normalized)) return;

          isScanningRef.current = false;
          setStatus('detected');
          setDetectedCode(normalized);

          void stopScanning();

          emitTimerRef.current = window.setTimeout(() => {
            if (mountedRef.current) {
              onScan(normalized);
            }
          }, 250);
        };

        const baseConfig = {
          fps: 15,
          qrbox: computeResponsiveBarcodeBox,
        };

        try {
          await html5QrCodeRef.current.start(
            activeCamId,
            {
              ...baseConfig,
              videoConstraints: {
                deviceId: { exact: activeCamId },
                width: { ideal: 1280 },
                height: { ideal: 720 },
              },
            },
            handleDecoded,
            () => {}
          );
        } catch (constraintErr) {
          const msg = constraintErr instanceof Error ? constraintErr.message : String(constraintErr);
          if (/OverconstrainedError|constraint/i.test(msg)) {
            await html5QrCodeRef.current.start(activeCamId, baseConfig, handleDecoded, () => {});
          } else {
            throw constraintErr;
          }
        }

        if (!mountedRef.current || seq !== startSeqRef.current) {
          await html5QrCodeRef.current.stop().catch(() => {});
          isScanningRef.current = false;
          return;
        }

        isScanningRef.current = true;
        setStatus('scanning');

        const caps = probeCameraCapabilities(html5QrCodeRef.current);
        if (mountedRef.current) {
          setTorchSupported(caps.torchSupported);
        }
        if (caps.continuousFocusSupported) {
          try {
            await html5QrCodeRef.current.applyVideoConstraints({
              advanced: [{ focusMode: 'continuous' }],
            } as unknown as MediaTrackConstraints);
          } catch {
            // Device reported focusMode capability but rejected constraint; continue scanning
          }
        }
      } catch (err: unknown) {
        if (!mountedRef.current || seq !== startSeqRef.current) return;
        console.error('Camera initialization failed:', err);
        setStatus('error');
        const msg = err instanceof Error ? err.message : String(err);
        if (/permission/i.test(msg) || /NotAllowedError/i.test(msg)) {
          setErrorMessage(
            'Camera permission was denied. Please allow camera permissions in your browser address bar, then click Retry Camera.'
          );
        } else if (/NotFoundError/i.test(msg) || /no camera/i.test(msg)) {
          setErrorMessage('No camera device found on this device.');
        } else if (/NotReadableError/i.test(msg) || /busy/i.test(msg)) {
          setErrorMessage('Camera is currently in use by another application.');
        } else {
          setErrorMessage(`Unable to access camera: ${msg}`);
        }
      }
    },
    [onScan, stopScanning]
  );

  // Check browser support and auto-start camera on mount
  useEffect(() => {
    mountedRef.current = true;
    const isMediaDevicesSupported = Boolean(
      navigator.mediaDevices && navigator.mediaDevices.getUserMedia
    );
    const isSecureContext =
      window.isSecureContext ||
      window.location.hostname === 'localhost' ||
      window.location.hostname === '127.0.0.1';

    if (!isMediaDevicesSupported || !isSecureContext) {
      setStatus('unsupported');
      setErrorMessage(
        !isSecureContext
          ? 'Camera access requires a secure connection (HTTPS) or localhost environment.'
          : 'Your browser environment does not support media device video capture.'
      );
      return () => {
        mountedRef.current = false;
      };
    }

    void startScannerWithCamera();

    return () => {
      mountedRef.current = false;
      startSeqRef.current += 1;
      if (emitTimerRef.current !== null) {
        window.clearTimeout(emitTimerRef.current);
        emitTimerRef.current = null;
      }
      if (html5QrCodeRef.current) {
        const instance = html5QrCodeRef.current;
        html5QrCodeRef.current = null;
        if (isScanningRef.current) {
          isScanningRef.current = false;
          void (async () => {
            try {
              if (torchOnRef.current) {
                const caps = instance.getRunningTrackCameraCapabilities();
                const torch = caps.torchFeature();
                if (torch.isSupported()) await torch.apply(false);
              }
            } catch {
              // ignore cleanup torch errors
            } finally {
              torchOnRef.current = false;
              await instance.stop().catch(() => {});
              try {
                instance.clear();
              } catch {
                // ignore clear errors
              }
            }
          })();
        } else {
          try {
            instance.clear();
          } catch {
            // ignore clear errors
          }
        }
      }
    };
  }, [startScannerWithCamera]);

  const handleCameraChange = async (newCamId: string) => {
    setSelectedCameraId(newCamId);
    if (status === 'scanning' || status === 'error') {
      await stopScanning();
      await startScannerWithCamera(newCamId);
    }
  };

  const handleToggleTorch = async () => {
    if (!html5QrCodeRef.current || !torchSupported || status !== 'scanning') return;
    const next = !torchOnRef.current;
    try {
      const caps = html5QrCodeRef.current.getRunningTrackCameraCapabilities();
      const torch = caps.torchFeature();
      if (torch.isSupported()) {
        await torch.apply(next);
        torchOnRef.current = next;
        setTorchOn(next);
      }
    } catch {
      setTorchSupported(false);
      torchOnRef.current = false;
      setTorchOn(false);
    }
  };

  const handleManualSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const normalized = normalizeScannedBarcode(manualCode);
    if (normalized) {
      onScan(normalized);
    }
  };

  return (
    <div className="space-y-4">
      {/* Scanner viewfinder viewport */}
      <div className="relative aspect-video w-full overflow-hidden rounded-2xl bg-slate-950 border border-slate-800 shadow-inner flex items-center justify-center">
        <div id={scannerContainerId} className="w-full h-full object-cover" />

        {/* Responsive wide horizontal viewfinder guide for 1D barcodes */}
        {status === 'scanning' && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4">
            <div className="relative h-[44%] max-h-48 w-[82%] max-w-md rounded-xl border-2 border-dashed border-emerald-400/80 bg-emerald-500/5 shadow-lg">
              <div className="absolute top-0 left-0 h-4 w-4 border-t-2 border-l-2 border-emerald-400" />
              <div className="absolute top-0 right-0 h-4 w-4 border-t-2 border-r-2 border-emerald-400" />
              <div className="absolute bottom-0 left-0 h-4 w-4 border-b-2 border-l-2 border-emerald-400" />
              <div className="absolute bottom-0 right-0 h-4 w-4 border-b-2 border-r-2 border-emerald-400" />
              <div className="absolute inset-x-2 top-1/2 h-0.5 bg-rose-500/80 animate-pulse shadow-sm" />
            </div>
            <span className="absolute bottom-3 rounded-full bg-slate-900/85 px-3 py-1 text-[11px] font-semibold text-emerald-300 backdrop-blur-xs">
              Align barcode horizontally inside frame
            </span>
          </div>
        )}

        {/* Idle prompt */}
        {status === 'idle' && (
          <div className="p-6 text-center text-slate-300 z-10">
            <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-800/80 text-blue-400 shadow-md">
              <Icon name="camera" className="h-7 w-7" />
            </span>
            <p className="mt-3 text-sm font-bold text-white">Camera Scanner Ready</p>
            <p className="mt-1 text-xs text-slate-400 max-w-sm">
              Click &quot;Start Camera&quot; to begin scanning with your webcam or mobile camera.
            </p>
          </div>
        )}

        {/* Requesting / Loading indicator */}
        {status === 'requesting' && (
          <div className="p-6 text-center text-slate-300 z-10">
            <div className="mx-auto h-10 w-10 animate-spin rounded-full border-3 border-blue-500 border-t-transparent" />
            <p className="mt-3 text-xs font-semibold text-white">Starting camera feed...</p>
          </div>
        )}

        {/* Detected feedback overlay */}
        {status === 'detected' && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-emerald-950/80 p-6 text-white backdrop-blur-xs z-20">
            <span className="flex h-12 w-12 items-center justify-center rounded-full bg-emerald-500 text-white shadow-lg">
              <Icon name="check" className="h-6 w-6" />
            </span>
            <p className="mt-2 text-sm font-bold">Barcode Recognized!</p>
            <p className="mt-1 font-mono text-base font-extrabold text-emerald-300">{detectedCode}</p>
            <p className="mt-1 text-xs text-emerald-200">Processing product details...</p>
          </div>
        )}

        {/* Error / Permission denied message */}
        {(status === 'error' || status === 'unsupported') && (
          <div className="p-6 text-center text-rose-300 z-10 max-w-md">
            <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-rose-950/80 text-rose-400 border border-rose-800">
              <Icon name="alert" className="h-6 w-6" />
            </span>
            <p className="mt-3 text-sm font-bold text-white">Camera Access Error</p>
            <p className="mt-1.5 text-xs text-rose-300 leading-relaxed">{errorMessage}</p>
          </div>
        )}
      </div>

      {/* Camera Controls Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-slate-50 p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          {status !== 'scanning' ? (
            <button
              type="button"
              className={primary}
              onClick={() => void startScannerWithCamera(selectedCameraId)}
              disabled={status === 'unsupported' || status === 'requesting'}
            >
              <Icon name="camera" className="h-4 w-4" />
              {status === 'error' ? 'Retry Camera' : 'Start Camera'}
            </button>
          ) : (
            <button
              type="button"
              className="inline-flex min-h-10 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold bg-rose-600 text-white hover:bg-rose-700 transition cursor-pointer"
              onClick={async () => {
                await stopScanning();
                setStatus('idle');
              }}
            >
              <Icon name="close" className="h-4 w-4" />
              Stop Camera
            </button>
          )}

          {status === 'scanning' && torchSupported && (
            <button
              type="button"
              aria-pressed={torchOn}
              className={`inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl border px-3 text-xs font-semibold transition cursor-pointer ${
                torchOn
                  ? 'border-amber-400 bg-amber-100 text-amber-900'
                  : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
              }`}
              onClick={() => void handleToggleTorch()}
            >
              <span>{torchOn ? 'Flash On' : 'Flash Off'}</span>
            </button>
          )}

          {status === 'scanning' && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">
              <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-500" />
              Live Feed
            </span>
          )}
        </div>

        {/* Camera device switcher (if multiple cameras available) */}
        {cameras.length > 1 && (
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-slate-500">Camera:</span>
            <select
              aria-label="Select camera device"
              className="h-9 rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 outline-none focus:border-blue-500"
              value={selectedCameraId}
              onChange={e => void handleCameraChange(e.target.value)}
            >
              {cameras.map(c => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Manual Input Fallback */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4">
        <p className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
          Manual Barcode Fallback
        </p>
        <form onSubmit={handleManualSubmit} className="flex gap-2">
          <input
            className="min-h-10 w-full rounded-xl border border-slate-200 px-3.5 text-sm font-mono tracking-wide text-slate-800 outline-none focus:border-blue-500"
            placeholder="Type or paste barcode number..."
            value={manualCode}
            onChange={e => setManualCode(e.target.value)}
          />
          <button type="submit" className={secondary}>
            Submit
          </button>
        </form>
      </div>

      {/* Modal Close / Cancel */}
      <div className="flex justify-end pt-1">
        <button
          type="button"
          className={secondary}
          onClick={async () => {
            await stopScanning();
            onClose();
          }}
        >
          Cancel &amp; Close
        </button>
      </div>
    </div>
  );
}
