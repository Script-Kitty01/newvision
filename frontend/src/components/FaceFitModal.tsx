import { useEffect, useRef, useState } from "react";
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
  FaceFitProfile,
  FaceProportion,
  FaceShape,
} from "../types";
import { detectSelfieFromCanvas } from "../utils/faceLandmarks";

interface FaceFitModalProps {
  open: boolean;
  existingProfile: FaceFitProfile | null;
  onClose: () => void;
  onApplyProfile: (
    profile: FaceFitProfile,
    selfie?: CapturedSelfie,
    options?: { autoRecommend?: boolean }
  ) => void;
  onOpenRxModal?: () => void;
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

const FALLBACK_SHAPE_RULES: Record<FaceShape, { recommend: string[]; avoid: string[] }> = {
  Round: {
    recommend: ["Rectangle", "Square", "Geometric", "Cat Eye", "Clubmaster"],
    avoid: ["Round", "Oval"],
  },
  Square: {
    recommend: ["Round", "Oval", "Aviator", "Cat Eye", "Clubmaster"],
    avoid: ["Square", "Rectangle"],
  },
  Oval: {
    recommend: ["Rectangle", "Square", "Round", "Aviator", "Cat Eye", "Geometric", "Clubmaster"],
    avoid: [],
  },
  Heart: {
    recommend: ["Round", "Oval", "Aviator", "Rectangle", "Cat Eye"],
    avoid: ["Square"],
  },
  Oblong: {
    recommend: ["Square", "Round", "Aviator", "Geometric", "Clubmaster", "Cat Eye"],
    avoid: ["Rectangle"],
  },
};

const FALLBACK_SKIN_COLORS: Record<string, string[]> = {
  "Wheatish Fair": ["Black", "Blue", "Tortoise", "Rose Gold", "Silver", "Grey", "Transparent"],
  Wheatish: ["Gold", "Brown", "Tortoise", "Black", "Green", "Gunmetal"],
  "Wheatish Brown": ["Gold", "Brown", "Tortoise", "Black", "Blue", "Copper"],
  Brown: ["Gold", "Tortoise", "Brown", "Black", "Rose Gold", "Green", "Blue"],
  "Dark Brown": ["Gold", "Crystal", "Transparent", "Tortoise", "Blue", "Silver", "Red"],
  "Very Dark": ["Gold", "Silver", "Crystal", "Transparent", "Rose Gold", "Blue", "Red"],
};

const FALLBACK_PROPORTION_SIZES: Record<FaceProportion, string[]> = {
  "wide / short": ["Wide", "Extra Wide", "Medium"],
  balanced: ["Medium", "Wide", "Narrow"],
  "long / narrow": ["Narrow", "Extra Narrow", "Medium"],
};

function buildFallbackFaceProfile(
  metrics: Record<string, number>,
  overrides?: {
    face_shape?: FaceShape;
    face_proportion?: FaceProportion;
    skin_tone?: string;
    pd_mm?: number;
    source?: "selfie" | "manual";
  }
): FaceFitProfile {
  const lengthToWidth = metrics.length_to_width ?? 1.32;
  const jawToCheek = metrics.jaw_to_cheek ?? 0.8;
  const foreheadToJaw = metrics.forehead_to_jaw ?? 1.05;

  let geoShape: FaceShape;
  let geoProp: FaceProportion;
  if (lengthToWidth >= 1.46) {
    geoProp = "long / narrow";
    geoShape = "Oblong";
  } else if (lengthToWidth <= 1.24) {
    geoProp = "wide / short";
    geoShape = jawToCheek >= 0.84 ? "Square" : "Round";
  } else {
    geoProp = "balanced";
    if (foreheadToJaw >= 1.18 && jawToCheek <= 0.78) {
      geoShape = "Heart";
    } else if (jawToCheek >= 0.86) {
      geoShape = "Square";
    } else {
      geoShape = "Oval";
    }
  }

  const faceShape = overrides?.face_shape ?? geoShape;
  const faceProportion = overrides?.face_proportion ?? geoProp;
  const skinTone = overrides?.skin_tone ?? "Brown";
  const pdMm = overrides?.pd_mm ?? metrics.estimated_pd_mm ?? null;
  const rules = FALLBACK_SHAPE_RULES[faceShape];
  const colors = FALLBACK_SKIN_COLORS[skinTone] ?? FALLBACK_SKIN_COLORS.Brown;
  const sizes =
    pdMm != null
      ? pdMm < 60
        ? ["Narrow", "Extra Narrow", "Medium"]
        : pdMm > 64
          ? ["Wide", "Extra Wide", "Medium"]
          : ["Medium", "Wide", "Narrow"]
      : FALLBACK_PROPORTION_SIZES[faceProportion];

  return {
    face_shape: faceShape,
    skin_tone: skinTone,
    face_proportion: faceProportion,
    recommended_frame_shapes: rules.recommend,
    avoid_frame_shapes: rules.avoid,
    recommended_sizes: sizes,
    recommended_colors: colors,
    pd_mm: pdMm,
    source: overrides?.source ?? "selfie",
    confidence: Object.keys(metrics).length > 0 ? 0.78 : 0.7,
    reasoning: `${faceShape} face (${faceProportion}) pairs best with ${rules.recommend.slice(0, 3).join(", ")} frames to balance facial angles; ${skinTone} skin tone complements ${colors.slice(0, 3).join(", ")} finishes.`,
    geometry_metrics: metrics,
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
  onOpenRxModal,
}: FaceFitModalProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const resultPanelRef = useRef<HTMLDivElement>(null);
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

    const { selfie: capturedSelfie, metrics, landmarks } = await detectSelfieFromCanvas(
      canvas,
      cleanDataUrl
    );
    if (landmarks) {
      const ctx = canvas.getContext("2d");
      if (ctx) {
        drawGeometryOverlay(ctx, landmarks, canvas.width, canvas.height);
      }
    }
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
      setResultProfile(buildFallbackFaceProfile(metrics, { source: "selfie" }));
      setStatusText("");
    } finally {
      setAnalyzing(false);
      setTimeout(() => {
        resultPanelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }, 60);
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
    const presetMetrics = {
      estimated_pd_mm: preset.pd,
      length_to_width:
        preset.prop === "long / narrow"
          ? 1.5
          : preset.prop === "wide / short"
            ? 1.2
            : 1.34,
      jaw_to_cheek: preset.shape === "Square" ? 0.88 : 0.77,
      forehead_to_jaw: preset.shape === "Heart" ? 1.22 : 1.04,
    };
    try {
      const profile = await analyzeFace({
        geometry_metrics: presetMetrics,
      });
      const rules = FALLBACK_SHAPE_RULES[preset.shape];
      const colors = FALLBACK_SKIN_COLORS[preset.tone] ?? profile.recommended_colors;
      setResultProfile({
        ...profile,
        face_shape: preset.shape,
        face_proportion: preset.prop,
        skin_tone: preset.tone,
        pd_mm: preset.pd,
        recommended_frame_shapes: rules.recommend,
        avoid_frame_shapes: rules.avoid,
        recommended_colors: colors,
        reasoning: `${preset.shape} face (${preset.prop}) pairs best with ${rules.recommend.slice(0, 3).join(", ")} frames to balance facial angles; ${preset.tone} skin tone complements ${colors.slice(0, 3).join(", ")} finishes.`,
      });
    } catch {
      setResultProfile(
        buildFallbackFaceProfile(presetMetrics, {
          face_shape: preset.shape,
          face_proportion: preset.prop,
          skin_tone: preset.tone,
          pd_mm: preset.pd,
          source: "manual",
        })
      );
    } finally {
      setAnalyzing(false);
      setStatusText("");
      setTimeout(() => {
        resultPanelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }, 60);
    }
  };

  const handleManualOverride = (patch: Partial<FaceFitProfile>) => {
    if (!resultProfile) return;
    const nextShape = patch.face_shape ?? resultProfile.face_shape;
    const nextProp = patch.face_proportion ?? resultProfile.face_proportion;
    const nextTone = patch.skin_tone ?? resultProfile.skin_tone;
    const rules = FALLBACK_SHAPE_RULES[nextShape];
    setResultProfile({
      ...resultProfile,
      ...patch,
      recommended_frame_shapes: rules ? rules.recommend : resultProfile.recommended_frame_shapes,
      avoid_frame_shapes: rules ? rules.avoid : resultProfile.avoid_frame_shapes,
      recommended_colors: FALLBACK_SKIN_COLORS[nextTone] ?? resultProfile.recommended_colors,
      recommended_sizes:
        patch.face_proportion && !resultProfile.pd_mm
          ? FALLBACK_PROPORTION_SIZES[nextProp]
          : resultProfile.recommended_sizes,
    });
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/45 p-3 backdrop-blur-md sm:p-4">
      <div className="aurora-bg max-h-[92dvh] w-full max-w-3xl overflow-y-auto rounded-[24px] border border-white/85 p-4 shadow-2xl sm:rounded-[32px] sm:p-6 lg:max-h-[92vh]">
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
          <div
            ref={resultPanelRef}
            className="glass-tile flex flex-col justify-between rounded-[26px] p-4"
          >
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
                    className="mt-1 w-full rounded-xl border border-[#e3dcff] bg-white px-3 py-2 text-base font-semibold text-[#191726] focus:border-[#7c62e8] focus:outline-none lg:text-xs touch-device:text-base"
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

            <div className="mt-4 flex flex-col gap-2">
              <button
                disabled={!resultProfile}
                onClick={() => {
                  if (resultProfile) {
                    onApplyProfile(resultProfile, captured || undefined, {
                      autoRecommend: true,
                    });
                    onClose();
                  }
                }}
                className="violet-pill w-full rounded-full py-3 text-xs font-bold text-white transition disabled:cursor-not-allowed disabled:opacity-40"
              >
                Apply Face Fit &amp; Find Matching Frames
              </button>
              {onOpenRxModal && (
                <button
                  type="button"
                  onClick={() => {
                    if (resultProfile) {
                      onApplyProfile(resultProfile, captured || undefined, {
                        autoRecommend: false,
                      });
                    }
                    onClose();
                    onOpenRxModal();
                  }}
                  className="w-full rounded-full bg-[#f3efff] py-2.5 text-xs font-bold text-[#6d52df] transition hover:bg-[#e8e1ff]"
                >
                  {resultProfile
                    ? "Apply Face Fit & Scan / Add Prescription →"
                    : "Skip to Prescription Scan / Entry →"}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
