import { useEffect, useRef, useState } from "react";
import { Camera, Move, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { getProxiedImageUrl } from "../api";
import type { CapturedSelfie, EyewearProduct } from "../types";

interface TryOnModalProps {
  product: EyewearProduct | null;
  selfie: CapturedSelfie | null;
  onClose: () => void;
  onRequestSelfie: () => void;
}

export function TryOnModal({
  product,
  selfie,
  onClose,
  onRequestSelfie,
}: TryOnModalProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [scaleAdjust, setScaleAdjust] = useState(1.0);
  const [yOffset, setYOffset] = useState(0);
  const [loadingImg, setLoadingImg] = useState(false);

  useEffect(() => {
    setScaleAdjust(1.0);
    setYOffset(0);
  }, [product?.product_id]);

  useEffect(() => {
    if (!product || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let cancelled = false;
    setLoadingImg(true);

    const drawComposite = async () => {
      const W = 540;
      const H = 420;
      canvas.width = W;
      canvas.height = H;

      // 1. Draw either captured selfie or studio face silhouette
      let centerX = W / 2;
      let centerY = H * 0.44;
      let glassesWidth = W * 0.44;
      let rollRad = 0;

      if (selfie) {
        const faceImg = await loadImg(selfie.dataUrl);
        if (cancelled) return;
        const fitScale = Math.min(W / faceImg.width, H / faceImg.height);
        const drawW = faceImg.width * fitScale;
        const drawH = faceImg.height * fitScale;
        const offsetX = (W - drawW) / 2;
        const offsetY = (H - drawH) / 2;
        ctx.fillStyle = "#191726";
        ctx.fillRect(0, 0, W, H);
        ctx.drawImage(faceImg, offsetX, offsetY, drawW, drawH);

        if (selfie.anchor) {
          const lx = offsetX + selfie.anchor.leftEyeOuter.x * fitScale;
          const ly = offsetY + selfie.anchor.leftEyeOuter.y * fitScale;
          const rx = offsetX + selfie.anchor.rightEyeOuter.x * fitScale;
          const ry = offsetY + selfie.anchor.rightEyeOuter.y * fitScale;
          const nx = offsetX + selfie.anchor.noseBridge.x * fitScale;
          const ny = offsetY + selfie.anchor.noseBridge.y * fitScale;

          centerX = (lx + rx) * 0.5 * 0.55 + nx * 0.45;
          centerY = (ly + ry) * 0.5 * 0.65 + ny * 0.35;
          const eyeSpan = Math.hypot(rx - lx, ry - ly);
          glassesWidth = Math.max(eyeSpan * 1.62, selfie.anchor.faceWidthPx * fitScale * 0.98);
          rollRad = Math.atan2(ry - ly, rx - lx);
        }
      } else {
        // Soft studio face template so 2D try-on always works even without a webcam
        const grad = ctx.createLinearGradient(0, 0, W, H);
        grad.addColorStop(0, "#f3e8ff");
        grad.addColorStop(1, "#e0f2fe");
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, W, H);

        // Stylized head silhouette
        ctx.fillStyle = "#e6c6ad";
        ctx.beginPath();
        ctx.ellipse(W / 2, H * 0.49, 108, 138, 0, 0, Math.PI * 2);
        ctx.fill();

        // Subtle eyes & nose guides
        ctx.fillStyle = "#4b3832";
        ctx.beginPath();
        ctx.arc(W / 2 - 42, H * 0.44, 6, 0, Math.PI * 2);
        ctx.arc(W / 2 + 42, H * 0.44, 6, 0, Math.PI * 2);
        ctx.fill();
        glassesWidth = 225;
      }

      // 2. Load studio frame via our CORS-safe proxy and key out white studio background
      try {
        const frameImg = await loadImg(getProxiedImageUrl(product.image_url));
        if (cancelled) return;

        // Key out white backdrop on an offscreen canvas so frame overlays cleanly over skin
        const off = document.createElement("canvas");
        off.width = frameImg.width;
        off.height = frameImg.height;
        const octx = off.getContext("2d");
        if (octx) {
          octx.drawImage(frameImg, 0, 0);
          const imgData = octx.getImageData(0, 0, off.width, off.height);
          const d = imgData.data;
          let minX = off.width,
            minY = off.height,
            maxX = 0,
            maxY = 0;

          for (let y = 0; y < off.height; y++) {
            for (let x = 0; x < off.width; x++) {
              const i = (y * off.width + x) * 4;
              const r = d[i],
                g = d[i + 1],
                b = d[i + 2];
              const luma = 0.299 * r + 0.587 * g + 0.114 * b;
              const sat = Math.max(r, g, b) - Math.min(r, g, b);
              if (luma > 240 && sat < 22) {
                d[i + 3] = 0;
              } else {
                if (luma > 218 && sat < 24) {
                  d[i + 3] = Math.round(((242 - luma) / 24) * 255);
                }
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
              }
            }
          }
          octx.putImageData(imgData, 0, 0);

          const cropW = Math.max(1, maxX - minX);
          const cropH = Math.max(1, maxY - minY);
          const targetW = glassesWidth * scaleAdjust;
          const targetH = (cropH / cropW) * targetW;

          ctx.save();
          ctx.translate(centerX, centerY + yOffset);
          ctx.rotate(rollRad);
          ctx.shadowColor = "rgba(15, 23, 42, 0.28)";
          ctx.shadowBlur = 10;
          ctx.shadowOffsetY = 5;
          ctx.drawImage(
            off,
            minX,
            minY,
            cropW,
            cropH,
            -targetW / 2,
            -targetH / 2,
            targetW,
            targetH
          );
          ctx.restore();
        }
      } finally {
        if (!cancelled) setLoadingImg(false);
      }
    };

    drawComposite();
    return () => {
      cancelled = true;
    };
  }, [product, selfie, scaleAdjust, yOffset]);

  if (!product) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/45 p-4 backdrop-blur-md">
      <div className="aurora-bg w-full max-w-xl rounded-[32px] border border-white/85 p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full bg-white/85 px-3 py-1 text-[11px] font-bold text-[#6d52df]">
              <Sparkles className="h-3.5 w-3.5" />
              2D Landmark Virtual Try-On
            </div>
            <h3 className="mt-1.5 text-base font-extrabold text-[#191726]">
              {product.product_name}
            </h3>
            <p className="text-xs text-slate-500">
              {product.frame_shape} · {product.frame_type} · {product.frame_material} · ₹
              {product.lenskart_price.toLocaleString("en-IN")}
            </p>
          </div>
          <button
            onClick={onClose}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/90 text-[#191726] hover:bg-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="relative mt-4 overflow-hidden rounded-[24px] bg-white shadow-inner ring-1 ring-white">
          <canvas ref={canvasRef} className="block h-auto w-full" />
          {loadingImg && (
            <div className="absolute inset-0 flex items-center justify-center bg-white/50 text-xs font-bold text-[#6d52df] backdrop-blur-xs">
              Rendering studio frame overlay...
            </div>
          )}
        </div>

        {/* Fine-tune controls */}
        <div className="glass-tile mt-4 grid grid-cols-1 gap-3 rounded-2xl p-3.5 sm:grid-cols-2">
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
              min={0.75}
              max={1.3}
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
                Bridge Position
              </span>
              <span>{yOffset > 0 ? `+${yOffset}` : yOffset}px</span>
            </span>
            <input
              type="range"
              min={-30}
              max={30}
              step={1}
              value={yOffset}
              onChange={(e) => setYOffset(Number(e.target.value))}
              className="mt-1.5 w-full accent-[#7c62e8]"
            />
          </label>
        </div>

        {!selfie && (
          <div className="mt-3 flex items-center justify-between rounded-2xl bg-white/85 px-4 py-2.5 text-xs">
            <span className="text-slate-600">
              Previewing on studio model — scan your selfie to try on your own face!
            </span>
            <button
              onClick={() => {
                onClose();
                onRequestSelfie();
              }}
              className="violet-pill ml-3 inline-flex shrink-0 items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[11px] font-bold text-white"
            >
              <Camera className="h-3.5 w-3.5" />
              Use Selfie
            </button>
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
