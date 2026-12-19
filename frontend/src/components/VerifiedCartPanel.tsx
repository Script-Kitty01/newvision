import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  Eye,
  Info,
  Minus,
  Plus,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react";
import type { EyewearProduct, VerificationCheck, VerifiedCart } from "../types";

interface VerifiedCartPanelProps {
  cart: VerifiedCart | null;
  busyLineId: string | null;
  onQuantityChange: (cartLineId: string, quantity: number) => void;
  onSwap: (cartLineId: string, newProductId: string) => void;
  onRemove: (cartLineId: string) => void;
  onClear: () => void;
  onTryOn: (product: EyewearProduct) => void;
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
  cart,
  busyLineId,
  onQuantityChange,
  onSwap,
  onRemove,
  onClear,
  onTryOn,
}: VerifiedCartPanelProps) {
  const lines = cart?.lines || [];
  const totalQty =
    cart?.total_quantity ?? lines.reduce((sum, l) => sum + l.quantity, 0);

  return (
    <aside className="glass-card flex h-[calc(100vh-84px)] flex-col overflow-hidden rounded-[30px]">
      <div className="flex items-center justify-between border-b border-white/70 px-5 py-3.5">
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
                Verified Cart ({totalQty} {totalQty === 1 ? "pair" : "pairs"})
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
              Deterministic pricing, Rx lens pairing &amp; SKU checks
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

      <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {lines.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center rounded-[24px] border border-dashed border-[#d8ceff] bg-white/50 p-8 text-center">
            <div className="violet-pill flex h-14 w-14 items-center justify-center rounded-3xl text-white">
              <ShieldCheck className="h-7 w-7" />
            </div>
            <h3 className="mt-4 text-base font-bold text-[#191726]">
              Your Verified Cart is Ready
            </h3>
            <p className="mt-1.5 max-w-xs text-xs leading-relaxed text-slate-500">
              Ask by text or voice — every frame added here is verified against Lenskart’s real
              catalog for exact SKUs, safe lenses, landed budget math, and face-shape fit.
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
                          className="flex h-6 w-6 items-center justify-center rounded-full text-[#5d42c7] transition hover:bg-white disabled:opacity-40"
                        >
                          <Minus className="h-3 w-3" />
                        </button>
                        <span className="min-w-[26px] text-center text-xs font-extrabold text-[#191726]">
                          {line.quantity}
                        </span>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => onQuantityChange(line.cart_line_id, line.quantity + 1)}
                          title="Add one more"
                          className="flex h-6 w-6 items-center justify-center rounded-full bg-[#7c62e8] text-white transition hover:bg-[#6d52df] disabled:opacity-40"
                        >
                          <Plus className="h-3 w-3" />
                        </button>
                      </div>

                      <button
                        onClick={() => onTryOn(p)}
                        className="violet-pill inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-semibold text-white transition active:scale-95"
                      >
                        <Eye className="h-3 w-3" />
                        2D Try-On
                      </button>
                      <button
                        onClick={() => onRemove(line.cart_line_id)}
                        title="Remove"
                        className="rounded-full p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <div className="flex gap-3">
                    <div className="relative flex h-20 w-28 shrink-0 items-center justify-center overflow-hidden rounded-2xl bg-white p-1.5 ring-1 ring-slate-100">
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
                        {[
                          p.frame_shape,
                          p.frame_type,
                          p.frame_material,
                          p.normalized_color,
                          p.frame_size || "Standard",
                        ].map((tag, i) => (
                          <span
                            key={i}
                            className="rounded-full bg-[#f4f1fc] px-2 py-0.5 text-[10px] font-semibold text-[#554784]"
                          >
                            {tag}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div className="mt-3 flex items-center justify-between rounded-2xl bg-[#f7f4ff] px-3 py-2 text-[11px]">
                    <div>
                      <span className="font-bold text-[#191726]">
                        {line.lens_package.name}
                      </span>
                      <p className="text-[10px] text-slate-500">{line.lens_package.reason}</p>
                    </div>
                    <span className="shrink-0 text-right font-bold text-[#6d52df]">
                      {line.lens_package.addon_price > 0
                        ? line.quantity > 1
                          ? `${line.quantity} × +₹${line.lens_package.addon_price.toLocaleString("en-IN")} = +₹${(line.lens_package.addon_price * line.quantity).toLocaleString("en-IN")}`
                          : `+₹${line.lens_package.addon_price.toLocaleString("en-IN")}`
                        : "Included"}
                    </span>
                  </div>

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
        <div className="border-t border-white/80 bg-white/80 px-5 py-4">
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
