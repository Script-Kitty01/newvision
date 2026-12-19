import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Camera,
  Check,
  Clock,
  CornerDownLeft,
  ExternalLink,
  Feather,
  Glasses,
  Layers,
  Maximize2,
  Minus,
  Package,
  Plus,
  Ruler,
  Search,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  Trash2,
  X,
  ZoomIn,
} from "lucide-react";
import type { EyewearProduct } from "../types";
import { getFrameStats } from "../utils/frameStats";
import { useIsMobileOrTablet } from "../utils/useMobileTablet";

interface FrameHoverStatsCardProps {
  product: EyewearProduct;
  anchorRect: DOMRect;
  inCartQty: number;
  isExpanded: boolean;
}

export function FrameHoverStatsCard({
  product,
  anchorRect,
  inCartQty,
  isExpanded,
}: FrameHoverStatsCardProps) {
  const stats = getFrameStats(product);
  const isContact = product.classification === "contact_lens";
  const popupWidth = 288;
  const approxHeight = 228;
  const margin = 12;

  const vw = typeof window !== "undefined" ? window.innerWidth : 1280;
  const vh = typeof window !== "undefined" ? window.innerHeight : 800;

  let left = anchorRect.left + anchorRect.width / 2 - popupWidth / 2;
  left = Math.max(margin, Math.min(left, vw - popupWidth - margin));

  const placeAbove = anchorRect.top > approxHeight + 18;
  const top = placeAbove
    ? Math.max(margin, anchorRect.top - approxHeight - 10)
    : Math.min(vh - approxHeight - margin, anchorRect.bottom + 10);

  return createPortal(
    <div
      role="tooltip"
      style={{ top: `${top}px`, left: `${left}px`, width: `${popupWidth}px` }}
      className="pointer-events-none fixed z-50 rounded-2xl border border-white/20 bg-[#1d1734]/95 p-3 text-left text-white shadow-2xl backdrop-blur-xl"
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-xs font-extrabold text-white">
              {product.brand_name}
            </span>
            <span className="shrink-0 rounded-full bg-white/12 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-violet-200">
              {isContact
                ? "Contacts"
                : product.classification === "sunglasses"
                  ? "Sun"
                  : "Optical"}
            </span>
          </div>
          <p className="mt-0.5 line-clamp-1 text-[10px] text-white/70">
            {product.product_name}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <div className="text-xs font-extrabold text-white">
            ₹{product.lenskart_price.toLocaleString("en-IN")}
          </div>
          {stats.savingsAmount > 0 && (
            <div className="text-[9px] font-semibold text-emerald-300">
              {Math.round(product.discount_pct)}% off
            </div>
          )}
        </div>
      </div>

      {/* Compact 2x2 Key Stats Grid */}
      {isContact ? (
        <div className="mt-2.5 grid grid-cols-2 gap-1.5">
          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Package className="h-2.5 w-2.5" />
              Pack Size
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-white">
              {product.cl_pack_size || product.frame_size || "1 Box"}
            </div>
          </div>

          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Clock className="h-2.5 w-2.5" />
              Wear Schedule
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-emerald-300">
              {product.cl_disposability || product.frame_type}
            </div>
          </div>

          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Sparkles className="h-2.5 w-2.5" />
              Power Type
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-white">
              {product.cl_power_type || product.frame_shape}
            </div>
          </div>

          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Layers className="h-2.5 w-2.5" />
              Comfort / Usage
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-white">
              {product.cl_usage_hours || product.frame_material}
            </div>
          </div>
        </div>
      ) : (
        <div className="mt-2.5 grid grid-cols-2 gap-1.5">
          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Feather className="h-2.5 w-2.5" />
              Weight
            </div>
            <div className="mt-0.5 text-[11px] font-bold text-white">
              {stats.estimatedWeightG}gm (approx){" "}
              <span className="font-semibold text-emerald-300">· {stats.weightTier}</span>
            </div>
          </div>

          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Layers className="h-2.5 w-2.5" />
              Material
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-white">
              {product.frame_material}
            </div>
          </div>

          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Glasses className="h-2.5 w-2.5" />
              Build
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-white">
              {product.frame_type} · {product.frame_shape}
            </div>
          </div>

          <div className="rounded-xl bg-white/8 px-2 py-1.5">
            <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wider text-violet-200/80">
              <Ruler className="h-2.5 w-2.5" />
              Size / Fit
            </div>
            <div className="mt-0.5 truncate text-[11px] font-bold text-white">
              {stats.sizeBand}
              {product.frame_width_mm
                ? ` · ${Math.round(product.frame_width_mm)}mm`
                : stats.opticalCode
                  ? ` · ${stats.opticalCode}`
                  : ""}
            </div>
          </div>
        </div>
      )}

      {/* Extra Quick Metadata Line */}
      <div className="mt-2 flex flex-wrap items-center gap-1 text-[9.5px] text-white/80">
        {product.is_similar_option && (
          <span className="rounded-full bg-amber-400/20 px-2 py-0.5 font-semibold text-amber-200 ring-1 ring-amber-300/30">
            Similar · {product.similar_reason || "Close frame/price match"}
          </span>
        )}
        <span className="rounded-full bg-white/10 px-2 py-0.5">
          {product.frame_color}
        </span>
        <span className="rounded-full bg-white/10 px-2 py-0.5">
          {product.product_gender}
        </span>
        {product.temple_material && product.temple_material !== product.frame_material && (
          <span className="rounded-full bg-white/10 px-2 py-0.5">
            {product.temple_material} temples
          </span>
        )}
        {product.purchase_count > 0 && (
          <span className="rounded-full bg-violet-400/20 px-2 py-0.5 text-violet-100">
            {product.purchase_count} bought
          </span>
        )}
      </div>

      {/* Action / Enter Hint Footer */}
      <div className="mt-2.5 flex items-center justify-between border-t border-white/12 pt-2 text-[10px]">
        <span className="inline-flex items-center gap-1 font-semibold text-violet-200">
          <kbd className="inline-flex items-center gap-0.5 rounded bg-white/15 px-1.5 py-0.5 font-mono text-[9px] font-bold text-white">
            <CornerDownLeft className="h-2.5 w-2.5" />
            Enter
          </kbd>
          {isExpanded ? "Hide full specs" : "Full specs below"}
        </span>
        <span className="font-semibold text-white/75">
          {inCartQty > 0 ? "Click to remove" : "Click to select"}
        </span>
      </div>
    </div>,
    document.body
  );
}

const ZOOM_LEVELS = [2, 3, 4] as const;
const LIGHTBOX_ZOOM_LEVELS = [1, 2, 3, 4] as const;
const STAGE_PADDING_PX = 16;

interface MagnifierLightboxProps {
  product: EyewearProduct;
  imageAngle: "front" | "side";
  onChangeAngle: (angle: "front" | "side") => void;
  onClose: () => void;
}

function MagnifierLightbox({
  product,
  imageAngle,
  onChangeAngle,
  onClose,
}: MagnifierLightboxProps) {
  const isTouch = useIsMobileOrTablet();
  const [zoom, setZoom] = useState<number>(2);
  const [pan, setPan] = useState<{ u: number; v: number }>({ u: 0.5, v: 0.5 });
  const stageRef = useRef<HTMLDivElement>(null);
  const [stageSize, setStageSize] = useState<{ w: number; h: number }>({ w: 680, h: 420 });
  const touchDragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    startU: number;
    startV: number;
    moved: boolean;
  } | null>(null);
  const suppressNextClickRef = useRef(false);

  const activeImg =
    imageAngle === "side" && product.side_image_url
      ? product.side_image_url
      : product.image_url;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        setZoom((z) => Math.min(4, z + 1));
      } else if (e.key === "-") {
        e.preventDefault();
        setZoom((z) => Math.max(1, z - 1));
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onClose]);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const updateSize = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setStageSize({ w: rect.width, h: rect.height });
      }
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const updatePanFromPointer = (clientX: number, clientY: number) => {
    const el = stageRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const u = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const v = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));
    setPan({ u, v });
  };

  const innerW = stageSize.w * zoom;
  const innerH = stageSize.h * zoom;
  const innerLeft = -pan.u * (innerW - stageSize.w);
  const innerTop = -pan.v * (innerH - stageSize.h);

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Magnify ${product.product_name}`}
      onClick={onClose}
      className="fixed inset-0 z-[100] flex items-center justify-center bg-[#120d24]/82 p-4 backdrop-blur-md"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-3xl flex-col overflow-hidden rounded-3xl border border-white/15 bg-[#1d1734] text-white shadow-2xl"
      >
        {/* Lightbox Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-4 py-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-wider text-violet-200">
              <span>{product.brand_name}</span>
              <span className="text-white/40">·</span>
              <span className="text-white">
                ₹{product.lenskart_price.toLocaleString("en-IN")}
              </span>
            </div>
            <p className="truncate text-xs font-semibold text-white/90">
              {product.product_name}
            </p>
          </div>

          <div className="flex items-center gap-2">
            {product.side_image_url && (
              <div className="flex items-center rounded-full bg-white/10 p-0.5">
                <button
                  type="button"
                  onClick={() => onChangeAngle("front")}
                  className={`rounded-full px-2.5 py-1 text-[10.5px] font-bold transition ${
                    imageAngle === "front"
                      ? "bg-white text-[#231b42]"
                      : "text-white/75 hover:text-white"
                  }`}
                >
                  Front
                </button>
                <button
                  type="button"
                  onClick={() => onChangeAngle("side")}
                  className={`rounded-full px-2.5 py-1 text-[10.5px] font-bold transition ${
                    imageAngle === "side"
                      ? "bg-white text-[#231b42]"
                      : "text-white/75 hover:text-white"
                  }`}
                >
                  Side
                </button>
              </div>
            )}

            <div className="flex items-center gap-0.5 rounded-full bg-white/10 p-0.5">
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(1, z - 1))}
                disabled={zoom <= 1}
                aria-label="Zoom out"
                className="flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/15 hover:text-white disabled:opacity-35 lg:h-6 lg:w-6 touch-device:h-8 touch-device:w-8"
              >
                <Minus className="h-3 w-3" />
              </button>
              {LIGHTBOX_ZOOM_LEVELS.map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => setZoom(lvl)}
                  className={`rounded-full px-2.5 py-1 text-[10.5px] font-bold transition lg:px-2 lg:py-0.5 touch-device:px-2.5 touch-device:py-1 ${
                    zoom === lvl
                      ? "bg-white text-[#231b42]"
                      : "text-white/75 hover:text-white"
                  }`}
                >
                  {lvl}×
                </button>
              ))}
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(4, z + 1))}
                disabled={zoom >= 4}
                aria-label="Zoom in"
                className="flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/15 hover:text-white disabled:opacity-35 lg:h-6 lg:w-6 touch-device:h-8 touch-device:w-8"
              >
                <Plus className="h-3 w-3" />
              </button>
            </div>

            <button
              type="button"
              onClick={onClose}
              aria-label="Close magnifier"
              className="flex h-9 w-9 items-center justify-center rounded-full bg-white/12 text-white/80 transition hover:bg-white/25 hover:text-white lg:h-7 lg:w-7 touch-device:h-9 touch-device:w-9"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Interactive High-Res Stage */}
        <div
          ref={stageRef}
          onMouseMove={(e) => {
            if (isTouch) return;
            if (zoom > 1) updatePanFromPointer(e.clientX, e.clientY);
          }}
          onPointerDown={(e) => {
            if (e.pointerType !== "touch" && e.pointerType !== "pen") return;
            e.currentTarget.setPointerCapture(e.pointerId);
            touchDragRef.current = {
              pointerId: e.pointerId,
              startX: e.clientX,
              startY: e.clientY,
              startU: pan.u,
              startV: pan.v,
              moved: false,
            };
          }}
          onPointerMove={(e) => {
            const drag = touchDragRef.current;
            if (!drag || drag.pointerId !== e.pointerId) return;
            const dx = e.clientX - drag.startX;
            const dy = e.clientY - drag.startY;
            if (Math.hypot(dx, dy) > 6) {
              drag.moved = true;
            }
            if (zoom <= 1) return;
            const spanX = Math.max(1, stageSize.w * (zoom - 1));
            const spanY = Math.max(1, stageSize.h * (zoom - 1));
            const nextU = Math.max(0, Math.min(1, drag.startU - dx / spanX));
            const nextV = Math.max(0, Math.min(1, drag.startV - dy / spanY));
            setPan({ u: nextU, v: nextV });
          }}
          onPointerUp={(e) => {
            const drag = touchDragRef.current;
            if (!drag || drag.pointerId !== e.pointerId) return;
            if (drag.moved) {
              suppressNextClickRef.current = true;
            }
            touchDragRef.current = null;
          }}
          onPointerCancel={() => {
            touchDragRef.current = null;
          }}
          onClick={(e) => {
            if (suppressNextClickRef.current) {
              suppressNextClickRef.current = false;
              return;
            }
            if (!isTouch) {
              updatePanFromPointer(e.clientX, e.clientY);
            }
            setZoom((z) => (z === 1 ? 2.5 : z < 4 ? Math.min(4, Math.ceil(z) + 1) : 1));
          }}
          onWheel={(e) => {
            e.preventDefault();
            updatePanFromPointer(e.clientX, e.clientY);
            setZoom((z) => {
              const next = e.deltaY < 0 ? z + 0.5 : z - 0.5;
              return Math.max(1, Math.min(4, Math.round(next * 2) / 2));
            });
          }}
          className={`relative h-[52dvh] min-h-[280px] max-h-[520px] w-full touch-none select-none overflow-hidden bg-white sm:h-[58vh] sm:min-h-[320px] ${
            zoom > 1 ? "cursor-zoom-out" : "cursor-zoom-in"
          }`}
        >
          <div
            className="pointer-events-none absolute flex items-center justify-center bg-white"
            style={{
              width: `${innerW}px`,
              height: `${innerH}px`,
              padding: `${24 * zoom}px`,
              left: `${innerLeft}px`,
              top: `${innerTop}px`,
            }}
          >
            <img
              src={activeImg}
              alt={product.product_name}
              draggable={false}
              className="h-full w-full object-contain"
            />
          </div>

          <div className="pointer-events-none absolute bottom-3 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-full bg-[#1e1738]/80 px-3 py-1 text-[10.5px] font-medium text-white/90 shadow-md backdrop-blur-sm">
            {isTouch
              ? zoom > 1
                ? `${zoom}× zoom · Drag to pan · Tap to cycle zoom`
                : "Tap image or zoom buttons to magnify"
              : zoom > 1
                ? `${zoom}× zoom · Move pointer to inspect · Scroll or click to adjust`
                : "Click or scroll to magnify frame details"}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}

interface FrameFullStatsPanelProps {
  product: EyewearProduct;
  inCartQty: number;
  isBusy: boolean;
  onAddToCart: (product: EyewearProduct) => void;
  onRemoveFromCart: (product: EyewearProduct) => void;
  onTryOn: (product: EyewearProduct) => void;
  onClose: () => void;
}

export function FrameFullStatsPanel({
  product,
  inCartQty,
  isBusy,
  onAddToCart,
  onRemoveFromCart,
  onTryOn,
  onClose,
}: FrameFullStatsPanelProps) {
  const stats = getFrameStats(product);
  const isContact = product.classification === "contact_lens";
  const isTouch = useIsMobileOrTablet();
  const [imageAngle, setImageAngle] = useState<"front" | "side">("front");
  const [zoomLevel, setZoomLevel] = useState<(typeof ZOOM_LEVELS)[number]>(3);
  const [isMagnifying, setIsMagnifying] = useState(false);
  const [pointerRel, setPointerRel] = useState<{ x: number; y: number }>({ x: 0.5, y: 0.5 });
  const [stageSize, setStageSize] = useState<{ w: number; h: number }>({ w: 360, h: 220 });
  const [paneSize, setPaneSize] = useState<{ w: number; h: number }>({ w: 320, h: 240 });
  const [isWideLayout, setIsWideLayout] = useState(false);
  const [lightboxOpen, setLightboxOpen] = useState(false);

  const panelRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const detailsColRef = useRef<HTMLDivElement>(null);

  const activeImg =
    imageAngle === "side" && product.side_image_url
      ? product.side_image_url
      : product.image_url;

  useEffect(() => {
    const updateMeasurements = () => {
      const panelRect = panelRef.current?.getBoundingClientRect();
      if (panelRect && panelRect.width > 0) {
        setIsWideLayout(panelRect.width >= 580);
      }
      const sRect = stageRef.current?.getBoundingClientRect();
      if (sRect && sRect.width > 0 && sRect.height > 0) {
        setStageSize({ w: sRect.width, h: sRect.height });
      }
      const pRect = detailsColRef.current?.getBoundingClientRect();
      if (pRect && pRect.width > 0 && pRect.height > 0) {
        setPaneSize({ w: pRect.width, h: pRect.height });
      }
    };

    updateMeasurements();
    const ro = new ResizeObserver(updateMeasurements);
    if (panelRef.current) ro.observe(panelRef.current);
    if (stageRef.current) ro.observe(stageRef.current);
    if (detailsColRef.current) ro.observe(detailsColRef.current);
    return () => ro.disconnect();
  }, []);

  const handleStageMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (isTouch) return;
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return;
    if (Math.abs(rect.width - stageSize.w) > 1 || Math.abs(rect.height - stageSize.h) > 1) {
      setStageSize({ w: rect.width, h: rect.height });
    }
    const pRect = detailsColRef.current?.getBoundingClientRect();
    if (pRect && pRect.width > 0 && pRect.height > 0) {
      if (Math.abs(pRect.width - paneSize.w) > 1 || Math.abs(pRect.height - paneSize.h) > 1) {
        setPaneSize({ w: pRect.width, h: pRect.height });
      }
    }
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    setPointerRel({ x, y });
    if (!isMagnifying) setIsMagnifying(true);
  };

  // Compute exact lens box and corresponding magnified crop offsets for the zoom pane
  const targetPaneW = paneSize.w;
  const targetPaneH = paneSize.h;
  const lensW = Math.min(stageSize.w, targetPaneW / zoomLevel);
  const lensH = Math.min(stageSize.h, targetPaneH / zoomLevel);
  const rawX = pointerRel.x * stageSize.w;
  const rawY = pointerRel.y * stageSize.h;
  const lensLeft = Math.max(0, Math.min(stageSize.w - lensW, rawX - lensW / 2));
  const lensTop = Math.max(0, Math.min(stageSize.h - lensH, rawY - lensH / 2));

  const scaledW = stageSize.w * zoomLevel;
  const scaledH = stageSize.h * zoomLevel;
  const zoomOffsetX =
    scaledW <= targetPaneW ? (targetPaneW - scaledW) / 2 : -lensLeft * zoomLevel;
  const zoomOffsetY =
    scaledH <= targetPaneH ? (targetPaneH - scaledH) / 2 : -lensTop * zoomLevel;

  const hasDistinctTemple =
    Boolean(product.temple_material) && product.temple_material !== product.frame_material;

  const dimParts: string[] = [];
  if (product.lens_width_mm != null) dimParts.push(`Lens ${Math.round(product.lens_width_mm)}mm`);
  if (product.bridge_mm != null) dimParts.push(`Bridge ${Math.round(product.bridge_mm)}mm`);
  if (product.temple_length_mm != null) {
    dimParts.push(`Temple ${Math.round(product.temple_length_mm)}mm`);
  }

  return (
    <>
      <div
        ref={panelRef}
        data-testid="frame-full-stats-panel"
        className="mt-3.5 rounded-[24px] border border-white/22 bg-[#1c1635]/94 p-3.5 text-left text-white shadow-2xl backdrop-blur-md"
      >
        <div
          className={
            isWideLayout
              ? "grid grid-cols-[minmax(0,1.12fr)_minmax(0,1fr)] gap-4"
              : "flex flex-col gap-3"
          }
        >
          {/* Product Image Showcase + Amazon-Style Magnifier */}
          <div className="flex flex-col gap-2">
            <div
              ref={stageRef}
              data-testid="frame-image-stage"
              onMouseEnter={handleStageMouseMove}
              onMouseMove={handleStageMouseMove}
              onMouseLeave={() => setIsMagnifying(false)}
              onClick={() => setLightboxOpen(true)}
              className={`group relative flex w-full cursor-crosshair select-none items-center justify-center overflow-hidden rounded-2xl bg-white p-4 shadow-inner ring-1 ring-white/25 ${
                isWideLayout ? "h-[248px]" : "h-[204px]"
              }`}
            >
              <img
                src={activeImg}
                alt={product.product_name}
                draggable={false}
                className="h-full w-full object-contain"
              />

              {/* Amazon-style hover magnifier lens box */}
              {isMagnifying && (
                <div
                  data-testid="frame-magnifier-lens"
                  aria-hidden="true"
                  className="pointer-events-none absolute rounded-lg border-2 border-[#7c62e8]/90 bg-[#7c62e8]/14 shadow-[0_0_0_1px_rgba(255,255,255,0.85)]"
                  style={{
                    width: `${lensW}px`,
                    height: `${lensH}px`,
                    left: `${lensLeft}px`,
                    top: `${lensTop}px`,
                    backgroundImage:
                      "radial-gradient(rgba(124,98,232,0.22) 1px, transparent 1px)",
                    backgroundSize: "6px 6px",
                  }}
                />
              )}

              {/* Top-left Similar badge if applicable */}
              {product.is_similar_option && (
                <span className="pointer-events-none absolute top-2.5 left-2.5 rounded-full bg-amber-500/90 px-2 py-0.5 text-[9.5px] font-bold text-white shadow-xs">
                  Similar Match
                </span>
              )}

              {/* Top-right explicit Magnify button */}
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setLightboxOpen(true);
                }}
                title="Open full-screen magnifier"
                className="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-full bg-[#1e1738]/84 px-2.5 py-1 text-[10px] font-bold text-white shadow-sm backdrop-blur-xs transition hover:bg-[#1e1738]"
              >
                <ZoomIn className="h-3 w-3 text-violet-200" />
                Magnify
              </button>

              {/* Subtle bottom hint */}
              <div
                className={`pointer-events-none absolute bottom-2 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-full bg-[#1e1738]/72 px-2.5 py-0.5 text-[10px] font-medium text-white/90 backdrop-blur-xs transition-opacity duration-150 ${
                  isMagnifying ? "opacity-0" : "opacity-100"
                }`}
              >
                {isTouch ? "Tap image to zoom & pan" : "Hover to magnify · Click to expand"}
              </div>
            </div>

            {/* Compact View & Magnification Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
              {product.side_image_url ? (
                <div className="inline-flex items-center rounded-full bg-white/10 p-0.5">
                  <button
                    type="button"
                    onClick={() => setImageAngle("front")}
                    className={`rounded-full px-3 py-1 text-[10.5px] font-bold transition ${
                      imageAngle === "front"
                        ? "bg-white text-[#231b42] shadow-xs"
                        : "text-white/75 hover:text-white"
                    }`}
                  >
                    Front
                  </button>
                  <button
                    type="button"
                    onClick={() => setImageAngle("side")}
                    className={`rounded-full px-3 py-1 text-[10.5px] font-bold transition ${
                      imageAngle === "side"
                        ? "bg-white text-[#231b42] shadow-xs"
                        : "text-white/75 hover:text-white"
                    }`}
                  >
                    Side
                  </button>
                </div>
              ) : (
                <span className="text-[10.5px] font-medium text-white/55">Front view</span>
              )}

              <div className="flex items-center gap-1.5">
                {isTouch ? (
                  <button
                    type="button"
                    onClick={() => setLightboxOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-full bg-white/14 px-3 py-1 text-[10.5px] font-bold text-white transition active:scale-95"
                  >
                    <ZoomIn className="h-3 w-3 text-violet-200" />
                    Zoom &amp; Pan
                  </button>
                ) : (
                  <>
                    <div
                      className="inline-flex items-center gap-0.5 rounded-full bg-white/10 p-0.5"
                      title="Hover magnification level"
                    >
                      <Search className="ml-1.5 mr-0.5 h-3 w-3 text-violet-200" />
                      {ZOOM_LEVELS.map((lvl) => (
                        <button
                          key={lvl}
                          type="button"
                          onClick={() => setZoomLevel(lvl)}
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold transition ${
                            zoomLevel === lvl
                              ? "bg-white text-[#231b42] shadow-xs"
                              : "text-white/70 hover:text-white"
                          }`}
                        >
                          {lvl}×
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() => setLightboxOpen(true)}
                      title="Expand image viewer"
                      aria-label="Expand image viewer"
                      className="flex h-6 w-6 items-center justify-center rounded-full bg-white/10 text-white/80 transition hover:bg-white/20 hover:text-white"
                    >
                      <Maximize2 className="h-3 w-3" />
                    </button>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* Essential Details (and Amazon-style Zoom Overlay on Hover) */}
          <div ref={detailsColRef} className="relative flex min-w-0 flex-col justify-between">
            {/* Amazon-style Zoom Pane covering the details panel while hovering the image */}
            {isMagnifying && (
              <div
                data-testid="frame-magnifier-pane"
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 z-20 overflow-hidden rounded-2xl bg-white shadow-2xl ring-2 ring-violet-300/75"
              >
                <div
                  className="absolute flex items-center justify-center bg-white"
                  style={{
                    width: `${scaledW}px`,
                    height: `${scaledH}px`,
                    padding: `${STAGE_PADDING_PX * zoomLevel}px`,
                    left: `${zoomOffsetX}px`,
                    top: `${zoomOffsetY}px`,
                  }}
                >
                  <img
                    src={activeImg}
                    alt=""
                    draggable={false}
                    className="h-full w-full object-contain"
                  />
                </div>
                <span className="absolute top-2.5 left-2.5 inline-flex items-center gap-1 rounded-full bg-[#1e1738]/84 px-2.5 py-1 text-[10px] font-bold text-white shadow-sm backdrop-blur-xs">
                  <Search className="h-2.5 w-2.5 text-violet-200" />
                  {zoomLevel}× Zoom · {imageAngle === "side" ? "Side" : "Front"}
                </span>
              </div>
            )}

            {/* Top: Identity, Title, Price & Close */}
            <div>
              <div className="flex items-start justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-semibold">
                  <span className="font-extrabold uppercase tracking-wider text-violet-200">
                    {product.brand_name}
                  </span>
                  <span className="text-white/35">·</span>
                  <span className="text-white/75">
                    {isContact
                      ? "Contact Lenses"
                      : product.classification === "sunglasses"
                        ? "Sunglasses"
                        : "Eyeglasses"}
                  </span>
                  <span className="text-white/35">·</span>
                  <span className="text-white/75">
                    {product.source === "live_lenskart" ? "Live Lenskart" : product.product_gender}
                  </span>
                </div>

                <button
                  type="button"
                  onClick={onClose}
                  title="Close (Enter or Esc)"
                  aria-label="Close item details"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-white/10 text-white/75 transition hover:bg-white/22 hover:text-white lg:h-6 lg:w-6 touch-device:h-8 touch-device:w-8"
                >
                  <X className="h-4 w-4 lg:h-3.5 lg:w-3.5" />
                </button>
              </div>

              <h4 className="mt-1 line-clamp-2 text-[13.5px] font-bold leading-snug text-white">
                {product.product_name}
              </h4>

              {product.is_similar_option && product.similar_reason && (
                <p className="mt-1 text-[10.5px] font-medium text-amber-200/95">
                  Close match · {product.similar_reason}
                </p>
              )}

              {/* Price Row */}
              <div className="mt-2 flex flex-wrap items-baseline gap-2">
                <span className="text-lg font-extrabold tracking-tight text-white">
                  ₹{product.lenskart_price.toLocaleString("en-IN")}
                </span>
                {stats.savingsAmount > 0 && (
                  <>
                    <span className="text-xs text-white/45 line-through">
                      ₹{product.market_price.toLocaleString("en-IN")}
                    </span>
                    <span className="rounded-full bg-emerald-400/20 px-2 py-0.5 text-[10px] font-bold text-emerald-200">
                      {Math.round(product.discount_pct)}% off
                    </span>
                  </>
                )}
              </div>

              {/* Essential Specs Grid — sleek, high-signal facts only */}
              {isContact ? (
                <div className="mt-3 grid grid-cols-2 gap-1.5">
                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Pack Size
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.cl_pack_size || product.frame_size || "1 Box"}
                    </div>
                  </div>
                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Disposability
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-emerald-300">
                      {product.cl_disposability || product.frame_type}
                    </div>
                  </div>
                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Optical Type
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.cl_power_type || product.frame_shape}
                    </div>
                  </div>
                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Wear Duration
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.cl_usage_hours || "All-day comfort"}
                    </div>
                  </div>
                  <div className="col-span-2 rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Lens Material &amp; Color
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.frame_material} · {product.frame_color}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="mt-3 grid grid-cols-2 gap-1.5">
                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Fit &amp; Size
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {stats.sizeBand}
                      {product.frame_width_mm != null && (
                        <span className="font-semibold text-white/65">
                          {" "}
                          · {Math.round(product.frame_width_mm)}mm
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Weight
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      ~{stats.estimatedWeightG}g{" "}
                      <span className="font-semibold text-emerald-300">
                        · {stats.weightTier}
                      </span>
                    </div>
                  </div>

                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Frame Style
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.frame_type} · {product.frame_shape}
                    </div>
                  </div>

                  <div className="rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Color
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.frame_color}
                    </div>
                  </div>

                  <div className="col-span-2 rounded-xl bg-white/7 px-2.5 py-1.5 ring-1 ring-white/8">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-white/50">
                      Material
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] font-bold text-white">
                      {product.frame_material}
                      {hasDistinctTemple && (
                        <span className="font-medium text-white/70">
                          {" "}
                          · {product.temple_material} temples
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Compact Exact Dimensions Strip (only when published) */}
              {dimParts.length > 0 && (
                <div className="mt-2 flex items-center gap-1.5 text-[10.5px] text-white/75">
                  <Ruler className="h-3 w-3 shrink-0 text-violet-300" />
                  <span className="truncate">{dimParts.join(" · ")}</span>
                </div>
              )}

              {/* Concise Lens Compatibility & Specialty Badges */}
              <div className="mt-2 flex items-start gap-1.5 text-[10.5px] leading-snug text-white/80">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-300" />
                <span>{stats.rxSuitability}</span>
              </div>

              {stats.specialtyBadges.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {stats.specialtyBadges.map((badge) => (
                    <span
                      key={badge}
                      className="inline-flex items-center gap-1 rounded-full bg-violet-400/18 px-2 py-0.5 text-[9.5px] font-semibold text-violet-100 ring-1 ring-violet-300/25"
                    >
                      <Sparkles className="h-2.5 w-2.5" />
                      {badge}
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* Bottom Action Buttons */}
            <div className="mt-3 flex flex-wrap items-center justify-end gap-1.5 border-t border-white/10 pt-3">
              {product.product_url && (
                <a
                  href={product.product_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-full bg-white/12 px-3 py-2 text-[10.5px] font-bold text-violet-100 transition hover:bg-white/22 lg:py-1.5 touch-device:py-2"
                >
                  <ExternalLink className="h-3 w-3" />
                  Lenskart
                </a>
              )}

              {!isContact && (
                <button
                  type="button"
                  onClick={() => onTryOn(product)}
                  className="inline-flex items-center gap-1 rounded-full bg-white/14 px-3 py-2 text-[10.5px] font-bold text-white transition hover:bg-white/24 lg:py-1.5 touch-device:py-2"
                >
                  <Camera className="h-3.5 w-3.5" />
                  Try On
                </button>
              )}

              {inCartQty > 0 ? (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => onRemoveFromCart(product)}
                  className="inline-flex items-center gap-1 rounded-full bg-rose-500/85 px-3 py-2 text-[10.5px] font-bold text-white shadow-sm transition hover:bg-rose-500 active:scale-95 disabled:opacity-50 lg:py-1.5 touch-device:py-2"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Remove ({inCartQty})
                </button>
              ) : (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => onAddToCart(product)}
                  className="inline-flex items-center gap-1 rounded-full bg-white px-3.5 py-2 text-[10.5px] font-extrabold text-[#3c287a] shadow-sm transition hover:bg-[#f6f3ff] active:scale-95 disabled:opacity-50 lg:py-1.5 touch-device:py-2"
                >
                  <ShoppingCart className="h-3.5 w-3.5" />
                  Add to Cart
                </button>
              )}

              {inCartQty > 0 && (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => onAddToCart(product)}
                  className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-2 text-[10.5px] font-extrabold text-[#3c287a] shadow-sm transition hover:bg-[#f6f3ff] active:scale-95 disabled:opacity-50 lg:py-1.5 touch-device:py-2"
                  title="Add one more pair to cart"
                >
                  <Check className="h-3 w-3" />
                  +1
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {lightboxOpen && (
        <MagnifierLightbox
          product={product}
          imageAngle={imageAngle}
          onChangeAngle={setImageAngle}
          onClose={() => setLightboxOpen(false)}
        />
      )}
    </>
  );
}
