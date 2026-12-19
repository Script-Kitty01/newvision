import { useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  Info,
  Layers,
  Minus,
  Plus,
  ShieldCheck,
  ShoppingBag,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react";
import type {
  EyewearProduct,
  LensThicknessEstimate,
  ShoppingMode,
  VerificationCheck,
  VerifiedCart,
} from "../types";

interface VerifiedCartPanelProps {
  mode: ShoppingMode;
  cart: VerifiedCart | null;
  busyLineId: string | null;
  onQuantityChange: (cartLineId: string, quantity: number) => void;
  onLensChange: (cartLineId: string, lensCode: string) => void;
  onSwap: (cartLineId: string, newProductId: string) => void;
  onRemove: (cartLineId: string) => void;
  onClear: () => void;
  onTryOn: (product: EyewearProduct) => void;
}

const SPECIALTY_BADGE_MAP: Record<string, string> = {
  clip_on_switch: "Clip-On 2-in-1",
  computer_blu: "Computer Blu",
  sports_active: "Sports TR90",
  polarized_sun: "Polarized",
  petite_teen_fit: "Petite/Teen",
  high_rx_friendly: "High-Rx Ready",
  progressive_friendly: "Progressive Ready",
  kids_pediatric: "Kids Pediatric",
  contact_daily: "Daily",
  contact_monthly: "Monthly",
  contact_toric: "Toric",
  contact_multifocal: "Multifocal",
  contact_colored: "Colored",
};

function ThicknessComparisonBar({
  estimates,
  selectedIndex,
}: {
  estimates: LensThicknessEstimate[];
  selectedIndex: string;
}) {
  if (!estimates || estimates.length === 0) return null;
  const maxMm = Math.max(...estimates.map((e) => Math.max(e.edge_mm, e.center_mm)), 5);
  return (
    <div className="mt-2.5 rounded-2xl bg-white/90 p-3 ring-1 ring-[#e8e2ff]">
      <div className="mb-2 flex items-center justify-between">
        <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-[#6d52df]">
          <Layers className="h-3 w-3" />
          Estimated Lens Edge Thickness (approx)
        </span>
        <span className="text-[10px] text-slate-400">
          Selected: <strong className="text-[#191726]">{selectedIndex}</strong>
        </span>
      </div>
      <div className="space-y-1.5">
        {estimates.map((est) => {
          const mm = Math.max(est.edge_mm, est.center_mm);
          const pct = Math.min(100, Math.max(16, Math.round((mm / maxMm) * 100)));
          const isSelected = est.index === selectedIndex;
          return (
            <div key={est.index} className="flex items-center gap-2 text-[10px]">
              <span
                className={`w-20 shrink-0 truncate font-semibold sm:w-24 ${
                  isSelected ? "text-[#5d42c7]" : "text-slate-600"
                }`}
              >
                {est.label}
                {est.recommended ? " ★" : ""}
              </span>
              <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#f1ecff]">
                <div
                  className={`h-full rounded-full transition-all ${
                    isSelected
                      ? "bg-[#7c62e8]"
                      : est.protrudes_rim
                        ? "bg-amber-400/80"
                        : "bg-emerald-400/80"
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
              <span className="w-12 shrink-0 text-right font-bold text-[#191726]">
                {mm.toFixed(1)}mm
              </span>
              <span
                className={`w-14 shrink-0 rounded-full px-1.5 py-0.5 text-center text-[9px] font-bold ${
                  est.protrudes_rim
                    ? "bg-amber-50 text-amber-800"
                    : "bg-emerald-50 text-emerald-700"
                }`}
              >
                {est.protrudes_rim ? "Thick" : "Flush"}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function CheckBadge({ check }: { check: VerificationCheck }) {
  const styles = {
    pass: "bg-emerald-50/90 text-emerald-900 ring-emerald-200/80",
    warn: "bg-amber-50/90 text-amber-900 ring-amber-200/80",
    fail: "bg-rose-50/90 text-rose-900 ring-rose-200/80",
    info: "bg-[#f6f4fc] text-slate-700 ring-[#e7e2f8]",
  }[check.status];

  const Icon = {
    pass: CheckCircle2,
    warn: AlertTriangle,
    fail: XCircle,
    info: Info,
  }[check.status];

  const iconColor = {
    pass: "text-emerald-600",
    warn: "text-amber-600",
    fail: "text-rose-600",
    info: "text-[#8b72ee]",
  }[check.status];

  return (
    <div
      className={`flex items-start gap-1.5 rounded-xl px-2.5 py-1.5 text-[11px] ring-1 ${styles}`}
    >
      <Icon className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${iconColor}`} />
      <div>
        <span className="font-semibold">{check.label}:</span>{" "}
        <span className="opacity-90">{check.detail}</span>
      </div>
    </div>
  );
}

export function VerifiedCartPanel({
  mode,
  cart,
  busyLineId,
  onQuantityChange,
  onLensChange,
  onSwap,
  onRemove,
  onClear,
  onTryOn,
}: VerifiedCartPanelProps) {
  const [expandedLensLineId, setExpandedLensLineId] = useState<string | null>(null);
  const lines = cart?.lines || [];
  const totalQty =
    cart?.total_quantity ?? lines.reduce((sum, l) => sum + l.quantity, 0);
  const isContactMode = mode === "contact_lenses";
  const allContacts =
    isContactMode || (lines.length > 0 && lines.every((l) => l.product.classification === "contact_lens"));
  const unitNoun = allContacts
    ? totalQty === 1
      ? "box"
      : "boxes"
    : totalQty === 1
      ? "pair"
      : "pairs";

  return (
    <aside className="glass-card flex h-full min-h-0 flex-col overflow-hidden rounded-[22px] sm:rounded-[26px] lg:h-[calc(100vh-84px)] lg:rounded-[30px] touch-device:lg:h-full">
      <div className="flex items-center justify-between border-b border-white/70 px-3.5 py-2.5 sm:px-5 sm:py-3.5">
        <div className="flex items-center gap-2.5">
          <div className="relative flex h-8 w-8 items-center justify-center rounded-full bg-[#efeaff] text-[#6d52df]">
            <ShoppingBag className="h-4 w-4" />
            {totalQty > 0 && (
              <span className="absolute -top-1 -right-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-[#7c62e8] px-1 text-[9px] font-extrabold text-white shadow-xs">
                {totalQty}
              </span>
            )}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-[#191726]">
                Verified Cart ({totalQty} {unitNoun})
              </h2>
              {lines.length > 0 && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                    cart?.overall_verified
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-amber-100 text-amber-800"
                  }`}
                >
                  <ShieldCheck className="h-3 w-3" />
                  {cart?.overall_verified ? "VERIFIED" : "REVIEW"}
                </span>
              )}
            </div>
            <p className="text-[11px] text-slate-500">
              {isContactMode
                ? "Live Lenskart Contact Lenses · Rx & box checks (No Face Photo)"
                : mode === "kids"
                  ? "Live Lenskart Kids · Polycarbonate safety & age-band checks"
                  : "Deterministic pricing, Rx lens pairing & SKU checks"}
            </p>
          </div>
        </div>
        {lines.length > 0 && (
          <button
            onClick={onClear}
            className="rounded-full bg-white/80 px-3 py-1 text-[11px] font-semibold text-slate-500 transition hover:bg-rose-50 hover:text-rose-600"
          >
            Clear
          </button>
        )}
      </div>

      <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto px-3 py-3 sm:px-5 sm:py-4">
        {lines.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center rounded-[24px] border border-dashed border-[#d8ceff] bg-white/50 p-8 text-center">
            <div className="violet-pill flex h-14 w-14 items-center justify-center rounded-3xl text-white">
              <ShieldCheck className="h-7 w-7" />
            </div>
            <h3 className="mt-4 text-base font-bold text-[#191726]">
              Your Verified Cart is Ready
            </h3>
            <p className="mt-1.5 max-w-xs text-xs leading-relaxed text-slate-500">
              {isContactMode
                ? "Enter your Rx or chat your clear, astigmatism, multifocal, or colored preference — every box is scraped live from Lenskart without needing any face photos."
                : mode === "kids"
                  ? "Ask by age band (2–5, 5–8, or 8–12 yrs) — every Hooper kids frame is fetched live from Lenskart and paired with shatterproof Polycarbonate lenses."
                  : "Ask by text or voice — every frame added here is verified against Lenskart’s real catalog for exact SKUs, safe lenses, landed budget math, and face-shape fit."}
            </p>
          </div>
        ) : (
          <>
            {cart && cart.cart_checks.length > 0 && (
              <div className="space-y-1.5">
                {cart.cart_checks.map((c, idx) => (
                  <CheckBadge key={idx} check={c} />
                ))}
              </div>
            )}

            {lines.map((line) => {
              const p = line.product;
              const isBusy = busyLineId === line.cart_line_id;
              return (
                <div
                  key={line.cart_line_id}
                  className={`glass-tile rounded-[24px] p-4 transition ${
                    isBusy ? "opacity-60" : ""
                  }`}
                >
                  <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#efeaff] px-3 py-1 text-[11px] font-bold text-[#6d52df]">
                      <Sparkles className="h-3 w-3" />
                      {line.slot_label}
                    </span>
                    <div className="flex items-center gap-1.5">
                      {/* Quantity Stepper (- Qty +) */}
                      <div className="inline-flex items-center rounded-full bg-[#f4f1fc] p-0.5 ring-1 ring-[#dfd7ff]">
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => onQuantityChange(line.cart_line_id, line.quantity - 1)}
                          title={line.quantity === 1 ? "Remove item" : "Decrease quantity"}
                          className="flex h-8 w-8 items-center justify-center rounded-full text-[#5d42c7] transition hover:bg-white disabled:opacity-40 lg:h-6 lg:w-6 touch-device:h-8 touch-device:w-8"
                        >
                          <Minus className="h-3.5 w-3.5 lg:h-3 lg:w-3" />
                        </button>
                        <span className="min-w-[26px] text-center text-xs font-extrabold text-[#191726]">
                          {line.quantity}
                        </span>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => onQuantityChange(line.cart_line_id, line.quantity + 1)}
                          title="Add one more"
                          className="flex h-8 w-8 items-center justify-center rounded-full bg-[#7c62e8] text-white transition hover:bg-[#6d52df] disabled:opacity-40 lg:h-6 lg:w-6 touch-device:h-8 touch-device:w-8"
                        >
                          <Plus className="h-3.5 w-3.5 lg:h-3 lg:w-3" />
                        </button>
                      </div>

                      {p.classification !== "contact_lens" && (
                        <button
                          onClick={() => onTryOn(p)}
                          className="violet-pill inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-[11px] font-semibold text-white transition active:scale-95 lg:py-1 touch-device:py-1.5"
                        >
                          <Eye className="h-3 w-3" />
                          2D Try-On
                        </button>
                      )}
                      <button
                        onClick={() => onRemove(line.cart_line_id)}
                        title="Remove"
                        className="rounded-full p-2 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600 lg:p-1.5 touch-device:p-2"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <div className="flex gap-3">
                    <div className="relative flex h-16 w-20 shrink-0 items-center justify-center overflow-hidden rounded-2xl bg-white p-1.5 ring-1 ring-slate-100 sm:h-20 sm:w-28">
                      <img
                        src={p.image_url}
                        alt={p.product_name}
                        className="h-full w-full object-contain"
                      />
                      {line.quantity > 1 && (
                        <span className="absolute bottom-1 right-1 rounded-full bg-[#7c62e8] px-2 py-0.5 text-[10px] font-extrabold text-white shadow-xs">
                          Qty {line.quantity}
                        </span>
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="text-[10px] font-bold uppercase tracking-wider text-[#7c62e8]">
                            {p.brand_name}
                          </p>
                          <h3 className="line-clamp-2 text-xs font-bold leading-snug text-[#191726]">
                            {p.product_name}
                          </h3>
                        </div>
                        <div className="shrink-0 text-right">
                          <div className="text-sm font-extrabold text-[#191726]">
                            ₹{line.line_total.toLocaleString("en-IN")}
                          </div>
                          {line.quantity > 1 && (
                            <div className="text-[10px] font-semibold text-[#6d52df]">
                              {line.quantity} × ₹{line.unit_total.toLocaleString("en-IN")}
                            </div>
                          )}
                          {p.market_price > p.lenskart_price && (
                            <div className="text-[10px] text-slate-400 line-through">
                              MRP ₹{(p.market_price * line.quantity).toLocaleString("en-IN")}
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="mt-2 flex flex-wrap gap-1">
                        {(p.classification === "contact_lens"
                          ? [
                              p.cl_power_type || p.frame_shape,
                              p.cl_disposability || p.frame_type,
                              p.cl_pack_size || p.frame_size || "Box",
                              p.cl_usage_hours,
                              p.normalized_color !== "Clear" ? p.normalized_color : null,
                            ].filter((v): v is string => Boolean(v))
                          : [
                              p.frame_shape,
                              p.frame_type,
                              p.frame_material,
                              p.normalized_color,
                              p.age_group || p.frame_size || "Standard",
                            ]
                        ).map((tag, i) => (
                          <span
                            key={i}
                            className="rounded-full bg-[#f4f1fc] px-2 py-0.5 text-[10px] font-semibold text-[#554784]"
                          >
                            {tag}
                          </span>
                        ))}
                        {p.source === "live_lenskart" && (
                          <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 ring-1 ring-emerald-200/70">
                            Live Lenskart
                          </span>
                        )}
                        {(p.specialty_tags || [])
                          .filter((t) => SPECIALTY_BADGE_MAP[t])
                          .slice(0, 2)
                          .map((t) => (
                            <span
                              key={t}
                              className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 ring-1 ring-emerald-200/70"
                            >
                              {SPECIALTY_BADGE_MAP[t]}
                            </span>
                          ))}
                      </div>
                    </div>
                  </div>

                  {/* Active Lens Package + Interactive Lens Configurator Toggle */}
                  <div className="mt-3 rounded-2xl bg-[#f7f4ff] px-3 py-2.5 text-[11px]">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-bold text-[#191726]">
                            {line.lens_package.name}
                          </span>
                          <span className="rounded-full bg-white px-2 py-0.5 text-[9px] font-extrabold text-[#6d52df] ring-1 ring-[#e2daff]">
                            {line.lens_package.lens_material || "Optical"} · {line.lens_package.lens_index}
                          </span>
                        </div>
                        <p className="mt-0.5 text-[10px] text-slate-500">
                          {line.lens_package.reason}
                        </p>
                      </div>
                      <div className="shrink-0 text-right">
                        <div className="font-bold text-[#6d52df]">
                          {line.lens_package.addon_price > 0
                            ? line.quantity > 1
                              ? `${line.quantity} × +₹${line.lens_package.addon_price.toLocaleString("en-IN")}`
                              : `+₹${line.lens_package.addon_price.toLocaleString("en-IN")}`
                            : "Included"}
                        </div>
                        {line.available_lens_packages &&
                          line.available_lens_packages.length > 1 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedLensLineId((cur) =>
                                  cur === line.cart_line_id ? null : line.cart_line_id
                                )
                              }
                              className="mt-1 inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[10px] font-bold text-[#5d42c7] ring-1 ring-[#dcd3ff] transition hover:bg-[#efeaff]"
                            >
                              <SlidersHorizontal className="h-2.5 w-2.5" />
                              Customize Lens
                              {expandedLensLineId === line.cart_line_id ? (
                                <ChevronUp className="h-3 w-3" />
                              ) : (
                                <ChevronDown className="h-3 w-3" />
                              )}
                            </button>
                          )}
                      </div>
                    </div>

                    {/* Expandable Interactive Lens Selector */}
                    {expandedLensLineId === line.cart_line_id &&
                      line.available_lens_packages && (
                        <div className="mt-2.5 space-y-1.5 border-t border-[#e7e0ff] pt-2.5">
                          <p className="text-[10px] font-bold uppercase tracking-wider text-[#6d52df]">
                            Switch Lens Index / Coating / Type (Instant Re-Verification)
                          </p>
                          <div className="grid grid-cols-1 gap-1.5">
                            {line.available_lens_packages.map((opt) => {
                              const isCurrent = opt.code === line.lens_package.code;
                              return (
                                <button
                                  key={opt.code}
                                  type="button"
                                  disabled={isBusy || isCurrent}
                                  onClick={() => onLensChange(line.cart_line_id, opt.code)}
                                  className={`flex items-start justify-between gap-2 rounded-xl px-2.5 py-2 text-left transition ${
                                    isCurrent
                                      ? "bg-[#7c62e8] text-white shadow-xs"
                                      : opt.compatible
                                        ? "bg-white text-[#191726] ring-1 ring-[#e5dfff] hover:bg-[#f1ecff]"
                                        : "bg-amber-50/80 text-amber-950 ring-1 ring-amber-200/80 hover:bg-amber-100/70"
                                  }`}
                                >
                                  <div className="min-w-0 flex-1">
                                    <div className="flex items-center gap-1.5">
                                      <span className="truncate text-[11px] font-bold">
                                        {opt.name}
                                      </span>
                                      {!opt.compatible && !isCurrent && (
                                        <span className="rounded-full bg-amber-200/80 px-1.5 py-0.5 text-[9px] font-extrabold text-amber-900">
                                          Caution
                                        </span>
                                      )}
                                    </div>
                                    <p
                                      className={`mt-0.5 text-[10px] ${
                                        isCurrent
                                          ? "text-white/85"
                                          : opt.compatible
                                            ? "text-slate-500"
                                            : "text-amber-800"
                                      }`}
                                    >
                                      {opt.compatibility_note || opt.features.slice(0, 3).join(" · ")}
                                    </p>
                                  </div>
                                  <span
                                    className={`shrink-0 text-[11px] font-extrabold ${
                                      isCurrent ? "text-white" : "text-[#6d52df]"
                                    }`}
                                  >
                                    {opt.addon_price > 0
                                      ? `+₹${opt.addon_price.toLocaleString("en-IN")}`
                                      : "₹0"}
                                  </span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}
                  </div>

                  {/* Visual Lens Edge Thickness Preview Bar */}
                  <ThicknessComparisonBar
                    estimates={line.lens_package.thickness_comparison}
                    selectedIndex={line.lens_package.lens_index}
                  />

                  <div className="mt-2.5 space-y-1.5">
                    {line.checks.map((c, idx) => (
                      <CheckBadge key={idx} check={c} />
                    ))}
                  </div>

                  {line.alternatives.length > 0 && (
                    <div className="mt-3 border-t border-slate-100 pt-3">
                      <div className="mb-2 flex items-center gap-1 text-[11px] font-bold text-slate-500">
                        <ArrowLeftRight className="h-3 w-3 text-[#7c62e8]" />
                        1-Click Verified Swaps
                      </div>
                      <div className="scrollbar-thin flex gap-2 overflow-x-auto pb-1">
                        {line.alternatives.map((alt) => (
                          <div
                            key={alt.product_id}
                            className="flex w-44 shrink-0 flex-col justify-between rounded-2xl bg-[#f9f8fe] p-2.5 ring-1 ring-[#ece7ff]"
                          >
                            <div>
                              <div className="flex h-12 items-center justify-center rounded-xl bg-white p-1">
                                <img
                                  src={alt.image_url}
                                  alt={alt.product_name}
                                  className="h-full w-full object-contain"
                                />
                              </div>
                              <p className="mt-1.5 line-clamp-1 text-[11px] font-bold text-[#191726]">
                                {alt.brand_name} · {alt.frame_shape}
                              </p>
                              <p className="text-[10px] text-slate-500">
                                {alt.frame_type} · {alt.normalized_color} · ₹
                                {alt.lenskart_price.toLocaleString("en-IN")}
                              </p>
                            </div>
                            <div className="mt-2 flex gap-1.5">
                              <button
                                onClick={() => onSwap(line.cart_line_id, alt.product_id)}
                                disabled={isBusy}
                                className="flex-1 rounded-full bg-white py-1 text-[10px] font-bold text-[#6d52df] ring-1 ring-[#dcd3ff] transition hover:bg-[#7c62e8] hover:text-white"
                              >
                                Swap In
                              </button>
                              <button
                                onClick={() => onTryOn(alt)}
                                className="rounded-full bg-white px-2.5 py-1 text-[10px] font-semibold text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"
                              >
                                Try
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )}
      </div>

      {cart && lines.length > 0 && (
        <div className="border-t border-white/80 bg-white/80 px-4 py-3 pb-[max(0.875rem,env(safe-area-inset-bottom))] sm:px-5 sm:py-4 lg:pb-4">
          <div className="space-y-1 text-xs text-slate-600">
            <div className="flex justify-between">
              <span>Frames subtotal</span>
              <span className="font-semibold text-[#191726]">
                ₹{cart.frame_subtotal.toLocaleString("en-IN")}
              </span>
            </div>
            <div className="flex justify-between">
              <span>Paired lenses</span>
              <span className="font-semibold text-[#191726]">
                ₹{cart.lens_subtotal.toLocaleString("en-IN")}
              </span>
            </div>
            {cart.total_savings > 0 && (
              <div className="flex justify-between text-emerald-700">
                <span>Catalog savings vs MRP</span>
                <span className="font-bold">
                  -₹{cart.total_savings.toLocaleString("en-IN")}
                </span>
              </div>
            )}
            <div className="flex items-baseline justify-between border-t border-slate-200/70 pt-2 text-base font-extrabold text-[#191726]">
              <span>Verified Total</span>
              <span>₹{cart.total_price.toLocaleString("en-IN")}</span>
            </div>
          </div>
          {cart.budget_limit && (
            <div className="mt-2 flex items-center justify-between text-[11px]">
              <span className="text-slate-500">
                Budget cap: ₹{cart.budget_limit.toLocaleString("en-IN")}
              </span>
              <span
                className={`font-bold ${
                  cart.total_price <= cart.budget_limit
                    ? "text-emerald-700"
                    : "text-rose-600"
                }`}
              >
                {cart.total_price <= cart.budget_limit
                  ? `₹${(cart.budget_limit - cart.total_price).toLocaleString("en-IN")} under budget`
                  : `₹${(cart.total_price - cart.budget_limit).toLocaleString("en-IN")} over budget`}
              </span>
            </div>
          )}
        </div>
      )}
    </aside>
  );
}
