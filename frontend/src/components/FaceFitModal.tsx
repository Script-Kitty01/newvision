import { useEffect, useRef, useState } from "react";
import { FaceLandmarker, FilesetResolver } from "@mediapipe/tasks-vision";
import {
  Camera,
  CheckCircle2,
  Loader2,
  RefreshCw,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { analyzeFace } from "../api";
import type {
  CapturedSelfie,
  EyeAnchor,
  FaceFitProfile,
  FaceProportion,
  FaceShape,
} from "../types";

interface FaceFitModalProps {
  open: boolean;
  existingProfile: FaceFitProfile | null;
  onClose: () => void;
  onApplyProfile: (profile: FaceFitProfile, selfie?: CapturedSelfie) => void;
}

const FACE_SHAPES: FaceShape[] = ["Oval", "Round", "Square", "Heart", "Oblong"];
const SKIN_TONES = [
  "Wheatish Fair",
  "Wheatish",
  "Wheatish Brown",
  "Brown",
  "Dark Brown",
  "Very Dark",
];
const PROPORTIONS: FaceProportion[] = ["balanced", "wide / short", "long / narrow"];

const SAMPLE_PRESETS: Array<{
  label: string;
  shape: FaceShape;
  prop: FaceProportion;
  tone: string;
  pd: number;
  note: string;
}> = [
  {
    label: "Square · Wide Fit",
    shape: "Square",
    prop: "wide / short",
    tone: "Brown",
    pd: 65,
    note: "Strong jawline → softened by Round/Oval/Aviator frames",
  },
  {
    label: "Round · Medium Fit",
    shape: "Round",
    prop: "balanced",
    tone: "Wheatish",
    pd: 62,
    note: "Soft cheeks → structured by Rectangle/Square/Geometric",
  },
  {
    label: "Heart · Narrow Fit",
    shape: "Heart",
    prop: "long / narrow",
    tone: "Wheatish Fair",
    pd: 58.5,
    note: "Wider forehead → balanced by Round/Cat Eye/Aviator",
  },
  {
    label: "Oblong · Balanced",
    shape: "Oblong",
    prop: "long / narrow",
    tone: "Dark Brown",
    pd: 63,
    note: "Elongated profile → balanced by taller Square/Aviator",
  },
];

let cachedLandmarker: FaceLandmarker | null = null;

async function getFaceLandmarker(): Promise<FaceLandmarker> {
  if (cachedLandmarker) return cachedLandmarker;
  const resolver = await FilesetResolver.forVisionTasks(
    "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.22-rc.20250304/wasm"
  );
  const modelAssetPath =
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";
  try {
    cachedLandmarker = await FaceLandmarker.createFromOptions(resolver, {
      baseOptions: { modelAssetPath, delegate: "GPU" },
      runningMode: "IMAGE",
      numFaces: 1,
    });
  } catch {
    cachedLandmarker = await FaceLandmarker.createFromOptions(resolver, {
      baseOptions: { modelAssetPath, delegate: "CPU" },
      runningMode: "IMAGE",
      numFaces: 1,
    });
  }
  return cachedLandmarker;
}

function extractGeometry(
  landmarks: Array<{ x: number; y: number }>,
  width: number,
  height: number
): { metrics: Record<string, number>; anchor: EyeAnchor } {
  const px = (idx: number) => ({
    x: landmarks[idx].x * width,
    y: landmarks[idx].y * height,
  });
  const dist = (a: { x: number; y: number }, b: { x: number; y: number }) =>
    Math.hypot(a.x - b.x, a.y - b.y);

  // Canonical MediaPipe FaceMesh indices
  const foreheadTop = px(10);
  const chin = px(152);
  const leftCheek = px(234);
  const rightCheek = px(454);
  const leftForehead = px(54);
  const rightForehead = px(284);
  const leftJaw = px(172);
  const rightJaw = px(397);
  const leftEyeOuter = px(33);
  const rightEyeOuter = px(263);
  const noseBridge = px(168);

  const faceLength = dist(foreheadTop, chin);
  const cheekWidth = Math.max(1, dist(leftCheek, rightCheek));
  const foreheadWidth = dist(leftForehead, rightForehead);
  const jawWidth = Math.max(1, dist(leftJaw, rightJaw));
  const outerEyeSpan = dist(leftEyeOuter, rightEyeOuter);

  // Estimate PD (adult human cheekbone width averages ~138mm; map eye-center ratio to 56-68mm)
  const ipdRatio = outerEyeSpan / cheekWidth;
  const estPd = Math.min(68, Math.max(56, Number((ipdRatio * 94).toFixed(1))));

  return {
    metrics: {
      length_to_width: Number((faceLength / cheekWidth).toFixed(3)),
      jaw_to_cheek: Number((jawWidth / cheekWidth).toFixed(3)),
      forehead_to_jaw: Number((foreheadWidth / jawWidth).toFixed(3)),
      estimated_pd_mm: estPd,
    },
    anchor: {
      leftEyeOuter,
      rightEyeOuter,
      noseBridge,
      faceWidthPx: cheekWidth,
    },
  };
}

function drawGeometryOverlay(
  ctx: CanvasRenderingContext2D,
  landmarks: Array<{ x: number; y: number }>,
  width: number,
  height: number
) {
  const px = (idx: number) => ({
    x: landmarks[idx].x * width,
    y: landmarks[idx].y * height,
  });

  const drawSegment = (aIdx: number, bIdx: number, color: string, label: string) => {
    const a = px(aIdx);
    const b = px(bIdx);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.5;
    ctx.setLineDash([6, 4]);
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();

    ctx.setLineDash([]);
    ctx.fillStyle = color;
    for (const pt of [a, b]) {
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 4.5, 0, Math.PI * 2);
      ctx.fill();
    }

    const midX = (a.x + b.x) / 2;
    const midY = (a.y + b.y) / 2;
    ctx.font = "600 11px Plus Jakarta Sans, sans-serif";
    const textW = ctx.measureText(label).width;
    ctx.fillStyle = "rgba(25, 23, 38, 0.78)";
    ctx.beginPath();
    ctx.roundRect(midX - textW / 2 - 6, midY - 10, textW + 12, 20, 10);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.fillText(label, midX - textW / 2, midY + 4);
    ctx.restore();
  };

  drawSegment(54, 284, "#a78bfa", "Forehead");
  drawSegment(234, 454, "#38bdf8", "Cheekbones");
  drawSegment(172, 397, "#f472b6", "Jawline");
  drawSegment(10, 152, "#34d399", "Face Length");
}

export function FaceFitModal({
  open,
  existingProfile,
  onClose,
  onApplyProfile,
}: FaceFitModalProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [captured, setCaptured] = useState<CapturedSelfie | null>(null);
  const [resultProfile, setResultProfile] = useState<FaceFitProfile | null>(
    existingProfile
  );
  const [statusText, setStatusText] = useState("");

  useEffect(() => {
    setResultProfile(existingProfile);
  }, [existingProfile]);

  useEffect(() => {
    if (!open) {
      stopCamera();
    }
    return () => stopCamera();
  }, [open]);

  const stopCamera = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setCameraActive(false);
  };

  const startCamera = async () => {
    setCameraError("");
    setCaptured(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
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
        "Camera access unavailable — upload a selfie photo or pick a sample face profile below."
      );
    }
  };

  const runAnalysisOnCanvas = async (canvas: HTMLCanvasElement, cleanDataUrl: string) => {
    setAnalyzing(true);
    setStatusText("Running MediaPipe Face Landmarker geometry...");
    let metrics: Record<string, number> = {};
    let anchor: EyeAnchor | undefined;

    try {
      const landmarker = await getFaceLandmarker();
      const det = landmarker.detect(canvas);
      if (det.faceLandmarks && det.faceLandmarks.length > 0) {
        const lms = det.faceLandmarks[0];
        const extracted = extractGeometry(lms, canvas.width, canvas.height);
        metrics = extracted.metrics;
        anchor = extracted.anchor;
        const ctx = canvas.getContext("2d");
        if (ctx) {
          drawGeometryOverlay(ctx, lms, canvas.width, canvas.height);
        }
      }
    } catch {
      // MediaPipe fallback: still run Bedrock Claude Vision directly on the selfie
    }

    const capturedSelfie: CapturedSelfie = {
      dataUrl: cleanDataUrl,
      width: canvas.width,
      height: canvas.height,
      anchor,
    };
    setCaptured(capturedSelfie);

    setStatusText("Analyzing face structure & undertone with AWS Bedrock Claude Vision...");
    try {
      const profile = await analyzeFace({
        image_base64: cleanDataUrl,
        geometry_metrics: metrics,
      });
      setResultProfile(profile);
      setStatusText("");
    } catch {
      setStatusText("Analysis completed with geometric baseline.");
    } finally {
      setAnalyzing(false);
    }
  };

  const captureFromWebcam = async () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    canvas.width = video.videoWidth || 640;
    canvas.height = video.videoHeight || 480;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const cleanDataUrl = canvas.toDataURL("image/jpeg", 0.85);
    stopCamera();
    await runAnalysisOnCanvas(canvas, cleanDataUrl);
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
        const maxDim = 640;
        const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        const cleanDataUrl = canvas.toDataURL("image/jpeg", 0.85);
        stopCamera();
        await runAnalysisOnCanvas(canvas, cleanDataUrl);
      };
      img.src = String(reader.result);
    };
    reader.readAsDataURL(file);
  };

  const applySamplePreset = async (preset: (typeof SAMPLE_PRESETS)[number]) => {
    setAnalyzing(true);
    setStatusText("Generating cohort-backed fit profile...");
    try {
      const profile = await analyzeFace({
        geometry_metrics: {
          estimated_pd_mm: preset.pd,
          length_to_width:
            preset.prop === "long / narrow"
              ? 1.5
              : preset.prop === "wide / short"
                ? 1.2
                : 1.34,
          jaw_to_cheek: preset.shape === "Square" ? 0.88 : 0.77,
          forehead_to_jaw: preset.shape === "Heart" ? 1.22 : 1.04,
        },
      });
      setResultProfile({
        ...profile,
        face_shape: preset.shape,
        face_proportion: preset.prop,
        skin_tone: preset.tone,
        pd_mm: preset.pd,
      });
    } finally {
      setAnalyzing(false);
      setStatusText("");
    }
  };

  const handleManualOverride = (patch: Partial<FaceFitProfile>) => {
    if (!resultProfile) return;
    setResultProfile({ ...resultProfile, ...patch });
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/45 p-4 backdrop-blur-md">
      <div className="aurora-bg max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-[32px] border border-white/85 p-6 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full bg-white/85 px-3 py-1 text-[11px] font-bold text-[#6d52df]">
              <Sparkles className="h-3.5 w-3.5" />
              MediaPipe Landmarks + AWS Bedrock Vision
            </div>
            <h2 className="mt-1.5 text-xl font-extrabold text-[#191726]">
              Selfie Face Structure Analyzer
            </h2>
          </div>
          <button
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs hover:bg-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-5 md:grid-cols-2">
          {/* Left: Camera / Upload / Geometry Canvas */}
          <div className="glass-tile flex flex-col items-center justify-between rounded-[26px] p-4">
            <div className="relative flex aspect-[4/3] w-full items-center justify-center overflow-hidden rounded-2xl bg-[#191726]">
              <video
                ref={videoRef}
                playsInline
                muted
                className={`h-full w-full object-cover ${cameraActive ? "block" : "hidden"}`}
              />
              <canvas
                ref={canvasRef}
                className={`h-full w-full object-contain ${!cameraActive && captured ? "block" : "hidden"}`}
              />
              {!cameraActive && !captured && (
                <div className="px-6 text-center text-white/80">
                  <Camera className="mx-auto h-10 w-10 text-[#b7a3ff]" />
                  <p className="mt-2 text-xs font-semibold">
                    Take a quick selfie or upload a front-facing photo
                  </p>
                  <p className="mt-1 text-[11px] text-white/55">
                    We measure forehead, cheekbone &amp; jaw ratios live — and enable 2D Virtual Try-On!
                  </p>
                </div>
              )}
              {analyzing && (
                <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#191726]/70 text-white backdrop-blur-xs">
                  <Loader2 className="h-7 w-7 animate-spin text-[#b7a3ff]" />
                  <p className="mt-2 px-4 text-center text-xs font-semibold">{statusText}</p>
                </div>
              )}
            </div>

            {cameraError && (
              <p className="mt-2 text-center text-[11px] font-medium text-amber-800">
                {cameraError}
              </p>
            )}

            <div className="mt-3 flex w-full flex-wrap gap-2">
              {!cameraActive ? (
                <button
                  onClick={startCamera}
                  className="violet-pill flex flex-1 items-center justify-center gap-1.5 rounded-full py-2.5 text-xs font-bold text-white"
                >
                  <Camera className="h-4 w-4" />
                  {captured ? "Retake Selfie" : "Open Camera"}
                </button>
              ) : (
                <button
                  onClick={captureFromWebcam}
                  className="violet-pill flex flex-1 items-center justify-center gap-1.5 rounded-full py-2.5 text-xs font-bold text-white"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  Capture &amp; Analyze
                </button>
              )}

              <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded-full bg-[#f3efff] px-4 py-2.5 text-xs font-bold text-[#6d52df] transition hover:bg-[#e8e1ff]">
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

            {/* Instant Webcam-Free Sample Presets */}
            <div className="mt-4 w-full border-t border-slate-100 pt-3">
              <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-400">
                No webcam? Test a Face Profile Preset
              </p>
              <div className="grid grid-cols-2 gap-1.5">
                {SAMPLE_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    onClick={() => applySamplePreset(preset)}
                    disabled={analyzing}
                    className="rounded-xl bg-[#f7f4ff] px-2.5 py-2 text-left transition hover:bg-[#ece6ff]"
                  >
                    <div className="text-[11px] font-bold text-[#191726]">{preset.label}</div>
                    <div className="line-clamp-1 text-[10px] text-slate-500">{preset.note}</div>
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Right: Structured Fit Profile & Manual Overrides */}
          <div className="glass-tile flex flex-col justify-between rounded-[26px] p-4">
            {resultProfile ? (
              <div className="space-y-3.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold uppercase tracking-wider text-[#6d52df]">
                    Extracted Fit Profile
                  </span>
                  <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700">
                    {Math.round(resultProfile.confidence * 100)}% match
                  </span>
                </div>

                {/* Editable Face Shape */}
                <div>
                  <label className="text-[11px] font-bold text-slate-500">
                    Face Shape (tap to override)
                  </label>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {FACE_SHAPES.map((fs) => (
                      <button
                        key={fs}
                        onClick={() => handleManualOverride({ face_shape: fs })}
                        className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                          resultProfile.face_shape === fs
                            ? "violet-pill text-white"
                            : "bg-[#f4f1fc] text-slate-600 hover:bg-[#eae4ff]"
                        }`}
                      >
                        {fs}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Editable Proportion */}
                <div>
                  <label className="text-[11px] font-bold text-slate-500">
                    Face Proportion / Fit Width
                  </label>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {PROPORTIONS.map((fp) => (
                      <button
                        key={fp}
                        onClick={() => handleManualOverride({ face_proportion: fp })}
                        className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                          resultProfile.face_proportion === fp
                            ? "violet-pill text-white"
                            : "bg-[#f4f1fc] text-slate-600 hover:bg-[#eae4ff]"
                        }`}
                      >
                        {fp}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Editable Skin Tone */}
                <div>
                  <label className="text-[11px] font-bold text-slate-500">
                    Skin Tone Harmony
                  </label>
                  <select
                    value={resultProfile.skin_tone}
                    onChange={(e) => handleManualOverride({ skin_tone: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-[#e3dcff] bg-white px-3 py-2 text-xs font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none"
                  >
                    {SKIN_TONES.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Recommended Shapes */}
                <div className="rounded-2xl bg-[#f7f4ff] p-3">
                  <p className="text-[11px] font-bold text-[#191726]">
                    Recommended Frame Shapes
                  </p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {resultProfile.recommended_frame_shapes.map((s) => (
                      <span
                        key={s}
                        className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-bold text-[#6d52df] ring-1 ring-[#e2daff]"
                      >
                        ✓ {s}
                      </span>
                    ))}
                  </div>
                  {resultProfile.reasoning && (
                    <p className="mt-2 text-[11px] leading-relaxed text-slate-600">
                      {resultProfile.reasoning}
                    </p>
                  )}
                </div>

                {/* Measured Ratios */}
                {Object.keys(resultProfile.geometry_metrics).length > 0 && (
                  <div className="grid grid-cols-2 gap-1.5 text-[10px]">
                    {Object.entries(resultProfile.geometry_metrics).map(([k, v]) => (
                      <div
                        key={k}
                        className="rounded-xl bg-white px-2.5 py-1.5 ring-1 ring-slate-100"
                      >
                        <span className="text-slate-400">{k.replace(/_/g, " ")}:</span>{" "}
                        <strong className="text-[#191726]">{v}</strong>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="flex flex-1 flex-col items-center justify-center py-10 text-center">
                <RefreshCw className="h-8 w-8 text-[#b7a3ff]" />
                <p className="mt-3 text-sm font-bold text-[#191726]">
                  Waiting for Selfie or Preset
                </p>
                <p className="mt-1 max-w-[240px] text-xs text-slate-500">
                  Capture a selfie, upload a photo, or choose a preset on the left to personalize
                  every recommendation &amp; verification check.
                </p>
              </div>
            )}

            <button
              disabled={!resultProfile}
              onClick={() => {
                if (resultProfile) {
                  onApplyProfile(resultProfile, captured || undefined);
                  onClose();
                }
              }}
              className="violet-pill mt-4 w-full rounded-full py-3 text-xs font-bold text-white transition disabled:cursor-not-allowed disabled:opacity-40"
            >
              Apply Face Fit to Shopping Agent
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
