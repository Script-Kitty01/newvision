import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  FileText,
  Info,
  Loader2,
  Sparkles,
  Upload,
  X,
  XCircle,
} from "lucide-react";
import { parsePrescriptionImage, validatePrescription } from "../api";
import type {
  ActivityUse,
  FaceFitProfile,
  LensPreference,
  PatientAgeGroup,
  PrescriptionProfile,
  RxType,
  VerificationCheck,
} from "../types";

interface PrescriptionModalProps {
  open: boolean;
  existingRx: PrescriptionProfile | null;
  faceProfile: FaceFitProfile | null;
  hasCartItems?: boolean;
  onClose: () => void;
  onApplyPrescription: (rx: PrescriptionProfile) => void;
}

const DEFAULT_RX: PrescriptionProfile = {
  sph_right: -1.5,
  cyl_right: 0,
  axis_right: null,
  add_right: null,
  prism_right: null,
  sph_left: -1.5,
  cyl_left: 0,
  axis_left: null,
  add_left: null,
  prism_left: null,
  pd_mm: 62,
  pd_right: null,
  pd_left: null,
  rx_type: "single_vision",
  lens_preference: "clear",
  activity_use: "everyday",
  patient_age_group: "adult",
  rx_date: null,
  doctor_name: null,
  source: "manual_rx",
  confidence: 1.0,
  warnings: [],
};

const RX_PRESETS: Array<{
  label: string;
  tag: string;
  note: string;
  rx: PrescriptionProfile;
}> = [
  {
    label: "Mild Myopia + Screen",
    tag: "-1.50 / -1.75",
    note: "Everyday + 1.60 Blue-Cut screen protection",
    rx: {
      ...DEFAULT_RX,
      sph_right: -1.5,
      cyl_right: -0.5,
      axis_right: 90,
      sph_left: -1.75,
      cyl_left: -0.25,
      axis_left: 85,
      pd_mm: 62,
      rx_type: "computer",
      lens_preference: "blue_cut",
      activity_use: "screen_office",
      source: "manual_rx",
    },
  },
  {
    label: "High Myopia + Astigmatism",
    tag: "-6.25 / -5.75",
    note: "Blocks Rimless · Auto-pairs 1.74 Ultra-Thin + thickness preview",
    rx: {
      ...DEFAULT_RX,
      sph_right: -6.25,
      cyl_right: -1.5,
      axis_right: 175,
      sph_left: -5.75,
      cyl_left: -1.25,
      axis_left: 10,
      pd_mm: 63,
      rx_type: "single_vision",
      lens_preference: "blue_cut",
      activity_use: "everyday",
      source: "manual_rx",
    },
  },
  {
    label: "Progressive (Presbyopia)",
    tag: "-1.00 · ADD +2.00",
    note: "Requires tall corridor Full-Rim frame + Digital Progressive",
    rx: {
      ...DEFAULT_RX,
      sph_right: -1.0,
      cyl_right: -0.5,
      axis_right: 180,
      add_right: 2.0,
      sph_left: -1.25,
      cyl_left: -0.5,
      axis_left: 170,
      add_left: 2.0,
      pd_mm: 64,
      rx_type: "progressive",
      lens_preference: "photochromic",
      activity_use: "everyday",
      patient_age_group: "senior",
      source: "manual_rx",
    },
  },
  {
    label: "Active Sports / Teen",
    tag: "-2.25 · Impact-Safe",
    note: "Prioritizes TR90 / Polycarbonate 1.59 shatterproof lenses",
    rx: {
      ...DEFAULT_RX,
      sph_right: -2.25,
      cyl_right: 0,
      axis_right: null,
      sph_left: -2.0,
      cyl_left: 0,
      axis_left: null,
      pd_mm: 58,
      rx_type: "single_vision",
      lens_preference: "clear",
      activity_use: "sports_active",
      patient_age_group: "teen",
      source: "manual_rx",
    },
  },
];

const DETERMINISTIC_RX_WARNING_PREFIXES = [
  "Non-standard 0.25D increments detected:",
  "Cylinder power present without Axis",
  "Noticeable power difference between eyes",
  "Very strong Rx (",
  "Prism value noted on Rx",
  "Prescription date (",
  "Child/pediatric profile selected",
];

function stripDeterministicWarnings(warnings: string[]): string[] {
  return warnings.filter(
    (w) => !DETERMINISTIC_RX_WARNING_PREFIXES.some((prefix) => w.startsWith(prefix))
  );
}

function parseOptionalNumber(raw: string): number | null {
  const cleaned = raw.trim();
  if (!cleaned) return null;
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}

function ValidationPill({ check }: { check: VerificationCheck }) {
  const styles = {
    pass: "bg-emerald-50 text-emerald-900 ring-emerald-200",
    warn: "bg-amber-50 text-amber-900 ring-amber-200",
    fail: "bg-rose-50 text-rose-900 ring-rose-200",
    info: "bg-[#f5f2ff] text-[#3d2d7a] ring-[#e2daff]",
  }[check.status];
  const Icon = {
    pass: CheckCircle2,
    warn: AlertTriangle,
    fail: XCircle,
    info: Info,
  }[check.status];
  return (
    <div className={`flex items-start gap-2 rounded-xl px-3 py-2 text-[11px] ring-1 ${styles}`}>
      <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <div>
        <span className="font-bold">{check.label}:</span> {check.detail}
      </div>
    </div>
  );
}

export function PrescriptionModal({
  open,
  existingRx,
  faceProfile,
  hasCartItems = false,
  onClose,
  onApplyPrescription,
}: PrescriptionModalProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [rx, setRx] = useState<PrescriptionProfile>(
    existingRx || {
      ...DEFAULT_RX,
      pd_mm: faceProfile?.pd_mm ?? DEFAULT_RX.pd_mm,
    }
  );
  const [dualPdMode, setDualPdMode] = useState(
    Boolean(existingRx?.pd_right && existingRx?.pd_left)
  );
  const [cameraActive, setCameraActive] = useState(false);
  const [scanPreview, setScanPreview] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanNotes, setScanNotes] = useState("");
  const [cameraError, setCameraError] = useState("");
  const [validationChecks, setValidationChecks] = useState<VerificationCheck[]>([]);
  const [validating, setValidating] = useState(false);

  useEffect(() => {
    if (open) {
      setRx(
        existingRx || {
          ...DEFAULT_RX,
          pd_mm: faceProfile?.pd_mm ?? DEFAULT_RX.pd_mm,
        }
      );
      setDualPdMode(Boolean(existingRx?.pd_right && existingRx?.pd_left));
      setValidationChecks([]);
      setScanNotes("");
    } else {
      stopCamera();
    }
    return () => stopCamera();
  }, [open, existingRx, faceProfile?.pd_mm]);

  const stopCamera = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setCameraActive(false);
  };

  const startCamera = async () => {
    setCameraError("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 960 } },
        audio: false,
      });
      streamRef.current = stream;
      setCameraActive(true);
      setTimeout(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          videoRef.current.play().catch(() => {});
        }
      }, 60);
    } catch {
      setCameraError(
        "Camera access unavailable — upload a photo of your prescription or fill in the fields."
      );
    }
  };

  const runOcrOnImage = async (dataUrl: string) => {
    setScanPreview(dataUrl);
    setScanning(true);
    setScanNotes("Reading OD/OS power, axis, ADD & PD with AWS Bedrock Vision...");
    try {
      const res = await parsePrescriptionImage({
        image_base64: dataUrl,
        existing_pd_mm: faceProfile?.pd_mm ?? rx.pd_mm ?? null,
      });
      setRx(res.prescription);
      setDualPdMode(Boolean(res.prescription.pd_right && res.prescription.pd_left));
      setValidationChecks(res.validation_checks);
      setScanNotes(res.raw_notes || "Prescription extracted — verify values before applying.");
    } catch (err) {
      setScanNotes(
        err instanceof Error
          ? `Scan failed (${err.message}) — enter values manually on the right.`
          : "Scan failed — enter values manually on the right."
      );
    } finally {
      setScanning(false);
    }
  };

  const captureRxPhoto = async () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    canvas.width = video.videoWidth || 1024;
    canvas.height = video.videoHeight || 768;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
    stopCamera();
    await runOcrOnImage(dataUrl);
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = async () => {
        const canvas = canvasRef.current;
        if (!canvas) return;
        const maxDim = 1400;
        const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
        stopCamera();
        await runOcrOnImage(dataUrl);
      };
      img.src = String(reader.result);
    };
    reader.readAsDataURL(file);
  };

  const updateField = <K extends keyof PrescriptionProfile>(
    key: K,
    value: PrescriptionProfile[K]
  ) => {
    setValidationChecks([]);
    setRx((prev) => ({
      ...prev,
      [key]: value,
      source: prev.source === "rx_scan" ? "rx_scan" : "manual_rx",
      warnings: stripDeterministicWarnings(prev.warnings),
    }));
  };

  const handleValidateAndApply = async () => {
    setValidating(true);
    try {
      const payload: PrescriptionProfile = {
        ...rx,
        pd_mm:
          dualPdMode && rx.pd_right && rx.pd_left
            ? Number((rx.pd_right + rx.pd_left).toFixed(1))
            : rx.pd_mm,
      };
      const res = await validatePrescription(payload);
      setRx(res.prescription);
      setValidationChecks(res.validation_checks);
      const hasBlockingFail = res.validation_checks.some((c) => c.status === "fail");
      if (!hasBlockingFail) {
        onApplyPrescription(res.prescription);
        onClose();
      }
    } catch {
      onApplyPrescription(rx);
      onClose();
    } finally {
      setValidating(false);
    }
  };

  if (!open) return null;

  const hasFail = validationChecks.some((c) => c.status === "fail");
  const isChildProfile = rx.patient_age_group === "child";
  const hasPediatricCheck = validationChecks.some((c) => c.rule === "rx_pediatric");
  const nonPediatricWarnings = rx.warnings.filter(
    (w) => !w.startsWith("Child/pediatric profile selected")
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/45 p-3 backdrop-blur-md sm:p-4">
      <div className="aurora-bg max-h-[92dvh] w-full max-w-4xl overflow-y-auto rounded-[24px] border border-white/85 p-4 shadow-2xl sm:rounded-[32px] sm:p-6 lg:max-h-[94vh]">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full bg-white/85 px-3 py-1 text-[11px] font-bold text-[#6d52df]">
              <Sparkles className="h-3.5 w-3.5" />
              Bedrock Vision Rx OCR + Deterministic Optical Validation
            </div>
            <h2 className="mt-1.5 text-xl font-extrabold text-[#191726]">
              Eye Prescription &amp; Lens Profile
            </h2>
          </div>
          <button
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs hover:bg-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left Column: Scan Paper Rx + Instant Demo Presets */}
          <div className="glass-tile flex flex-col justify-between rounded-[26px] p-4 lg:col-span-5">
            <div>
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-[#6d52df]">
                  1. Scan Doctor Prescription
                </span>
                {rx.source === "rx_scan" && rx.confidence > 0 && (
                  <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[10px] font-bold text-emerald-700">
                    OCR {Math.round(rx.confidence * 100)}%
                  </span>
                )}
              </div>

              <div className="relative flex aspect-[4/3] w-full items-center justify-center overflow-hidden rounded-2xl bg-[#191726]">
                <video
                  ref={videoRef}
                  playsInline
                  muted
                  className={`h-full w-full object-cover ${cameraActive ? "block" : "hidden"}`}
                />
                <canvas ref={canvasRef} className="hidden" />
                {!cameraActive && scanPreview && (
                  <img
                    src={scanPreview}
                    alt="Scanned prescription"
                    className="h-full w-full object-contain"
                  />
                )}
                {!cameraActive && !scanPreview && (
                  <div className="px-5 text-center text-white/80">
                    <FileText className="mx-auto h-9 w-9 text-[#b7a3ff]" />
                    <p className="mt-2 text-xs font-semibold">
                      Snap or upload your optometrist slip
                    </p>
                    <p className="mt-1 text-[11px] text-white/55">
                      Reads OD/OS SPH, CYL, AXIS, ADD, PD &amp; date automatically — editable before applying.
                    </p>
                  </div>
                )}
                {scanning && (
                  <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#191726]/75 text-white backdrop-blur-xs">
                    <Loader2 className="h-7 w-7 animate-spin text-[#b7a3ff]" />
                    <p className="mt-2 px-4 text-center text-xs font-semibold">{scanNotes}</p>
                  </div>
                )}
              </div>

              {cameraError && (
                <p className="mt-2 text-center text-[11px] font-medium text-amber-800">
                  {cameraError}
                </p>
              )}

              {!scanning && scanNotes && (
                <p className="mt-2 rounded-xl bg-[#f5f2ff] px-3 py-1.5 text-[11px] text-[#4c3899]">
                  {scanNotes}
                </p>
              )}

              <div className="mt-3 flex gap-2">
                {!cameraActive ? (
                  <button
                    type="button"
                    onClick={startCamera}
                    className="violet-pill flex flex-1 items-center justify-center gap-1.5 rounded-full py-2 text-xs font-bold text-white"
                  >
                    <Camera className="h-3.5 w-3.5" />
                    {scanPreview ? "Rescan Rx" : "Scan via Camera"}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={captureRxPhoto}
                    className="violet-pill flex flex-1 items-center justify-center gap-1.5 rounded-full py-2 text-xs font-bold text-white"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Capture &amp; Read Rx
                  </button>
                )}

                <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded-full bg-[#f3efff] px-4 py-2 text-xs font-bold text-[#6d52df] transition hover:bg-[#e8e1ff]">
                  <Upload className="h-3.5 w-3.5" />
                  Upload
                  <input
                    type="file"
                    accept="image/*"
                    onChange={handleFileUpload}
                    className="hidden"
                  />
                </label>
              </div>
            </div>

            {/* Instant Demo Rx Presets */}
            <div className="mt-4 border-t border-slate-100 pt-3">
              <p className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                Or Load a Sample Rx to Test Compatibility Rules
              </p>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-1">
                {RX_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => {
                      setRx({
                        ...preset.rx,
                        pd_mm: faceProfile?.pd_mm ?? preset.rx.pd_mm,
                      });
                      setDualPdMode(false);
                      setValidationChecks([]);
                      setScanNotes(`Loaded preset: ${preset.label}`);
                    }}
                    className="rounded-xl bg-[#f7f4ff] px-3 py-2 text-left transition hover:bg-[#ece6ff]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-bold text-[#191726]">
                        {preset.label}
                      </span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-bold text-[#6d52df]">
                        {preset.tag}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[10px] text-slate-500">{preset.note}</p>
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Right Column: Structured Editable Optometry Form */}
          <div className="glass-tile flex flex-col justify-between rounded-[26px] p-4 lg:col-span-7">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-[#6d52df]">
                  2. Verify or Enter Prescription Fields
                </span>
                <span className="text-[10px] font-medium text-slate-400">
                  0.25D steps · OD = Right · OS = Left
                </span>
              </div>

              {/* Standard OD / OS Optometry Grid */}
              <div className="overflow-x-auto rounded-2xl border border-[#e7e1ff] bg-white">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#efeaff] bg-[#f8f6ff] text-[10px] font-bold uppercase tracking-wider text-[#6d52df]">
                      <th className="px-3 py-2">Eye</th>
                      <th className="px-2 py-2">SPH (Power)</th>
                      <th className="px-2 py-2">CYL</th>
                      <th className="px-2 py-2">AXIS (1-180°)</th>
                      <th className="px-2 py-2">ADD (Near)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    <tr>
                      <td className="px-3 py-2.5 font-extrabold text-[#191726]">
                        Right (OD)
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          step="0.25"
                          min="-20"
                          max="20"
                          placeholder="0.00"
                          value={rx.sph_right ?? ""}
                          onChange={(e) =>
                            updateField("sph_right", parseOptionalNumber(e.target.value))
                          }
                          className="w-20 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          step="0.25"
                          min="-10"
                          max="10"
                          placeholder="0.00"
                          value={rx.cyl_right ?? ""}
                          onChange={(e) =>
                            updateField("cyl_right", parseOptionalNumber(e.target.value))
                          }
                          className="w-20 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          inputMode="numeric"
                          step="1"
                          min="1"
                          max="180"
                          placeholder="—"
                          value={rx.axis_right ?? ""}
                          onChange={(e) => {
                            const v = parseOptionalNumber(e.target.value);
                            updateField("axis_right", v !== null ? Math.round(v) : null);
                          }}
                          className="w-18 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          step="0.25"
                          min="0"
                          max="4.5"
                          placeholder="—"
                          value={rx.add_right ?? ""}
                          onChange={(e) =>
                            updateField("add_right", parseOptionalNumber(e.target.value))
                          }
                          className="w-18 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                    </tr>
                    <tr>
                      <td className="px-3 py-2.5 font-extrabold text-[#191726]">
                        Left (OS)
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          step="0.25"
                          min="-20"
                          max="20"
                          placeholder="0.00"
                          value={rx.sph_left ?? ""}
                          onChange={(e) =>
                            updateField("sph_left", parseOptionalNumber(e.target.value))
                          }
                          className="w-20 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          step="0.25"
                          min="-10"
                          max="10"
                          placeholder="0.00"
                          value={rx.cyl_left ?? ""}
                          onChange={(e) =>
                            updateField("cyl_left", parseOptionalNumber(e.target.value))
                          }
                          className="w-20 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          inputMode="numeric"
                          step="1"
                          min="1"
                          max="180"
                          placeholder="—"
                          value={rx.axis_left ?? ""}
                          onChange={(e) => {
                            const v = parseOptionalNumber(e.target.value);
                            updateField("axis_left", v !== null ? Math.round(v) : null);
                          }}
                          className="w-18 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="number"
                          step="0.25"
                          min="0"
                          max="4.5"
                          placeholder="—"
                          value={rx.add_left ?? ""}
                          onChange={(e) =>
                            updateField("add_left", parseOptionalNumber(e.target.value))
                          }
                          className="w-18 rounded-lg border border-[#dfd8ff] px-2 py-1.5 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
                        />
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              {/* PD (Binocular / Dual R-L) + Smart Selfie PD Merge */}
              <div className="rounded-2xl bg-[#f7f4ff] p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="text-[11px] font-bold text-[#191726]">
                    Pupillary Distance (PD mm)
                  </label>
                  <div className="flex items-center gap-2">
                    {faceProfile?.pd_mm && (
                      <button
                        type="button"
                        onClick={() => {
                          setDualPdMode(false);
                          updateField("pd_mm", faceProfile.pd_mm ?? null);
                        }}
                        className="rounded-full bg-white px-2.5 py-0.5 text-[10px] font-bold text-[#6d52df] ring-1 ring-[#d8ceff] hover:bg-[#efeaff]"
                      >
                        Use Selfie PD ({faceProfile.pd_mm}mm)
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setDualPdMode((d) => !d)}
                      className="text-[10px] font-bold text-[#6d52df] underline"
                    >
                      {dualPdMode ? "Switch to Single PD" : "Enter Dual R / L PD"}
                    </button>
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {!dualPdMode ? (
                    <input
                      type="number"
                      step="0.5"
                      min="46"
                      max="78"
                      placeholder="e.g. 62"
                      value={rx.pd_mm ?? ""}
                      onChange={(e) =>
                        updateField("pd_mm", parseOptionalNumber(e.target.value))
                      }
                      className="w-28 rounded-xl border border-[#dcd4ff] bg-white px-3 py-1.5 text-base font-bold text-[#191726] lg:text-xs touch-device:text-base"
                    />
                  ) : (
                    <>
                      <input
                        type="number"
                        step="0.5"
                        min="22"
                        max="40"
                        placeholder="Right PD (31)"
                        value={rx.pd_right ?? ""}
                        onChange={(e) =>
                          updateField("pd_right", parseOptionalNumber(e.target.value))
                        }
                        className="w-28 rounded-xl border border-[#dcd4ff] bg-white px-3 py-1.5 text-base font-bold text-[#191726] lg:text-xs touch-device:text-base"
                      />
                      <input
                        type="number"
                        step="0.5"
                        min="22"
                        max="40"
                        placeholder="Left PD (31)"
                        value={rx.pd_left ?? ""}
                        onChange={(e) =>
                          updateField("pd_left", parseOptionalNumber(e.target.value))
                        }
                        className="w-28 rounded-xl border border-[#dcd4ff] bg-white px-3 py-1.5 text-base font-bold text-[#191726] lg:text-xs touch-device:text-base"
                      />
                    </>
                  )}
                  <div className="flex items-center gap-1.5 sm:ml-auto">
                    <span className="text-[10px] font-semibold text-slate-500">Rx Date:</span>
                    <input
                      type="date"
                      value={rx.rx_date || ""}
                      onChange={(e) => updateField("rx_date", e.target.value || null)}
                      className="rounded-xl border border-[#dcd4ff] bg-white px-2.5 py-1 text-base font-semibold text-[#191726] lg:text-[11px] touch-device:text-base"
                    />
                  </div>
                </div>
              </div>

              {/* Usage, Lens Type, Coating Preference & Age Group */}
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="text-[10px] font-bold uppercase text-slate-400">
                    Rx Type
                  </label>
                  <select
                    value={rx.rx_type}
                    onChange={(e) => updateField("rx_type", e.target.value as RxType)}
                    className="mt-1 w-full rounded-xl border border-[#e3dcff] bg-white px-2.5 py-1.5 text-base font-semibold text-[#191726] lg:text-xs touch-device:text-base"
                  >
                    <option value="single_vision">Single Vision</option>
                    <option value="computer">Computer / Desk</option>
                    <option value="progressive">Progressive</option>
                    <option value="bifocal">Bifocal</option>
                    <option value="reading">Reading Only</option>
                    <option value="zero_power">Zero Power</option>
                  </select>
                </div>

                <div>
                  <label className="text-[10px] font-bold uppercase text-slate-400">
                    Lens Coating
                  </label>
                  <select
                    value={rx.lens_preference}
                    onChange={(e) =>
                      updateField("lens_preference", e.target.value as LensPreference)
                    }
                    className="mt-1 w-full rounded-xl border border-[#e3dcff] bg-white px-2.5 py-1.5 text-base font-semibold text-[#191726] lg:text-xs touch-device:text-base"
                  >
                    <option value="clear">Clear Anti-Glare</option>
                    <option value="blue_cut">Blue-Cut Screen</option>
                    <option value="photochromic">Photochromic (Sun)</option>
                    <option value="driving_ag">Night-Drive AG</option>
                    <option value="polarized_sun">Polarized Sun</option>
                  </select>
                </div>

                <div>
                  <label className="text-[10px] font-bold uppercase text-slate-400">
                    Primary Use
                  </label>
                  <select
                    value={rx.activity_use}
                    onChange={(e) =>
                      updateField("activity_use", e.target.value as ActivityUse)
                    }
                    className="mt-1 w-full rounded-xl border border-[#e3dcff] bg-white px-2.5 py-1.5 text-base font-semibold text-[#191726] lg:text-xs touch-device:text-base"
                  >
                    <option value="everyday">Everyday</option>
                    <option value="screen_office">Office / Coding</option>
                    <option value="driving">Driving</option>
                    <option value="sports_active">Sports / Active</option>
                    <option value="reading">Reading</option>
                  </select>
                </div>

                <div>
                  <label className="text-[10px] font-bold uppercase text-slate-400">
                    Wearer Age
                  </label>
                  <select
                    value={rx.patient_age_group}
                    onChange={(e) =>
                      updateField("patient_age_group", e.target.value as PatientAgeGroup)
                    }
                    className="mt-1 w-full rounded-xl border border-[#e3dcff] bg-white px-2.5 py-1.5 text-base font-semibold text-[#191726] lg:text-xs touch-device:text-base"
                  >
                    <option value="adult">Adult (18–44)</option>
                    <option value="senior">45+ (Presbyopia)</option>
                    <option value="teen">Teen (12–17)</option>
                    <option value="child">Child (&lt;12)</option>
                  </select>
                </div>
              </div>

              {/* Live Pediatric Guardrail Banner */}
              {isChildProfile && !hasPediatricCheck && (
                <div className="flex items-start gap-2 rounded-xl bg-amber-50 px-3 py-2 text-[11px] text-amber-900 ring-1 ring-amber-200">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <div>
                    <span className="font-bold">Pediatric Safety:</span>{" "}
                    Our catalog carries adult &amp; teen (15+) frames — children under 12 need flexible pediatric frames (PD 46–56mm) + shatterproof Polycarbonate lenses from a pediatric optician. Switch to <span className="font-semibold">Teen (12–17)</span> or <span className="font-semibold">Adult</span> if shopping for ages 12+.
                  </div>
                </div>
              )}

              {/* Validation & Clinical Advisories */}
              {validationChecks.length > 0 && (
                <div className="space-y-1.5">
                  {validationChecks.map((chk, idx) => (
                    <ValidationPill key={idx} check={chk} />
                  ))}
                </div>
              )}

              {nonPediatricWarnings.length > 0 && validationChecks.length === 0 && (
                <div className="space-y-1">
                  {nonPediatricWarnings.map((w, idx) => (
                    <div
                      key={idx}
                      className="flex items-start gap-2 rounded-xl bg-amber-50 px-3 py-2 text-[11px] text-amber-900 ring-1 ring-amber-200"
                    >
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="mt-4 space-y-2">
              <button
                type="button"
                disabled={validating || scanning}
                onClick={handleValidateAndApply}
                className="violet-pill flex w-full items-center justify-center gap-2 rounded-full py-3 text-xs font-bold text-white transition disabled:opacity-50"
              >
                {validating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="h-4 w-4" />
                )}
                {hasFail
                  ? "Fix Flagged Field Above & Re-Verify"
                  : hasCartItems
                    ? "Apply Prescription & Re-Verify Cart Lenses"
                    : isChildProfile
                      ? "Apply Prescription & View Pediatric Guidance"
                      : "Apply Prescription & Find Compatible Frames + Lenses"}
              </button>
              <p className="text-center text-[10px] text-slate-400">
                Optical guidance only — confirm prism, extreme powers (&gt;±8D), or pediatric fits with an optician.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
