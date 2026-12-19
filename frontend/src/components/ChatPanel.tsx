import { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Camera,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  MessageSquareText,
  Mic,
  Play,
  Plus,
  Send,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  Star,
} from "lucide-react";
import type {
  ChatMessage,
  EyewearProduct,
  FaceFitProfile,
  TraceStep,
  VerifiedCart,
} from "../types";

interface ChatPanelProps {
  messages: ChatMessage[];
  cart: VerifiedCart | null;
  isLoading: boolean;
  addingProductId: string | null;
  quickAddTarget: EyewearProduct | null;
  liveStatus: string;
  liveTrace: TraceStep[];
  faceProfile: FaceFitProfile | null;
  onSend: (text: string, viaVoice?: boolean) => void;
  onAddToCart: (product: EyewearProduct) => void;
  onTryOn: (product: EyewearProduct) => void;
  onOpenFaceScan: () => void;
  onOpenVoice: () => void;
}

const TOPICS = ["All", "Coding & Blu", "Driving Sun", "High Power", "Face-Fit"] as const;

const DISCOVER_CARDS = [
  {
    topic: "Coding & Blu",
    title: "2-Pair Coding + Driving Bundle",
    subtitle: "Black half-rim Blu glasses + polarized driving sunglasses under ₹5,000",
    prompt:
      "I need lightweight black half-rim eyeglasses with blue-cut lenses for 10 hours of coding, plus polarized driving sunglasses — total cart under ₹5,000.",
  },
  {
    topic: "High Power",
    title: "High Power (-5.25D) Safe Fit",
    subtitle: "Sturdy lightweight frame + 1.67 high-index thin lenses under ₹3,500",
    prompt:
      "My power is -5.25 in both eyes. Build a verified cart with a sturdy lightweight frame under ₹3,500 including high-index lenses.",
  },
  {
    topic: "Face-Fit",
    title: "Match My Face Shape & Tone",
    subtitle: "Cohort-verified everyday eyeglasses tailored to my face structure",
    prompt:
      "Pick the best everyday eyeglasses that match my face shape and skin tone, lightweight and under ₹2,500 with blue-cut lenses.",
  },
  {
    topic: "Driving Sun",
    title: "Impossible Budget Trade-Off",
    subtitle: "See near-miss auto-detection when asking for titanium rimless under ₹1,200",
    prompt: "Find titanium rimless eyeglasses with blue-cut lenses under ₹1,200.",
  },
];

function formatInline(text: string) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((seg, j) => {
    if (seg.startsWith("**") && seg.endsWith("**")) {
      return (
        <strong key={j} className="font-bold text-[#191726]">
          {seg.slice(2, -2)}
        </strong>
      );
    }
    if (seg.startsWith("`") && seg.endsWith("`")) {
      return (
        <code
          key={j}
          className="rounded-md bg-[#f2eeff] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-[#6d52df]"
        >
          {seg.slice(1, -1)}
        </code>
      );
    }
    return <span key={j}>{seg}</span>;
  });
}

function renderFormattedText(text: string) {
  const lines = text.split("\n");
  return (
    <div className="space-y-1.5 text-[13.5px] leading-relaxed text-[#2a273b]">
      {lines.map((line, i) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={i} className="h-1" />;
        if (/^[-*_]{3,}$/.test(trimmed)) {
          return <hr key={i} className="my-2 border-slate-200/80" />;
        }
        // Skip markdown table separator rows like |---|---|
        if (/^\|[\s:-]+\|/.test(trimmed)) return null;
        // Render markdown table rows cleanly as sleek key/value rows
        if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
          const cells = trimmed
            .slice(1, -1)
            .split("|")
            .map((c) => c.trim());
          if (cells.length >= 2) {
            return (
              <div
                key={i}
                className="flex items-baseline justify-between gap-3 rounded-xl bg-[#f8f6ff] px-3 py-1.5 text-xs"
              >
                <span className="font-semibold text-[#5a4b8c]">{formatInline(cells[0])}</span>
                <span className="text-right font-medium text-[#191726]">
                  {formatInline(cells.slice(1).join(" · "))}
                </span>
              </div>
            );
          }
        }
        if (/^#{1,3}\s+/.test(trimmed)) {
          const heading = trimmed.replace(/^#{1,3}\s+/, "");
          return (
            <h4 key={i} className="pt-1 text-sm font-extrabold text-[#191726]">
              {formatInline(heading)}
            </h4>
          );
        }
        if (trimmed.startsWith("> ")) {
          return (
            <div
              key={i}
              className="rounded-xl border-l-3 border-[#8b72ee] bg-[#f7f4ff] px-3 py-2 text-xs text-[#3f375c]"
            >
              {formatInline(trimmed.slice(2))}
            </div>
          );
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("• ")) {
          return (
            <div key={i} className="flex gap-2 pl-1">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#8b72ee]" />
              <div>{formatInline(trimmed.slice(2))}</div>
            </div>
          );
        }
        return <p key={i}>{formatInline(line)}</p>;
      })}
    </div>
  );
}

function VoiceWaveformPill({ durationSec }: { durationSec: number }) {
  const bars = [4, 10, 16, 8, 18, 12, 20, 9, 15, 22, 14, 10, 18, 7, 13, 19, 11, 6, 14, 9, 5];
  return (
    <div className="mt-1.5 flex items-center gap-3 rounded-full bg-[#191726] px-4 py-2.5 text-white shadow-md">
      <div className="flex items-center gap-[3px]">
        {bars.map((h, i) => (
          <span
            key={i}
            className="w-[2.5px] rounded-full bg-white/85"
            style={{ height: `${h}px` }}
          />
        ))}
      </div>
      <span className="font-mono text-[11px] text-white/70">
        00:{String(Math.max(3, durationSec)).padStart(2, "0")}
      </span>
      <span className="flex h-6 w-6 items-center justify-center rounded-full bg-white/15">
        <Play className="h-3 w-3 fill-white text-white" />
      </span>
    </div>
  );
}

function TraceDrawer({
  trace,
  latencyMs,
  groundingVerified,
}: {
  trace: TraceStep[];
  latencyMs?: number;
  groundingVerified?: boolean;
}) {
  const [open, setOpen] = useState(false);
  if (!trace.length) return null;

  return (
    <div className="mt-3 rounded-2xl border border-[#ece7ff] bg-[#f8f6ff]/90">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between px-3 py-2 text-[11px] font-semibold text-[#5a4b8c] hover:text-[#191726]"
      >
        <span className="flex flex-wrap items-center gap-1.5">
          <Activity className="h-3.5 w-3.5 text-[#7c62e8]" />
          <span>Agent Trace ({trace.length})</span>
          {latencyMs !== undefined && (
            <span className="rounded-full bg-white px-2 py-0.5 text-[10px] text-slate-500">
              {(latencyMs / 1000).toFixed(1)}s
            </span>
          )}
          {groundingVerified && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
              <ShieldCheck className="h-3 w-3" />
              0 Hallucinated SKUs
            </span>
          )}
        </span>
        {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>

      {open && (
        <div className="space-y-1.5 border-t border-[#ece7ff] px-3 py-2.5">
          {trace.map((step, idx) => (
            <div
              key={idx}
              className="flex items-start gap-2 rounded-xl bg-white px-2.5 py-2 text-[11px] shadow-2xs"
            >
              {step.status === "ok" ? (
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
              ) : (
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-[#191726]">{step.title}</span>
                  {step.duration_ms > 0 && (
                    <span className="font-mono text-[10px] text-slate-400">
                      {step.duration_ms}ms
                    </span>
                  )}
                </div>
                <p className="mt-0.5 break-words text-[11px] text-slate-500">{step.detail}</p>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function AssistantVisualCard({
  message,
  cartQtyByProductId,
  addingProductId,
  onAddToCart,
  onTryOn,
  onSend,
  isLoading,
}: {
  message: ChatMessage;
  cartQtyByProductId: Map<string, number>;
  addingProductId: string | null;
  onAddToCart: (product: EyewearProduct) => void;
  onTryOn: (product: EyewearProduct) => void;
  onSend: (text: string, viaVoice?: boolean) => void;
  isLoading: boolean;
}) {
  const candidates = message.candidates || [];
  const [tab, setTab] = useState<"all" | "value" | "cart">("all");
  const [selectedId, setSelectedId] = useState<string>(
    candidates[0]?.product_id || ""
  );
  const [showFullNotes, setShowFullNotes] = useState(false);

  // Build concise 1–2 line headline from the assistant's reply (strip tables/markdown bloat)
  const cleanSummary = message.content
    .split("\n")
    .map((l) => l.trim())
    .filter(
      (l) =>
        l &&
        !l.startsWith("|") &&
        !l.startsWith("---") &&
        !/^#{1,3}\s+/.test(l)
    )
    .slice(0, 2)
    .join(" ")
    .replace(/\*\*/g, "")
    .replace(/^[-•>]\s*/, "");

  // Plain text reply when no product candidates were returned
  if (candidates.length === 0) {
    return (
      <div className="rounded-[24px] bg-white/95 px-4 py-3 text-[#191726] shadow-sm ring-1 ring-white">
        {renderFormattedText(message.content)}
        {message.tradeoffs && message.tradeoffs.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {message.tradeoffs.map((t, idx) => (
              <button
                key={idx}
                onClick={() => onSend(t, false)}
                disabled={isLoading}
                className="rounded-full bg-[#fff4e6] px-3 py-1 text-[11px] font-semibold text-amber-900 ring-1 ring-amber-200 transition hover:bg-amber-100"
              >
                ↳ {t}
              </button>
            ))}
          </div>
        )}
        <TraceDrawer
          trace={message.trace || []}
          latencyMs={message.latencyMs}
          groundingVerified={message.groundingVerified}
        />
      </div>
    );
  }

  const displayed =
    tab === "cart"
      ? candidates.filter((c) => (cartQtyByProductId.get(c.product_id) || 0) > 0)
      : tab === "value"
        ? [...candidates].sort((a, b) => a.lenskart_price - b.lenskart_price)
        : candidates;

  const gridItems = (displayed.length > 0 ? displayed : candidates).slice(0, 9);
  const activeItem =
    candidates.find((c) => c.product_id === selectedId) || gridItems[0];
  const activeQty = activeItem
    ? cartQtyByProductId.get(activeItem.product_id) || 0
    : 0;

  return (
    <div className="twilight-grid-card w-full overflow-hidden rounded-[28px] text-white">
      <div className="p-4 pb-3.5">
        {/* Segmented Pill Switcher matching reference top bar */}
        <div className="mx-auto flex max-w-sm items-center rounded-full bg-white/12 p-1 backdrop-blur-sm">
          {(
            [
              { id: "all", label: "All Picks" },
              { id: "value", label: "Best Price" },
              { id: "cart", label: "In Cart" },
            ] as const
          ).map((t) => {
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`flex-1 rounded-full py-1.5 text-[11px] font-bold transition ${
                  active
                    ? "bg-white text-[#2d254c] shadow-sm"
                    : "text-white/75 hover:text-white"
                }`}
              >
                {t.label}
              </button>
            );
          })}
        </div>

        {/* Short Punchy Headline */}
        <p className="mt-3 text-center text-xs font-semibold leading-snug text-white/95">
          {cleanSummary.length > 170 ? `${cleanSummary.slice(0, 168)}…` : cleanSummary}
        </p>

        {/* 3-Column Frosted Tile Grid matching reference */}
        <div className="mt-3.5 grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          {gridItems.map((item) => {
            const inCartQty = cartQtyByProductId.get(item.product_id) || 0;
            const isSelected = activeItem?.product_id === item.product_id;
            const isLit = inCartQty > 0 || isSelected;
            return (
              <button
                key={item.product_id}
                type="button"
                onClick={() => {
                  setSelectedId(item.product_id);
                  if (inCartQty === 0) {
                    onAddToCart(item);
                  }
                }}
                className={`group relative flex flex-col items-center justify-between rounded-[20px] p-2.5 text-center transition duration-150 active:scale-[0.97] ${
                  isLit ? "twilight-tile-active text-white" : "twilight-tile text-white/90"
                }`}
              >
                {/* Top-right Star / In-Cart Check indicator */}
                <span
                  className={`absolute top-2 right-2 flex h-5 w-5 items-center justify-center rounded-full ${
                    inCartQty > 0
                      ? "bg-white text-[#5d42c7]"
                      : "text-white/70 group-hover:text-white"
                  }`}
                  title={inCartQty > 0 ? `In cart (${inCartQty})` : "Click to add to cart"}
                >
                  {inCartQty > 0 ? (
                    <Check className="h-3 w-3 stroke-[3]" />
                  ) : (
                    <Star className="h-3.5 w-3.5" />
                  )}
                </span>

                {/* Frame Thumbnail */}
                <div className="mt-2 flex h-12 w-full items-center justify-center rounded-xl bg-white/95 p-1.5 shadow-2xs">
                  <img
                    src={item.image_url}
                    alt={item.product_name}
                    className="h-full w-full object-contain"
                  />
                </div>

                {/* Concise Tile Labels */}
                <div className="mt-2 w-full">
                  <p className="truncate text-[11px] font-bold leading-tight">
                    {item.brand_family}
                  </p>
                  <p className="mt-0.5 truncate text-[10px] text-white/80">
                    {item.frame_shape} · {item.normalized_color}
                  </p>
                  <div className="mt-1 flex items-center justify-center gap-1">
                    <span className="rounded-full bg-black/20 px-2 py-0.5 text-[10px] font-extrabold">
                      ₹{item.lenskart_price.toLocaleString("en-IN")}
                    </span>
                    {inCartQty > 0 && (
                      <span className="rounded-full bg-white/25 px-1.5 py-0.5 text-[9px] font-bold">
                        ×{inCartQty}
                      </span>
                    )}
                  </div>
                </div>

                {/* Subtle 3-dot indicator at bottom of tile */}
                <div className="mt-1.5 flex items-center justify-center gap-1 opacity-75">
                  <span className="h-1 w-1 rounded-full bg-white" />
                  <span className="h-1 w-1 rounded-full bg-white/70" />
                  <span className="h-1 w-1 rounded-full bg-white/45" />
                </div>
              </button>
            );
          })}
        </div>

        {/* Trade-off pills if any */}
        {message.tradeoffs && message.tradeoffs.length > 0 && (
          <div className="mt-3 flex flex-wrap justify-center gap-1.5">
            {message.tradeoffs.map((t, idx) => (
              <button
                key={idx}
                onClick={() => onSend(t, false)}
                disabled={isLoading}
                className="rounded-full bg-amber-300/20 px-3 py-1 text-[10px] font-semibold text-amber-100 ring-1 ring-amber-200/35 hover:bg-amber-300/30"
              >
                ↳ {t}
              </button>
            ))}
          </div>
        )}

        {/* Collapsible Full Agent Notes & Trace */}
        <div className="mt-3 flex items-center justify-between text-[10px] text-white/70">
          <button
            type="button"
            onClick={() => setShowFullNotes((s) => !s)}
            className="inline-flex items-center gap-1 rounded-full bg-white/10 px-2.5 py-1 font-semibold hover:bg-white/20 hover:text-white"
          >
            <Activity className="h-3 w-3" />
            {showFullNotes ? "Hide Agent Notes & Trace" : `Agent Notes & Trace (${message.trace?.length || 0})`}
            {showFullNotes ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
          {message.groundingVerified && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-400/20 px-2 py-0.5 font-semibold text-emerald-200">
              <ShieldCheck className="h-3 w-3" />
              0 Hallucinated SKUs
              {message.latencyMs !== undefined && ` · ${(message.latencyMs / 1000).toFixed(1)}s`}
            </span>
          )}
        </div>

        {showFullNotes && (
          <div className="mt-2.5 rounded-2xl bg-white/95 p-3 text-[#191726]">
            {renderFormattedText(message.content)}
            <TraceDrawer
              trace={message.trace || []}
              latencyMs={message.latencyMs}
              groundingVerified={message.groundingVerified}
            />
          </div>
        )}
      </div>

      {/* Bottom Lavender Dock Bar matching reference bottom player bar */}
      {activeItem && (
        <div className="flex items-center justify-between gap-2 bg-gradient-to-r from-[#9d83dc] to-[#876cc9] px-4 py-2.5">
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-extrabold text-white">
              {activeItem.brand_family} · {activeItem.frame_shape} ({activeItem.frame_type})
            </p>
            <p className="truncate text-[10px] text-white/85">
              ₹{activeItem.lenskart_price.toLocaleString("en-IN")} · {activeItem.frame_material} ·{" "}
              {activeItem.frame_size || "Standard"}
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => onTryOn(activeItem)}
              title="2D Virtual Try-On"
              className="flex h-8 w-8 items-center justify-center rounded-full bg-white/20 text-white transition hover:bg-white/30"
            >
              <Eye className="h-4 w-4" />
            </button>
            <button
              type="button"
              disabled={addingProductId === activeItem.product_id}
              onClick={() => onAddToCart(activeItem)}
              className="inline-flex items-center gap-1.5 rounded-full bg-white px-3.5 py-1.5 text-[11px] font-extrabold text-[#3c287a] shadow-sm transition hover:bg-[#f6f3ff] active:scale-95 disabled:opacity-50"
            >
              <ShoppingCart className="h-3.5 w-3.5" />
              {addingProductId === activeItem.product_id
                ? "Adding..."
                : activeQty > 0
                  ? `In Cart (${activeQty}) +1`
                  : "Add to Cart"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function ChatPanel({
  messages,
  cart,
  isLoading,
  addingProductId,
  quickAddTarget,
  liveStatus,
  liveTrace,
  faceProfile,
  onSend,
  onAddToCart,
  onTryOn,
  onOpenFaceScan,
  onOpenVoice,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [activeTopic, setActiveTopic] = useState<(typeof TOPICS)[number]>("All");
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const cartQtyByProductId = new Map<string, number>();
  for (const line of cart?.lines || []) {
    cartQtyByProductId.set(line.product.product_id, line.quantity);
  }

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading, liveTrace]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || isLoading) return;
    setInput("");
    onSend(trimmed, false);
  };

  const filteredCards =
    activeTopic === "All"
      ? DISCOVER_CARDS
      : DISCOVER_CARDS.filter((c) => c.topic === activeTopic);

  return (
    <section className="glass-card flex h-[calc(100vh-84px)] flex-col overflow-hidden rounded-[30px]">
      <div className="flex items-center justify-between border-b border-white/70 px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <div className="violet-pill flex h-8 w-8 items-center justify-center rounded-full text-white">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-[#191726]">Smart Eyewear Chat</h2>
            <p className="text-[11px] text-slate-500">
              One request → Hybrid Search → Verified Cart
            </p>
          </div>
        </div>
        {faceProfile && (
          <span className="rounded-full bg-[#efeaff] px-2.5 py-1 text-[11px] font-semibold text-[#6d52df]">
            {faceProfile.face_shape} Fit Active
          </span>
        )}
      </div>

      <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {messages.length === 0 && (
          <div className="space-y-5">
            <div>
              <p className="text-xs font-medium text-slate-500">Welcome back</p>
              <h3 className="mt-0.5 text-2xl font-extrabold leading-tight tracking-tight text-[#191726]">
                Good Morning, How can I help you find frames?
              </h3>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="glass-tile flex flex-col justify-between rounded-[24px] p-4">
                <div>
                  <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#f1ecff] text-[#7c62e8]">
                    <MessageSquareText className="h-5 w-5" />
                  </div>
                  <h4 className="mt-3 text-sm font-bold text-[#191726]">
                    Talk to AI Eyewear Stylist
                  </h4>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                    Describe budget, power, screen time, or style in one line.
                  </p>
                </div>
                <button
                  onClick={() => inputRef.current?.focus()}
                  className="violet-pill mt-4 w-full rounded-full py-2.5 text-xs font-bold text-white transition active:scale-[0.98]"
                >
                  Start Shopping
                </button>
              </div>

              <div className="grid grid-rows-2 gap-3">
                <button
                  onClick={onOpenVoice}
                  className="glass-tile group flex flex-col justify-between rounded-[24px] p-4 text-left transition hover:-translate-y-0.5"
                >
                  <div className="flex items-center gap-2">
                    <div className="flex h-9 w-9 items-center justify-center rounded-2xl bg-[#f1ecff] text-[#7c62e8]">
                      <Mic className="h-4 w-4" />
                    </div>
                    <span className="text-sm font-bold text-[#191726]">Voice</span>
                  </div>
                  <div className="mt-2 flex items-end justify-between gap-2">
                    <span className="text-[11px] leading-snug text-slate-500">
                      Voice-to-cart shopping orb
                    </span>
                    <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-[#7c62e8]" />
                  </div>
                </button>

                <button
                  onClick={onOpenFaceScan}
                  className="glass-tile group flex flex-col justify-between rounded-[24px] p-4 text-left transition hover:-translate-y-0.5"
                >
                  <div className="flex items-center gap-2">
                    <div className="flex h-9 w-9 items-center justify-center rounded-2xl bg-[#f1ecff] text-[#7c62e8]">
                      <Camera className="h-4 w-4" />
                    </div>
                    <span className="text-sm font-bold text-[#191726]">Selfie Fit</span>
                  </div>
                  <div className="mt-2 flex items-end justify-between gap-2">
                    <span className="text-[11px] leading-snug text-slate-500">
                      Face structure + 2D Try-On
                    </span>
                    <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-[#7c62e8]" />
                  </div>
                </button>
              </div>
            </div>

            <div>
              <div className="mb-2.5 flex items-center justify-between">
                <h4 className="text-sm font-bold text-[#191726]">Topics</h4>
                <span className="text-[11px] font-medium text-slate-400">
                  1-Click Verified Flows
                </span>
              </div>
              <div className="scrollbar-thin flex gap-2 overflow-x-auto pb-1">
                {TOPICS.map((topic) => {
                  const active = activeTopic === topic;
                  return (
                    <button
                      key={topic}
                      onClick={() => setActiveTopic(topic)}
                      className={`shrink-0 rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                        active
                          ? "violet-pill text-white"
                          : "bg-white/85 text-slate-600 hover:bg-white"
                      }`}
                    >
                      {topic}
                    </button>
                  );
                })}
              </div>

              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                {filteredCards.map((card) => (
                  <div
                    key={card.title}
                    className="glass-tile flex flex-col justify-between rounded-[22px] p-4"
                  >
                    <div>
                      <h5 className="text-[13px] font-bold text-[#191726]">{card.title}</h5>
                      <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                        {card.subtitle}
                      </p>
                    </div>
                    <button
                      onClick={() => onSend(card.prompt, false)}
                      disabled={isLoading}
                      className="mt-3 w-full rounded-full bg-[#f1eef9] py-2 text-xs font-semibold text-[#3f375c] transition hover:bg-[#e7e0ff] hover:text-[#6d52df]"
                    >
                      Discover
                    </button>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div
            key={m.id}
            className={`flex items-start gap-2.5 ${
              m.role === "user" ? "justify-end" : "justify-start"
            }`}
          >
            {m.role === "assistant" && (
              <div className="violet-pill mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-white">
                <Sparkles className="h-4 w-4" />
              </div>
            )}

            <div
              className={`${
                m.role === "user"
                  ? "flex max-w-[86%] flex-col items-end"
                  : "w-full max-w-[92%]"
              }`}
            >
              {m.role === "user" ? (
                <div className="rounded-[24px] bg-white/95 px-4 py-3 text-[#191726] shadow-sm ring-1 ring-white">
                  <p className="text-[13.5px] font-medium leading-relaxed">{m.content}</p>
                </div>
              ) : (
                <AssistantVisualCard
                  message={m}
                  cartQtyByProductId={cartQtyByProductId}
                  addingProductId={addingProductId}
                  onAddToCart={onAddToCart}
                  onTryOn={onTryOn}
                  onSend={onSend}
                  isLoading={isLoading}
                />
              )}

              {m.role === "user" && m.viaVoice && (
                <VoiceWaveformPill durationSec={Math.min(18, Math.round(m.content.length / 10))} />
              )}
            </div>
          </div>
        ))}

        {isLoading && (
          <div className="flex items-start gap-2.5">
            <div className="violet-pill flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-white">
              <Sparkles className="h-4 w-4 animate-pulse" />
            </div>
            <div className="w-full max-w-[85%] rounded-[24px] bg-white/90 p-4 shadow-sm">
              <div className="flex items-center gap-2 text-xs font-bold text-[#6d52df]">
                <span className="inline-block h-2 w-2 animate-ping rounded-full bg-[#7c62e8]" />
                {liveStatus || "Planning catalog search & verifying cart..."}
              </div>
              {liveTrace.length > 0 && (
                <div className="mt-2 space-y-1">
                  {liveTrace.map((s, i) => (
                    <div key={i} className="text-[11px] text-slate-600">
                      • <span className="font-semibold">{s.title}:</span> {s.detail}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Persistent Add-to-Cart Quick Bar right under the chat (click or Ctrl+Enter) */}
      {quickAddTarget && (
        <div className="mx-3.5 mb-1 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#dfd7ff] bg-white/90 px-3.5 py-2 shadow-xs">
          <div className="flex min-w-0 items-center gap-2.5">
            <img
              src={quickAddTarget.image_url}
              alt={quickAddTarget.product_name}
              className="h-9 w-12 shrink-0 rounded-lg bg-white object-contain p-0.5 ring-1 ring-slate-100"
            />
            <div className="min-w-0">
              <p className="truncate text-xs font-bold text-[#191726]">
                {quickAddTarget.brand_name} · {quickAddTarget.frame_shape} ({quickAddTarget.normalized_color})
              </p>
              <p className="text-[11px] text-slate-500">
                ₹{quickAddTarget.lenskart_price.toLocaleString("en-IN")} · Press{" "}
                <kbd className="rounded bg-[#f1ecff] px-1.5 py-0.5 font-mono text-[10px] font-bold text-[#6d52df]">
                  Ctrl+Enter
                </kbd>{" "}
                to add instantly
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={addingProductId === quickAddTarget.product_id}
            onClick={() => onAddToCart(quickAddTarget)}
            className="violet-pill inline-flex shrink-0 items-center gap-1.5 rounded-full px-4 py-2 text-xs font-bold text-white transition active:scale-95 disabled:opacity-50"
          >
            <ShoppingCart className="h-3.5 w-3.5" />
            {addingProductId === quickAddTarget.product_id
              ? "Adding..."
              : cartQtyByProductId.has(quickAddTarget.product_id)
                ? "Add Another to Cart"
                : "Add to Cart"}
            <span className="ml-1 hidden rounded-full bg-white/20 px-1.5 py-0.5 font-mono text-[10px] sm:inline">
              Ctrl+↵
            </span>
          </button>
        </div>
      )}

      <form onSubmit={handleSubmit} className="p-3.5 pt-2">
        <div className="flex items-center gap-2">
          <div className="flex flex-1 items-center gap-2 rounded-full bg-white px-3 py-2 shadow-md ring-1 ring-white">
            <button
              type="button"
              onClick={onOpenFaceScan}
              title="Scan Selfie for Face Fit"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#f4f1fc] text-[#5e4d94] transition hover:bg-[#e9e2ff]"
            >
              <Plus className="h-4 w-4" />
            </button>
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Type a message or eyewear request..."
              disabled={isLoading}
              className="flex-1 bg-transparent text-sm text-[#191726] placeholder:text-slate-400 focus:outline-none"
            />
            {input.trim() && (
              <button
                type="submit"
                disabled={isLoading}
                className="violet-pill flex h-8 items-center gap-1 rounded-full px-3.5 text-xs font-bold text-white"
              >
                <Send className="h-3.5 w-3.5" />
                Send
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={onOpenVoice}
            title="Voice Shopping"
            className="violet-pill flex h-12 w-12 shrink-0 items-center justify-center rounded-full text-white transition active:scale-95"
          >
            <Mic className="h-5 w-5" />
          </button>
        </div>
      </form>
    </section>
  );
}
