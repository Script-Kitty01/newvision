import { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  Download,
  Loader2,
  Move,
  RotateCcw,
  RotateCw,
  ShoppingCart,
  SlidersHorizontal,
  Sparkles,
  Upload,
  User,
  X,
} from "lucide-react";
import { generateTryOnFront, getProxiedImageUrl } from "../api";
import type { CapturedSelfie, EyewearProduct } from "../types";
import {
  detectSelfieFromCanvas,
  extractFrameCutout,
  type FrameCutout,
} from "../utils/faceLandmarks";

interface TryOnModalProps {
  product: EyewearProduct | null;
  candidates?: EyewearProduct[];
  selfie: CapturedSelfie | null;
  isInCart?: boolean;
  isAddingToCart?: boolean;
  onCaptureSelfie: (selfie: CapturedSelfie) => void;
  onSelectProduct?: (product: EyewearProduct) => void;
  onAddToCart?: (product: EyewearProduct) => void;
  onClose: () => void;
}

const CANVAS_W = 600;
const CANVAS_H = 450;

export function TryOnModal({
  product,
  candidates = [],
  selfie,
  isInCart = false,
  isAddingToCart = false,
  onCaptureSelfie,
  onSelectProduct,
  onAddToCart,
  onClose,
}: TryOnModalProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const cameraReqIdRef = useRef(0);
  const dragStateRef = useRef<{
    pointerId: number;
    startClientX: number;
    startClientY: number;
    startX: number;
    startY: number;
  } | null>(null);

  const [mode, setMode] = useState<"camera" | "preview">("preview");
  const [cameraStarting, setCameraStarting] = useState(false);
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState("");
  const [detectingFace, setDetectingFace] = useState(false);
  const [landmarkNotice, setLandmarkNotice] = useState("");

  const [faceImg, setFaceImg] = useState<HTMLImageElement | null>(null);
  const [frameCutout, setFrameCutout] = useState<FrameCutout | null>(null);
  const [overlaySource, setOverlaySource] = useState<"claude" | "cutout" | null>(null);
  const [preferredSource, setPreferredSource] = useState<"auto" | "cutout" | "claude">("auto");
  const [loadingFrame, setLoadingFrame] = useState(false);
  const [frameError, setFrameError] = useState("");

  const [scaleAdjust, setScaleAdjust] = useState(1.0);
  const [xOffset, setXOffset] = useState(0);
  const [yOffset, setYOffset] = useState(0);
  const [tiltDeg, setTiltDeg] = useState(0);
  const [isDragging, setIsDragging] = useState(false);

  const stopCamera = useCallback(() => {
    cameraReqIdRef.current += 1;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
    setCameraStarting(false);
  }, []);

  const startCamera = useCallback(async () => {
    stopCamera();
    const reqId = ++cameraReqIdRef.current;
    setMode("camera");
    setCameraError("");
    setCameraStarting(true);

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setCameraStarting(false);
      setCameraError(
        "Camera access isn't supported in this browser — upload a front-facing photo below instead."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 960 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      if (reqId !== cameraReqIdRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }

      streamRef.current = stream;
      setCameraActive(true);
      setCameraStarting(false);

      requestAnimationFrame(() => {
        if (videoRef.current && streamRef.current === stream) {
          videoRef.current.srcObject = stream;
          videoRef.current.play().catch(() => {});
        }
      });
    } catch {
      if (reqId !== cameraReqIdRef.current) return;
      setCameraStarting(false);
      setCameraError(
        "Camera access was blocked or unavailable — upload a selfie photo or preview on the studio model."
      );
    }
  }, [stopCamera]);

  // Open straight into camera when user hasn't taken a selfie yet; otherwise open preview directly
  const isOpen = Boolean(product);
  const hasSelfieRef = useRef(Boolean(selfie));
  hasSelfieRef.current = Boolean(selfie);

  useEffect(() => {
    if (!isOpen) {
      stopCamera();
      return;
    }
    if (!hasSelfieRef.current) {
      void startCamera();
    } else {
      setMode("preview");
    }
    return () => {
      stopCamera();
    };
  }, [isOpen, startCamera, stopCamera]);

  // Reset fine-tuning offsets and overlay preference when switching frames
  useEffect(() => {
    setScaleAdjust(1.0);
    setXOffset(0);
    setYOffset(0);
    setTiltDeg(0);
    setPreferredSource("auto");
  }, [product?.product_id]);

  // Load face image whenever selfie changes
  useEffect(() => {
    if (!selfie) {
      setFaceImg(null);
      return;
    }
    let cancelled = false;
    loadImg(selfie.dataUrl)
      .then((img) => {
        if (!cancelled) setFaceImg(img);
      })
      .catch(() => {
        if (!cancelled) setFaceImg(null);
      });
    return () => {
      cancelled = true;
    };
  }, [selfie]);

  const candidatesRef = useRef(candidates);
  candidatesRef.current = candidates;
  const productRef = useRef(product);
  productRef.current = product;

  // Use real Lenskart studio photo cutout by default for front-facing images (instant & photorealistic),
  // and Claude AI Front-View automatically for angled/side-only images or when explicitly toggled.
  const activeProductId = product?.product_id ?? "";
  const activeImageUrl = product?.image_url ?? "";
  useEffect(() => {
    const activeProduct = productRef.current;
    if (!activeProduct || !activeProductId) {
      setFrameCutout(null);
      setOverlaySource(null);
      return;
    }
    let cancelled = false;
    const isAngledUrl = /(?:^|[_/-])(?:angle|side|3_4|002_angle|profile)(?:[_.-]|$)/i.test(
      activeProduct.image_url || ""
    );
    const useClaudeFirst =
      preferredSource === "claude" || (preferredSource === "auto" && isAngledUrl);

    setLoadingFrame(true);
    setFrameError("");
    setFrameCutout(null);
    setOverlaySource(null);

    const loadPhotoCutout = async () => {
      const img = await loadImg(getProxiedImageUrl(activeProduct.image_url));
      if (cancelled) return;
      const cutout = extractFrameCutout(
        activeProduct.image_url,
        img,
        activeProduct.classification === "sunglasses",
        activeProduct.frame_type
      );
      setFrameCutout(cutout);
      setOverlaySource("cutout");
    };

    const loadClaudeFront = async () => {
      const res = await generateTryOnFront(activeProduct);
      if (cancelled) return;
      const cutout = await rasterizeFrontSvgToCutout(
        res.svg,
        res.viewbox_width || 1000,
        res.viewbox_height || 380,
        activeProduct.classification === "sunglasses"
      );
      if (cancelled) return;
      setFrameCutout(cutout);
      setOverlaySource("claude");
    };

    (useClaudeFirst
      ? loadClaudeFront().catch(loadPhotoCutout)
      : loadPhotoCutout().catch(loadClaudeFront)
    )
      .catch(() => {
        if (!cancelled) {
          setFrameCutout(null);
          setOverlaySource(null);
          setFrameError("Could not generate front-view frame overlay.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingFrame(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeProductId, activeImageUrl, preferredSource]);

  // Draw composite face + superimposed frame at 60fps whenever inputs or sliders change
  useEffect(() => {
    if (!product || mode !== "preview" || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    canvas.width = CANVAS_W;
    canvas.height = CANVAS_H;

    let centerX = CANVAS_W / 2;
    let centerY = CANVAS_H * 0.44;
    let glassesWidth = CANVAS_W * 0.42;
    let rollRad = 0;

    if (selfie && faceImg) {
      const fitScale = Math.min(CANVAS_W / faceImg.width, CANVAS_H / faceImg.height);
      const drawW = faceImg.width * fitScale;
      const drawH = faceImg.height * fitScale;
      const offsetX = (CANVAS_W - drawW) / 2;
      const offsetY = (CANVAS_H - drawH) / 2;

      ctx.fillStyle = "#191726";
      ctx.fillRect(0, 0, CANVAS_W, CANVAS_H);
      ctx.drawImage(faceImg, offsetX, offsetY, drawW, drawH);

      if (selfie.anchor) {
        const lx = offsetX + selfie.anchor.leftEyeOuter.x * fitScale;
        const ly = offsetY + selfie.anchor.leftEyeOuter.y * fitScale;
        const rx = offsetX + selfie.anchor.rightEyeOuter.x * fitScale;
        const ry = offsetY + selfie.anchor.rightEyeOuter.y * fitScale;
        const nx = offsetX + selfie.anchor.noseBridge.x * fitScale;
        const eyeMidY = (ly + ry) * 0.5;

        centerX = (lx + rx) * 0.5 * 0.65 + nx * 0.35;
        centerY = eyeMidY;
        const eyeSpan = Math.hypot(rx - lx, ry - ly);
        const rawWidthFactor = product.frame_width_mm
          ? Math.min(1.06, Math.max(0.93, 1 + (product.frame_width_mm - 138) / 240))
          : 1.0;
        const eyeEstimate = eyeSpan * 1.44;
        const faceEstimate = selfie.anchor.faceWidthPx * fitScale * 0.89;
        const baseSpan = eyeEstimate * 0.55 + faceEstimate * 0.45;
        glassesWidth = baseSpan * rawWidthFactor;
        rollRad = Math.atan2(ry - ly, rx - lx);
      }
    } else {
      // Soft studio model fallback when previewing without a photo
      const grad = ctx.createLinearGradient(0, 0, CANVAS_W, CANVAS_H);
      grad.addColorStop(0, "#f3e8ff");
      grad.addColorStop(1, "#e0f2fe");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, CANVAS_W, CANVAS_H);

      ctx.fillStyle = "#e6c6ad";
      ctx.beginPath();
      ctx.ellipse(CANVAS_W / 2, CANVAS_H * 0.49, 114, 146, 0, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#4b3832";
      ctx.beginPath();
      ctx.arc(CANVAS_W / 2 - 44, CANVAS_H * 0.44, 6, 0, Math.PI * 2);
      ctx.arc(CANVAS_W / 2 + 44, CANVAS_H * 0.44, 6, 0, Math.PI * 2);
      ctx.fill();
      glassesWidth = 212;
    }

    if (frameCutout) {
      const targetW = glassesWidth * scaleAdjust;
      const targetH = (frameCutout.cropH / frameCutout.cropW) * targetW;
      // Eyes sit around 44% down from the top rim so the browbar stays cleanly below eyebrows
      const opticalOffsetY = selfie?.anchor ? targetH * 0.06 : 0;

      ctx.save();
      ctx.translate(centerX + xOffset, centerY + opticalOffsetY + yOffset);
      ctx.rotate(rollRad + (tiltDeg * Math.PI) / 180);
      ctx.shadowColor = "rgba(15, 23, 42, 0.22)";
      ctx.shadowBlur = 6;
      ctx.shadowOffsetY = 3;
      ctx.drawImage(
        frameCutout.canvas,
        frameCutout.minX,
        frameCutout.minY,
        frameCutout.cropW,
        frameCutout.cropH,
        -targetW / 2,
        -targetH / 2,
        targetW,
        targetH
      );
      ctx.restore();
    }
  }, [product, mode, selfie, faceImg, frameCutout, scaleAdjust, xOffset, yOffset, tiltDeg]);

  const processCapturedCanvas = async (srcCanvas: HTMLCanvasElement) => {
    setDetectingFace(true);
    setLandmarkNotice("");
    const dataUrl = srcCanvas.toDataURL("image/jpeg", 0.9);
    const { selfie: detected } = await detectSelfieFromCanvas(srcCanvas, dataUrl);
    if (!detected.anchor) {
      setLandmarkNotice(
        "Face landmarks weren't auto-detected — drag the glasses on the photo or use the sliders to align."
      );
    }
    onCaptureSelfie(detected);
    setScaleAdjust(1.0);
    setXOffset(0);
    setYOffset(0);
    setTiltDeg(0);
    setDetectingFace(false);
    setMode("preview");
  };

  const handleSnapFromCamera = async () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;

    const snap = document.createElement("canvas");
    snap.width = video.videoWidth;
    snap.height = video.videoHeight;
    const sctx = snap.getContext("2d");
    if (!sctx) return;

    // Mirror snapshot to match live selfie viewfinder
    sctx.translate(snap.width, 0);
    sctx.scale(-1, 1);
    sctx.drawImage(video, 0, 0, snap.width, snap.height);

    stopCamera();
    await processCapturedCanvas(snap);
  };

  const handleUploadPhoto = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = async () => {
        const maxDim = 960;
        const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
        const off = document.createElement("canvas");
        off.width = Math.max(1, Math.round(img.width * scale));
        off.height = Math.max(1, Math.round(img.height * scale));
        const octx = off.getContext("2d");
        if (!octx) return;
        octx.drawImage(img, 0, 0, off.width, off.height);
        stopCamera();
        await processCapturedCanvas(off);
      };
      img.src = String(reader.result);
    };
    reader.readAsDataURL(file);
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (mode !== "preview") return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragStateRef.current = {
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startClientY: e.clientY,
      startX: xOffset,
      startY: yOffset,
    };
    setIsDragging(true);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const drag = dragStateRef.current;
    if (!drag || drag.pointerId !== e.pointerId || !canvasRef.current) return;
    const rect = canvasRef.current.getBoundingClientRect();
    const scaleX = CANVAS_W / Math.max(1, rect.width);
    const scaleY = CANVAS_H / Math.max(1, rect.height);
    const dx = (e.clientX - drag.startClientX) * scaleX;
    const dy = (e.clientY - drag.startClientY) * scaleY;
    setXOffset(Math.round(Math.max(-160, Math.min(160, drag.startX + dx))));
    setYOffset(Math.round(Math.max(-120, Math.min(120, drag.startY + dy))));
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (dragStateRef.current?.pointerId === e.pointerId) {
      dragStateRef.current = null;
      setIsDragging(false);
    }
  };

  const handleDownload = () => {
    if (!canvasRef.current || !product) return;
    const link = document.createElement("a");
    const slug = `${product.brand_family}-${product.frame_shape}`
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-");
    link.download = `visioncart-tryon-${slug}.png`;
    link.href = canvasRef.current.toDataURL("image/png");
    link.click();
  };

  const handleResetAdjustments = () => {
    setScaleAdjust(1.0);
    setXOffset(0);
    setYOffset(0);
    setTiltDeg(0);
  };

  if (!product) return null;

  const switcherFrames =
    candidates.length > 1
      ? candidates.some((c) => c.product_id === product.product_id)
        ? candidates
        : [product, ...candidates]
      : [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/55 p-3 backdrop-blur-md sm:p-4">
      <div className="aurora-bg max-h-[92dvh] w-full max-w-2xl overflow-y-auto rounded-[24px] border border-white/85 p-4 shadow-2xl sm:rounded-[32px] sm:p-6 lg:max-h-[94vh]">
        {/* Header */}
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="inline-flex items-center gap-1.5 rounded-full bg-white/85 px-3 py-1 text-[11px] font-bold text-[#6d52df]">
              <Sparkles className="h-3.5 w-3.5" />
              Try On Yourself · Live Camera &amp; Photo Overlay
            </div>
            <h3 className="mt-1.5 truncate text-base font-extrabold text-[#191726]">
              {product.product_name}
            </h3>
            <p className="text-xs text-slate-500">
              {product.frame_shape} · {product.frame_type} · {product.frame_material} · ₹
              {product.lenskart_price.toLocaleString("en-IN")}
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              stopCamera();
              onClose();
            }}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs hover:bg-white"
            aria-label="Close try-on"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Viewport: Camera Capture OR Superimposed Preview */}
        <div className="relative mt-4 overflow-hidden rounded-[24px] bg-[#191726] shadow-inner ring-1 ring-white">
          {mode === "camera" ? (
            <div className="relative aspect-[4/3] w-full bg-[#191726]">
              <video
                ref={videoRef}
                playsInline
                muted
                className={`h-full w-full -scale-x-100 object-cover ${
                  cameraActive ? "block" : "hidden"
                }`}
              />

              {/* Subtle Face Alignment Guide Overlay */}
              {cameraActive && (
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                  <div className="relative h-[70%] w-[44%] rounded-[50%] border-2 border-dashed border-white/65 shadow-[0_0_0_9999px_rgba(25,23,38,0.28)]">
                    <div className="absolute top-[41%] right-4 left-4 border-t border-dashed border-violet-300/80" />
                    <span className="absolute -bottom-7 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-full bg-[#191726]/75 px-3 py-1 text-[11px] font-semibold text-white">
                      Look straight ahead &amp; align eyes with line
                    </span>
                  </div>
                </div>
              )}

              {/* Selected frame badge in corner of camera viewfinder */}
              <div className="pointer-events-none absolute top-3 left-3 flex items-center gap-2 rounded-2xl bg-white/92 px-2.5 py-1.5 shadow-md backdrop-blur-xs">
                <img
                  src={product.image_url}
                  alt={product.product_name}
                  className="h-6 w-12 object-contain"
                />
                <div className="text-[10px] leading-tight">
                  <p className="font-extrabold text-[#191726]">{product.brand_family}</p>
                  <p className="text-slate-500">{product.frame_shape}</p>
                </div>
              </div>

              {cameraStarting && (
                <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#191726]/80 text-white">
                  <Loader2 className="h-7 w-7 animate-spin text-[#b7a3ff]" />
                  <p className="mt-2 text-xs font-semibold">Opening your camera...</p>
                </div>
              )}

              {!cameraStarting && !cameraActive && (
                <div className="absolute inset-0 flex flex-col items-center justify-center px-6 text-center text-white">
                  <Camera className="h-10 w-10 text-[#b7a3ff]" />
                  <p className="mt-2.5 text-sm font-bold">
                    {cameraError ? "Camera unavailable" : "Ready to snap your photo"}
                  </p>
                  <p className="mt-1 max-w-sm text-xs text-white/70">
                    {cameraError ||
                      "Take a front-facing photo or upload one from your device to superimpose this frame."}
                  </p>
                </div>
              )}
            </div>
          ) : (
            <div className="relative aspect-[4/3] w-full bg-[#191726]">
              <canvas
                ref={canvasRef}
                onPointerDown={handlePointerDown}
                onPointerMove={handlePointerMove}
                onPointerUp={handlePointerUp}
                onPointerCancel={handlePointerUp}
                className={`block h-full w-full touch-none object-contain ${
                  isDragging ? "cursor-grabbing" : "cursor-grab"
                }`}
              />

              {overlaySource && !loadingFrame && !detectingFace && (
                <button
                  type="button"
                  onClick={() =>
                    setPreferredSource(overlaySource === "claude" ? "cutout" : "claude")
                  }
                  title="Switch between real studio photo cutout and Claude AI front-view"
                  className="absolute top-3 right-3 inline-flex items-center gap-1.5 rounded-full bg-[#191726]/75 px-3 py-1 text-[10.5px] font-bold text-white backdrop-blur-xs ring-1 ring-white/20 transition hover:bg-[#191726]/90"
                >
                  <Sparkles className="h-3 w-3 text-[#c4b5fd]" />
                  {overlaySource === "claude" ? "AI Front · Switch to Photo" : "Real Photo · Try AI Front"}
                </button>
              )}

              {selfie && !loadingFrame && !detectingFace && (
                <div className="pointer-events-none absolute bottom-3 left-3 rounded-full bg-[#191726]/70 px-3 py-1 text-[10.5px] font-semibold text-white backdrop-blur-xs">
                  Drag frame directly on photo to fine-tune position
                </div>
              )}

              {(loadingFrame || detectingFace) && (
                <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#191726]/55 px-6 text-center text-xs font-bold text-white backdrop-blur-xs">
                  <Loader2 className="h-6 w-6 animate-spin text-[#b7a3ff]" />
                  <span className="mt-2">
                    {detectingFace
                      ? "Detecting eyes & nose bridge..."
                      : "Claude AI is generating a straight front-view of these glasses..."}
                  </span>
                  {!detectingFace && (
                    <span className="mt-1 text-[10.5px] font-medium text-white/75">
                      Front-only symmetrical overlay · cached for instant retries
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {landmarkNotice && mode === "preview" && (
          <p className="mt-2 rounded-xl bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-200/70">
            {landmarkNotice}
          </p>
        )}

        {frameError && mode === "preview" && (
          <p className="mt-2 rounded-xl bg-rose-50 px-3 py-2 text-[11px] font-semibold text-rose-700 ring-1 ring-rose-200">
            {frameError}
          </p>
        )}

        {/* Primary Action Bar */}
        {mode === "camera" ? (
          <div className="mt-3.5 flex flex-wrap items-center gap-2">
            {cameraActive ? (
              <button
                type="button"
                onClick={handleSnapFromCamera}
                className="violet-pill flex flex-1 items-center justify-center gap-2 rounded-full py-2.5 text-xs font-extrabold text-white shadow-md transition active:scale-[0.98]"
              >
                <Camera className="h-4 w-4" />
                Take Photo &amp; Try On
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void startCamera()}
                className="violet-pill flex flex-1 items-center justify-center gap-2 rounded-full py-2.5 text-xs font-extrabold text-white shadow-md transition active:scale-[0.98]"
              >
                <Camera className="h-4 w-4" />
                Retry Camera
              </button>
            )}

            <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded-full bg-white px-4 py-2.5 text-xs font-bold text-[#5e43cc] shadow-xs ring-1 ring-[#e2daff] transition hover:bg-[#f6f3ff]">
              <Upload className="h-3.5 w-3.5" />
              Upload Photo
              <input
                type="file"
                accept="image/*"
                onChange={handleUploadPhoto}
                className="hidden"
              />
            </label>

            <button
              type="button"
              onClick={() => {
                stopCamera();
                setMode("preview");
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-white/80 px-3.5 py-2.5 text-xs font-semibold text-slate-600 ring-1 ring-slate-200 hover:bg-white"
            >
              <User className="h-3.5 w-3.5" />
              {selfie ? "Back to Photo" : "Studio Model"}
            </button>
          </div>
        ) : (
          <>
            {/* Preview Toolbar: Retake, Upload, Download, Add to Cart */}
            <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void startCamera()}
                  className="violet-pill inline-flex items-center gap-1.5 rounded-full px-3.5 py-2 text-xs font-bold text-white shadow-xs transition active:scale-95"
                >
                  <Camera className="h-3.5 w-3.5" />
                  {selfie ? "Retake Photo" : "Open Camera"}
                </button>

                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-white px-3.5 py-2 text-xs font-bold text-[#5e43cc] shadow-xs ring-1 ring-[#e2daff] transition hover:bg-[#f6f3ff]">
                  <Upload className="h-3.5 w-3.5" />
                  Upload Photo
                  <input
                    type="file"
                    accept="image/*"
                    onChange={handleUploadPhoto}
                    className="hidden"
                  />
                </label>

                {selfie && (
                  <button
                    type="button"
                    onClick={handleDownload}
                    className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3 py-2 text-xs font-bold text-slate-700 ring-1 ring-slate-200 transition hover:bg-white"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Save
                  </button>
                )}
              </div>

              {onAddToCart && (
                <button
                  type="button"
                  disabled={isAddingToCart}
                  onClick={() => onAddToCart(product)}
                  className="inline-flex items-center gap-1.5 rounded-full bg-[#191726] px-4 py-2 text-xs font-extrabold text-white shadow-sm transition hover:bg-[#2d254c] active:scale-95 disabled:opacity-50"
                >
                  {isInCart ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                      In Cart (+1)
                    </>
                  ) : (
                    <>
                      <ShoppingCart className="h-3.5 w-3.5" />
                      Add to Cart
                    </>
                  )}
                </button>
              )}
            </div>

            {/* Fine-tune Controls */}
            <div className="glass-tile mt-3 rounded-2xl p-3.5">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Fine-Tune Fit
                </span>
                {(scaleAdjust !== 1 || xOffset !== 0 || yOffset !== 0 || tiltDeg !== 0) && (
                  <button
                    type="button"
                    onClick={handleResetAdjustments}
                    className="inline-flex items-center gap-1 text-[11px] font-bold text-[#6d52df] hover:underline"
                  >
                    <RotateCcw className="h-3 w-3" />
                    Reset
                  </button>
                )}
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <label className="text-[11px] font-bold text-slate-600">
                  <span className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1">
                      <SlidersHorizontal className="h-3 w-3 text-[#7c62e8]" />
                      Frame Scale
                    </span>
                    <span>{Math.round(scaleAdjust * 100)}%</span>
                  </span>
                  <input
                    type="range"
                    min={0.7}
                    max={1.35}
                    step={0.02}
                    value={scaleAdjust}
                    onChange={(e) => setScaleAdjust(Number(e.target.value))}
                    className="mt-1.5 w-full accent-[#7c62e8]"
                  />
                </label>

                <label className="text-[11px] font-bold text-slate-600">
                  <span className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1">
                      <Move className="h-3 w-3 text-[#7c62e8]" />
                      Bridge Height
                    </span>
                    <span>{yOffset > 0 ? `+${yOffset}` : yOffset}px</span>
                  </span>
                  <input
                    type="range"
                    min={-40}
                    max={40}
                    step={1}
                    value={yOffset}
                    onChange={(e) => setYOffset(Number(e.target.value))}
                    className="mt-1.5 w-full accent-[#7c62e8]"
                  />
                </label>

                <label className="text-[11px] font-bold text-slate-600">
                  <span className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1">
                      <RotateCw className="h-3 w-3 text-[#7c62e8]" />
                      Tilt
                    </span>
                    <span>{tiltDeg > 0 ? `+${tiltDeg}°` : `${tiltDeg}°`}</span>
                  </span>
                  <input
                    type="range"
                    min={-15}
                    max={15}
                    step={0.5}
                    value={tiltDeg}
                    onChange={(e) => setTiltDeg(Number(e.target.value))}
                    className="mt-1.5 w-full accent-[#7c62e8]"
                  />
                </label>
              </div>
            </div>
          </>
        )}

        {/* Switch between all suggested glasses right on your face */}
        {switcherFrames.length > 1 && onSelectProduct && (
          <div className="mt-3.5">
            <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">
              Try Other Suggested Frames ({switcherFrames.length})
            </p>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {switcherFrames.map((item) => {
                const active = item.product_id === product.product_id;
                return (
                  <button
                    key={item.product_id}
                    type="button"
                    onClick={() => onSelectProduct(item)}
                    className={`flex w-28 shrink-0 flex-col items-center rounded-2xl p-2 text-center transition ${
                      active
                        ? "bg-[#6d52df] text-white shadow-md ring-2 ring-[#b7a3ff]"
                        : "bg-white/90 text-[#191726] ring-1 ring-slate-200/80 hover:bg-white"
                    }`}
                  >
                    <div className="flex h-10 w-full items-center justify-center rounded-xl bg-white p-1">
                      <img
                        src={item.image_url}
                        alt={item.product_name}
                        className="h-full w-full object-contain"
                      />
                    </div>
                    <span className="mt-1.5 w-full truncate text-[10.5px] font-bold">
                      {item.brand_family}
                    </span>
                    <span
                      className={`w-full truncate text-[9.5px] ${
                        active ? "text-white/80" : "text-slate-500"
                      }`}
                    >
                      {item.frame_shape} · ₹{item.lenskart_price.toLocaleString("en-IN")}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function loadImg(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}

async function rasterizeFrontSvgToCutout(
  svg: string,
  width: number,
  height: number,
  isSunglasses = false
): Promise<FrameCutout> {
  const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
  const blobUrl = URL.createObjectURL(blob);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = blobUrl;
    });

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return { canvas, minX: 0, minY: 0, cropW: width, cropH: height };
    }
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(img, 0, 0, width, height);

    // Compute exact tight non-transparent bounding box so temple edges align accurately
    const data = ctx.getImageData(0, 0, width, height).data;

    // Pixel-level lens transparency guard: reject eyeglasses SVGs whose lens centers are opaque
    if (!isSunglasses) {
      const samplePoints = [
        [Math.round(width * 0.285), Math.round(height * 0.5)],
        [Math.round(width * 0.715), Math.round(height * 0.5)],
      ];
      let opaqueCenters = 0;
      for (const [cx, cy] of samplePoints) {
        let sumAlpha = 0;
        let count = 0;
        for (let dy = -6; dy <= 6; dy += 3) {
          for (let dx = -6; dx <= 6; dx += 3) {
            const px = Math.min(width - 1, Math.max(0, cx + dx));
            const py = Math.min(height - 1, Math.max(0, cy + dy));
            sumAlpha += data[(py * width + px) * 4 + 3];
            count++;
          }
        }
        if (count > 0 && sumAlpha / count > 110) {
          opaqueCenters++;
        }
      }
      if (opaqueCenters > 0) {
        throw new Error("Generated eyeglasses SVG rendered opaque lenses");
      }
    }
    let minX = width;
    let minY = height;
    let maxX = 0;
    let maxY = 0;
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        if (data[(y * width + x) * 4 + 3] > 16) {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }

    if (maxX <= minX || maxY <= minY) {
      return { canvas, minX: 0, minY: 0, cropW: width, cropH: height };
    }

    return {
      canvas,
      minX,
      minY,
      cropW: maxX - minX + 1,
      cropH: maxY - minY + 1,
    };
  } finally {
    URL.revokeObjectURL(blobUrl);
  }
}
