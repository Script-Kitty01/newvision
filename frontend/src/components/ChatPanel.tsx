import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Brain,
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  FileText,
  Info,
  Mic,
  Play,
  Plus,
  Send,
  ShoppingCart,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import type {
  ChatMessage,
  EyewearProduct,
  FaceFitProfile,
  PrescriptionProfile,
  ShoppingMode,
  TraceStep,
  VerifiedCart,
} from "../types";
import { getFrameStats } from "../utils/frameStats";
import { useIsMobileOrTablet } from "../utils/useMobileTablet";
import { FrameFullStatsPanel, FrameHoverStatsCard } from "./FrameStatsOverlay";
import {
  ThinkingStepsDrawer,
  ThinkingStepsPanel,
  type TracedTurn,
} from "./ThinkingStepsBar";

interface ChatPanelProps {
  mode: ShoppingMode;
  messages: ChatMessage[];
  cart: VerifiedCart | null;
  isLoading: boolean;
  addingProductId: string | null;
  quickAddTarget: EyewearProduct | null;
  liveStatus: string;
  liveTrace: TraceStep[];
  faceProfile: FaceFitProfile | null;
  prescription?: PrescriptionProfile | null;
  onSend: (text: string, viaVoice?: boolean) => void;
  onAddToCart: (product: EyewearProduct) => void;
  onRemoveFromCart: (product: EyewearProduct) => void;
  onTryOn: (product: EyewearProduct, candidates?: EyewearProduct[]) => void;
  onOpenFaceScan: () => void;
  onOpenRxModal?: () => void;
  onOpenVoice: () => void;
}

const EYEWEAR_TOPICS = [
  "All",
  "Coding & Blu",
  "Rx & Lenses",
  "Driving Sun",
  "Specialty",
  "Face-Fit",
] as const;

const KIDS_TOPICS = [
  "All",
  "Age 2–5",
  "Age 5–8",
  "Age 8–12",
  "Kids Sun",
] as const;

const CONTACT_TOPICS = [
  "All",
  "Everyday Clear",
  "Astigmatism",
  "Colored",
  "Multifocal",
] as const;

const EYEWEAR_DISCOVER_CARDS = [
  {
    topic: "Coding & Blu",
    title: "2-Pair Coding + Driving Bundle",
    subtitle: "Black half-rim Blu glasses + polarized driving sunglasses under ₹5,000",
    prompt:
      "I need lightweight black half-rim eyeglasses with blue-cut lenses for 10 hours of coding, plus polarized driving sunglasses — total cart under ₹5,000.",
  },
  {
    topic: "Rx & Lenses",
    title: "High Power (-5.25D) Lens & Rim Fit",
    subtitle: "Blocks unsafe Rimless + pairs 1.67 high-index thin lenses under ₹3,500",
    prompt:
      "My power is -5.25 in both eyes. Build a verified cart with a sturdy lightweight frame under ₹3,500 including high-index lenses.",
  },
  {
    topic: "Driving Sun",
    title: "Rx + Sun: Clip-On vs Photochromic vs 2-Pair",
    subtitle: "Compare all 3 real catalog strategies with landed prices",
    prompt:
      "I have a -3.50 prescription and want sun protection for driving. Compare a Clip-On Switch frame, Photochromic lenses, and a 2-pair bundle with exact prices.",
  },
  {
    topic: "Specialty",
    title: "Swim / Industrial Safety Guardrail",
    subtitle: "See honest optical guardrails for swim goggles or ANSI Z87.1 safety eyewear",
    prompt:
      "Do you have prescription swimming goggles or ANSI Z87.1 industrial safety goggles?",
  },
  {
    topic: "Face-Fit",
    title: "Match My Face Shape & Tone",
    subtitle: "Cohort-verified everyday eyeglasses tailored to my face structure",
    prompt:
      "Pick the best everyday eyeglasses that match my face shape and skin tone, lightweight and under ₹2,500 with blue-cut lenses.",
  },
];

const KIDS_DISCOVER_CARDS = [
  {
    topic: "Age 2–5",
    title: "Toddlers (Age 2–5 Yrs) Flexible Frames",
    subtitle: "Live Hooper TR-Flex pediatric frames with shatterproof Polycarbonate lenses",
    prompt:
      "Show me flexible Hooper eyeglasses for a 4-year-old child (2-5 yrs) with shatterproof Polycarbonate lenses under ₹1,500.",
  },
  {
    topic: "Age 5–8",
    title: "Kids (Age 5–8 Yrs) School + Screen Blu",
    subtitle: "Live lightweight kids frames with blue-cut + impact-resistant lenses",
    prompt:
      "Find lightweight flexible eyeglasses for my 6-year-old (5-8 yrs) for school and tablet reading with blue-cut Polycarbonate lenses.",
  },
  {
    topic: "Age 8–12",
    title: "Tweens (Age 8–12 Yrs) Durable Frames",
    subtitle: "Live Hooper 8-12 yrs frames built for active play & sports",
    prompt:
      "Recommend sturdy active eyeglasses for a 10-year-old (8-12 yrs) under ₹1,800 including Polycarbonate lenses.",
  },
  {
    topic: "Kids Sun",
    title: "Kids UV400 Sunglasses",
    subtitle: "Live Hooper kids sunglasses for outdoor & beach sun protection",
    prompt:
      "Find live Lenskart kids UV400 sunglasses for outdoor play under ₹1,200.",
  },
];

const CONTACT_DISCOVER_CARDS = [
  {
    topic: "Everyday Clear",
    title: "Everyday Clear Contact Lenses",
    subtitle: "Live Aqualens & Bausch & Lomb breathable clear lenses under ₹1,000",
    prompt:
      "Recommend comfortable, breathable clear spherical contact lenses for all-day wear under ₹1,000.",
  },
  {
    topic: "Astigmatism",
    title: "Toric Lenses for Astigmatism (CYL)",
    subtitle: "Live Aqualens & Acuvue Toric cylindrical lenses for sharp axis stability",
    prompt:
      "I have astigmatism (CYL -1.25D). Find the best live Toric contact lenses for all-day clarity.",
  },
  {
    topic: "Colored",
    title: "Colored Contact Lenses (Power / Zero)",
    subtitle: "Live Aquacolor tinted lenses in Hazel, Brown, Blue, or Green",
    prompt:
      "Show me natural-looking colored contact lenses in brown or hazel with power under ₹600.",
  },
  {
    topic: "Multifocal",
    title: "Multifocal Contacts (Distance + Reading)",
    subtitle: "Live presbyopia multifocal boxes for ADD prescriptions",
    prompt:
      "I need multifocal contact lenses for distance and reading (ADD +2.00).",
  },
];

const TILE_TAG_LABEL: Record<string, string> = {
  clip_on_switch: "Clip-On",
  computer_blu: "Blu",
  sports_active: "Sports",
  high_rx_friendly: "High-Rx",
  progressive_friendly: "Progressive",
  polarized_sun: "Polarized",
  kids_pediatric: "Kids",
  contact_daily: "Daily",
  contact_monthly: "Monthly",
  contact_toric: "Toric",
  contact_multifocal: "Multifocal",
  contact_colored: "Colored",
  swimming_goggles: "Swim",
  safety_goggles: "Safety",
  reading_prefitted: "Readers",
  power_sunglasses: "Power Sun",
  non_power_plano: "Non-Rx",
};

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

function AssistantVisualCard({
  message,
  cartQtyByProductId,
  addingProductId,
  onAddToCart,
  onRemoveFromCart,
  onTryOn,
  onSend,
  isLoading,
  isViewingSteps,
  onInspectSteps,
}: {
  message: ChatMessage;
  cartQtyByProductId: Map<string, number>;
  addingProductId: string | null;
  onAddToCart: (product: EyewearProduct) => void;
  onRemoveFromCart: (product: EyewearProduct) => void;
  onTryOn: (product: EyewearProduct, candidates?: EyewearProduct[]) => void;
  onSend: (text: string, viaVoice?: boolean) => void;
  isLoading: boolean;
  isViewingSteps: boolean;
  onInspectSteps: (messageId: string) => void;
}) {
  const candidates = message.candidates || [];
  const isTouch = useIsMobileOrTablet();
  const [tab, setTab] = useState<"all" | "value" | "cart">("all");
  const [selectedId, setSelectedId] = useState<string>(
    candidates[0]?.product_id || ""
  );
  const [hoveredTile, setHoveredTile] = useState<{
    product: EyewearProduct;
    rect: DOMRect;
  } | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const fullStatsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (isTouch && hoveredTile) setHoveredTile(null);
  }, [isTouch, hoveredTile]);

  // Clear floating hover card on scroll/resize so it never gets orphaned
  useEffect(() => {
    if (!hoveredTile) return;
    const clearHover = () => setHoveredTile(null);
    window.addEventListener("scroll", clearHover, true);
    window.addEventListener("resize", clearHover);
    return () => {
      window.removeEventListener("scroll", clearHover, true);
      window.removeEventListener("resize", clearHover);
    };
  }, [hoveredTile]);

  // Press Enter while hovering a glass tile to expand/collapse full specs below the glasses; Esc to close
  useEffect(() => {
    if (!hoveredTile && !expandedId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      if (e.key === "Escape" && expandedId) {
        e.preventDefault();
        setExpandedId(null);
        return;
      }
      if (
        e.key === "Enter" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        !e.shiftKey &&
        hoveredTile
      ) {
        const activeEl = document.activeElement;
        if (
          activeEl instanceof HTMLSelectElement ||
          ((activeEl instanceof HTMLInputElement || activeEl instanceof HTMLTextAreaElement) &&
            activeEl.value.trim().length > 0)
        ) {
          return;
        }
        e.preventDefault();
        const targetId = hoveredTile.product.product_id;
        setSelectedId(targetId);
        setExpandedId((cur) => (cur === targetId ? null : targetId));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [hoveredTile, expandedId]);

  useEffect(() => {
    if (expandedId) {
      fullStatsRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [expandedId]);

  // Build concise 1-line headline for product grid header, and full cleaned lines for plain text replies
  const cleanLines = message.content
    .split("\n")
    .map((l) => l.trim())
    .filter(
      (l) =>
        l &&
        !l.startsWith("|") &&
        !l.startsWith("---") &&
        !/^#{1,3}\s+/.test(l)
    )
    .map((l) => l.replace(/\*\*/g, "").replace(/^[-•>]\s*/, ""));

  const cleanSummary = cleanLines.slice(0, 1).join(" ");

  const traceSteps = message.trace || [];

  // Plain bubble when no product candidates were returned — preserve all lines so explanations never truncate
  if (candidates.length === 0) {
    return (
      <div className="overflow-hidden rounded-[24px] bg-white/95 text-[#191726] shadow-sm ring-1 ring-white">
        <ThinkingStepsPanel
          steps={traceSteps}
          latencyMs={message.latencyMs}
          groundingVerified={message.groundingVerified}
          modelUsed={message.modelUsed}
          variant="light"
        />
        <div className="space-y-1.5 px-4 py-3">
          {cleanLines.length > 0 ? (
            cleanLines.map((line, idx) => (
              <p
                key={idx}
                className="text-[13.5px] leading-relaxed text-[#2a273b]"
              >
                {line}
              </p>
            ))
          ) : (
            <p className="text-[13.5px] leading-relaxed text-[#2a273b]">
              Let me know your preferred style, shape, or budget and I&apos;ll find matching frames.
            </p>
          )}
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
        </div>
      </div>
    );
  }

  const displayed =
    tab === "cart"
      ? candidates.filter((c) => (cartQtyByProductId.get(c.product_id) || 0) > 0)
      : tab === "value"
        ? [...candidates].sort((a, b) => a.lenskart_price - b.lenskart_price)
        : candidates;

  const gridItems =
    tab === "cart" ? displayed.slice(0, 9) : (displayed.length > 0 ? displayed : candidates).slice(0, 9);
  const similarCountInGrid = gridItems.filter((item) => item.is_similar_option).length;
  const exactCountInGrid = gridItems.length - similarCountInGrid;
  const activeItem =
    candidates.find((c) => c.product_id === selectedId) || gridItems[0] || candidates[0];
  const activeQty = activeItem
    ? cartQtyByProductId.get(activeItem.product_id) || 0
    : 0;
  const activeStats = activeItem ? getFrameStats(activeItem) : null;
  const expandedItem = expandedId
    ? candidates.find((c) => c.product_id === expandedId) || null
    : null;

  return (
    <div className="twilight-grid-card w-full overflow-hidden rounded-[28px] text-white">
      <ThinkingStepsPanel
        steps={traceSteps}
        latencyMs={message.latencyMs}
        groundingVerified={message.groundingVerified}
        modelUsed={message.modelUsed}
        variant="dark"
      />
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

        {similarCountInGrid > 0 && (
          <p className="mt-1.5 text-center text-[10.5px] font-medium text-amber-200/90">
            {exactCountInGrid > 0
              ? `${exactCountInGrid} exact ${exactCountInGrid === 1 ? "match" : "matches"} · ${similarCountInGrid} similar frame/price ${similarCountInGrid === 1 ? "option" : "options"} (Rx & lens rules kept)`
              : `${similarCountInGrid} closest frame/price ${similarCountInGrid === 1 ? "option" : "options"} (Rx & lens rules kept)`}
          </p>
        )}

        {/* 3-Column Frosted Tile Grid matching reference */}
        {gridItems.length === 0 ? (
          <div className="mt-3.5 rounded-2xl bg-white/8 px-4 py-6 text-center text-xs text-white/75">
            No frames from this set are in your cart right now.{" "}
            <button
              type="button"
              onClick={() => setTab("all")}
              className="ml-1 font-bold text-violet-200 underline underline-offset-2 hover:text-white"
            >
              Browse All Picks
            </button>
          </div>
        ) : (
          <div className="mt-3.5 grid grid-cols-2 gap-2.5 sm:grid-cols-3">
            {gridItems.map((item) => {
              const inCartQty = cartQtyByProductId.get(item.product_id) || 0;
              const isInCart = inCartQty > 0;
              const isExpanded = expandedId === item.product_id;
              const isBusy = addingProductId === item.product_id;
              return (
                <div
                  key={item.product_id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isInCart}
                  aria-busy={isBusy}
                  onMouseEnter={(e) => {
                    if (isTouch) return;
                    setHoveredTile({
                      product: item,
                      rect: e.currentTarget.getBoundingClientRect(),
                    });
                  }}
                  onMouseMove={(e) => {
                    if (isTouch) return;
                    if (hoveredTile?.product.product_id !== item.product_id) {
                      setHoveredTile({
                        product: item,
                        rect: e.currentTarget.getBoundingClientRect(),
                      });
                    }
                  }}
                  onMouseLeave={() => {
                    if (isTouch) return;
                    setHoveredTile((cur) =>
                      cur?.product.product_id === item.product_id ? null : cur
                    );
                  }}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.ctrlKey &&
                      !e.metaKey &&
                      !e.altKey &&
                      !e.shiftKey
                    ) {
                      e.preventDefault();
                      e.stopPropagation();
                      setSelectedId(item.product_id);
                      setExpandedId((cur) =>
                        cur === item.product_id ? null : item.product_id
                      );
                    } else if (e.key === " ") {
                      e.preventDefault();
                      if (isBusy) return;
                      setSelectedId(item.product_id);
                      if (isInCart) {
                        onRemoveFromCart(item);
                      } else {
                        onAddToCart(item);
                      }
                    }
                  }}
                  onClick={() => {
                    if (isBusy) return;
                    setSelectedId(item.product_id);
                    if (isInCart) {
                      onRemoveFromCart(item);
                    } else {
                      onAddToCart(item);
                    }
                  }}
                  className={`group relative flex flex-col items-center justify-between rounded-[20px] p-2.5 text-center transition duration-150 active:scale-[0.97] ${
                    isInCart
                      ? "twilight-tile-active text-white"
                      : item.is_similar_option
                        ? "twilight-tile text-white/90 ring-1 ring-amber-300/35"
                        : "twilight-tile text-white/90"
                  } ${
                    isExpanded
                      ? "ring-2 ring-white/90 ring-offset-1 ring-offset-[#2d254c]"
                      : ""
                  } ${isBusy ? "cursor-wait opacity-75" : "cursor-pointer"}`}
                >
                  {/* Top-left Similar Option indicator */}
                  {item.is_similar_option && (
                    <span
                      className="absolute top-2 left-2 rounded-full bg-amber-300/25 px-1.5 py-0.5 text-[8.5px] font-bold tracking-wide text-amber-100 ring-1 ring-amber-200/35"
                      title={item.similar_reason || "Similar frame/price option"}
                    >
                      Similar
                    </span>
                  )}

                  {/* Top-right Star / In-Cart Check indicator */}
                  <span
                    className={`absolute top-2 right-2 flex h-5 w-5 items-center justify-center rounded-full transition ${
                      isInCart
                        ? "bg-white text-[#5d42c7] group-hover:bg-rose-50 group-hover:text-rose-600"
                        : "text-white/70 group-hover:text-white"
                    }`}
                    title={
                      isInCart
                        ? `In cart (${inCartQty}) — click to unselect`
                        : "Click to select & add to cart"
                    }
                  >
                    {isInCart ? (
                      <>
                        <Check className="h-3 w-3 stroke-[3] group-hover:hidden" />
                        <X className="hidden h-3 w-3 stroke-[3] group-hover:block" />
                      </>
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
                      {item.classification === "contact_lens"
                        ? `${item.cl_pack_size || item.frame_size || "Box"} · ${item.cl_disposability?.replace(" Disposable", "") || item.frame_type}`
                        : item.age_group
                          ? `${item.age_group} · ${item.frame_shape}`
                          : `${item.frame_shape} · ${item.normalized_color}`}
                    </p>
                    <div className="mt-1 flex items-center justify-center gap-1">
                      <span className="rounded-full bg-black/20 px-2 py-0.5 text-[10px] font-extrabold">
                        ₹{item.lenskart_price.toLocaleString("en-IN")}
                      </span>
                      {item.specialty_tags &&
                        item.specialty_tags.find((t) => TILE_TAG_LABEL[t]) && (
                          <span className="rounded-full bg-emerald-400/25 px-1.5 py-0.5 text-[9px] font-bold text-emerald-100">
                            {TILE_TAG_LABEL[item.specialty_tags.find((t) => TILE_TAG_LABEL[t])!]}
                          </span>
                        )}
                      {isInCart && (
                        <span className="rounded-full bg-white/25 px-1.5 py-0.5 text-[9px] font-bold">
                          ×{inCartQty}
                        </span>
                      )}
                    </div>
                    {item.is_similar_option && item.similar_reason && (
                      <p
                        className="mt-1 truncate text-[9px] font-semibold text-amber-200/95"
                        title={item.similar_reason}
                      >
                        {item.similar_reason}
                      </p>
                    )}
                  </div>

                  {/* Phone & iPad 1-tap Specs button (replaces hover+Enter on touch/compact screens) */}
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedId(item.product_id);
                      setExpandedId((cur) =>
                        cur === item.product_id ? null : item.product_id
                      );
                    }}
                    className={`mt-2 hidden w-full items-center justify-center gap-1 rounded-full py-1.5 text-[10.5px] font-bold transition active:scale-95 mobile-tablet:inline-flex ${
                      isExpanded
                        ? "bg-white text-[#3c287a] shadow-xs"
                        : "bg-white/18 text-white hover:bg-white/28"
                    }`}
                  >
                    <Info className="h-3 w-3" />
                    <span>{isExpanded ? "Hide Specs" : "Specs"}</span>
                  </button>

                  {/* Subtle 3-dot indicator at bottom of tile (desktop only) */}
                  <div className="mt-1.5 flex items-center justify-center gap-1 opacity-75 mobile-tablet:hidden">
                    <span className="h-1 w-1 rounded-full bg-white" />
                    <span className="h-1 w-1 rounded-full bg-white/70" />
                    <span className="h-1 w-1 rounded-full bg-white/45" />
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Compact Hover Mini-Stats Floating Window (desktop hover only — disabled on touch devices) */}
        {!isTouch && hoveredTile && (
          <FrameHoverStatsCard
            product={hoveredTile.product}
            anchorRect={hoveredTile.rect}
            inCartQty={cartQtyByProductId.get(hoveredTile.product.product_id) || 0}
            isExpanded={expandedId === hoveredTile.product.product_id}
          />
        )}

        {/* Full Expanded Stats Drawer directly below the glasses (opened by pressing Enter on desktop or tapping Specs on phone/iPad) */}
        {expandedItem && (
          <div ref={fullStatsRef}>
            <FrameFullStatsPanel
              key={expandedItem.product_id}
              product={expandedItem}
              inCartQty={cartQtyByProductId.get(expandedItem.product_id) || 0}
              isBusy={addingProductId === expandedItem.product_id}
              onAddToCart={onAddToCart}
              onRemoveFromCart={onRemoveFromCart}
              onTryOn={(p) => onTryOn(p, candidates)}
              onClose={() => setExpandedId(null)}
            />
          </div>
        )}

        {!expandedItem && gridItems.length > 0 && (
          <>
            <p className="mt-2.5 text-center text-[10px] text-white/60 mobile-tablet:hidden">
              Hover a frame for quick stats · Press{" "}
              <kbd className="rounded bg-white/12 px-1 py-0.5 font-mono text-[9px] font-bold text-white/90">
                Enter
              </kbd>{" "}
              for full specs below · Click to select or unselect
            </p>
            <p className="mt-2.5 hidden text-center text-[10.5px] text-white/70 mobile-tablet:block">
              Tap <strong className="font-bold text-white/95">Specs</strong> on any frame for full details &amp; zoom · Tap a frame to add or remove
            </p>
          </>
        )}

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
      </div>

      {/* Bottom Lavender Dock Bar matching reference bottom player bar */}
      {activeItem && (
        <div className="flex flex-col gap-2 bg-gradient-to-r from-[#9d83dc] to-[#876cc9] px-3.5 py-2.5 sm:px-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-extrabold text-white">
              {activeItem.classification === "contact_lens"
                ? `${activeItem.brand_name} · ${activeItem.cl_power_type || activeItem.frame_shape}`
                : `${activeItem.brand_family} · ${activeItem.frame_shape} (${activeItem.frame_type})`}
            </p>
            <p className="truncate text-[10px] text-white/85">
              {activeItem.classification === "contact_lens"
                ? `₹${activeItem.lenskart_price.toLocaleString("en-IN")} · ${activeItem.cl_pack_size || "Box"} · ${activeItem.cl_disposability || "Disposable"}${activeItem.cl_usage_hours ? ` · ${activeItem.cl_usage_hours}` : ""}`
                : `₹${activeItem.lenskart_price.toLocaleString("en-IN")} · ${activeItem.frame_material} · ${activeItem.age_group || activeItem.frame_size || "Standard"}${activeStats ? ` · ${activeStats.estimatedWeightG}gm (approx)` : ""}`}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 lg:shrink-0 lg:flex-nowrap">
            {traceSteps.length > 0 && (
              <button
                type="button"
                onClick={() => onInspectSteps(message.id)}
                aria-pressed={isViewingSteps}
                title="View the agent's thinking steps for this response"
                className={`inline-flex h-9 items-center gap-1 rounded-full px-2.5 text-[10.5px] font-bold transition active:scale-95 lg:h-8 touch-device:h-9 ${
                  isViewingSteps
                    ? "bg-white text-[#3c287a] shadow-xs"
                    : "bg-white/20 text-white hover:bg-white/30"
                }`}
              >
                <Brain className="h-3.5 w-3.5" />
                <span className="hidden sm:inline mobile-tablet:inline">Steps</span>
                <span
                  className={`rounded-full px-1.5 py-0.25 text-[9.5px] font-extrabold ${
                    isViewingSteps
                      ? "bg-[#efeaff] text-[#4c34a6]"
                      : "bg-white/20 text-white"
                  }`}
                >
                  {traceSteps.length}
                </span>
              </button>
            )}
            <button
              type="button"
              onClick={() =>
                setExpandedId((cur) =>
                  cur === activeItem.product_id ? null : activeItem.product_id
                )
              }
              title="Toggle full specifications (Enter)"
              className={`inline-flex h-9 items-center gap-1 rounded-full px-2.5 text-[10.5px] font-bold transition lg:h-8 touch-device:h-9 ${
                expandedId === activeItem.product_id
                  ? "bg-white text-[#3c287a]"
                  : "bg-white/20 text-white hover:bg-white/30"
              }`}
            >
              <Info className="h-3.5 w-3.5" />
              <span className="hidden sm:inline mobile-tablet:inline">Specs</span>
            </button>
            {activeItem.classification !== "contact_lens" && (
              <button
                type="button"
                onClick={() => onTryOn(activeItem, candidates)}
                title="Open camera & try this frame on your face"
                className="inline-flex h-9 items-center gap-1.5 rounded-full bg-[#191726]/80 px-3 text-[10.5px] font-bold text-white shadow-xs transition hover:bg-[#191726] active:scale-95 lg:h-8 touch-device:h-9"
              >
                <Camera className="h-3.5 w-3.5 text-[#c8b6ff]" />
                <span className="sm:hidden">Try On</span>
                <span className="hidden sm:inline">Try on Yourself</span>
              </button>
            )}
            {activeQty > 0 && (
              <button
                type="button"
                disabled={addingProductId === activeItem.product_id}
                onClick={() => onRemoveFromCart(activeItem)}
                title="Remove from cart"
                className="flex h-9 w-9 items-center justify-center rounded-full bg-white/20 text-white transition hover:bg-rose-500/80 disabled:opacity-50 lg:h-8 lg:w-8 touch-device:h-9 touch-device:w-9"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              disabled={addingProductId === activeItem.product_id}
              onClick={() => onAddToCart(activeItem)}
              className="ml-auto inline-flex h-9 items-center gap-1.5 rounded-full bg-white px-3.5 py-1.5 text-[11px] font-extrabold text-[#3c287a] shadow-sm transition hover:bg-[#f6f3ff] active:scale-95 disabled:opacity-50 lg:ml-0 lg:h-auto touch-device:h-9"
            >
              <ShoppingCart className="h-3.5 w-3.5" />
              {addingProductId === activeItem.product_id
                ? "Updating..."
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
  mode,
  messages,
  cart,
  isLoading,
  addingProductId,
  quickAddTarget,
  liveStatus,
  liveTrace,
  faceProfile,
  prescription,
  onSend,
  onAddToCart,
  onRemoveFromCart,
  onTryOn,
  onOpenFaceScan,
  onOpenRxModal,
  onOpenVoice,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [activeTopic, setActiveTopic] = useState<string>("All");
  const [showThinkingDrawer, setShowThinkingDrawer] = useState(false);
  const [selectedTraceTurnId, setSelectedTraceTurnId] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const isContactMode = mode === "contact_lenses";
  const isKidsMode = mode === "kids";

  useEffect(() => {
    setActiveTopic("All");
    setSelectedTraceTurnId(null);
  }, [mode]);

  // Build ordered list of completed assistant turns that have thinking steps
  const tracedTurns: TracedTurn[] = [];
  let lastUserPrompt = "";
  for (const msg of messages) {
    if (msg.role === "user") {
      lastUserPrompt = msg.content;
    } else if (msg.role === "assistant" && msg.trace && msg.trace.length > 0) {
      tracedTurns.push({
        id: msg.id,
        turnNumber: tracedTurns.length + 1,
        prompt: lastUserPrompt,
        steps: msg.trace,
        latencyMs: msg.latencyMs,
        groundingVerified: msg.groundingVerified,
        modelUsed: msg.modelUsed,
        modelRoutingReason: msg.modelRoutingReason,
        totalCostInr: msg.totalCostInr,
        totalInputTokens: msg.totalInputTokens,
        totalOutputTokens: msg.totalOutputTokens,
        guardVerdict: msg.guardVerdict,
        hitlRequired: msg.hitlRequired,
        hitlReason: msg.hitlReason,
      });
    }
  }
  const latestTurn = tracedTurns.length > 0 ? tracedTurns[tracedTurns.length - 1] : null;
  const latestTraceCount = latestTurn?.steps.length ?? 0;

  // When a new turn starts or completes, snap selection to latest/live so steps stay visible
  useEffect(() => {
    if (isLoading) {
      setSelectedTraceTurnId("__live__");
    } else if (latestTurn) {
      setSelectedTraceTurnId(latestTurn.id);
    }
  }, [isLoading, latestTurn?.id]);

  const handleToggleThinkingDrawer = () => {
    setShowThinkingDrawer((prev) => {
      const next = !prev;
      if (next) {
        setSelectedTraceTurnId(isLoading ? "__live__" : latestTurn?.id ?? null);
      }
      return next;
    });
  };

  const handleInspectMessageSteps = (messageId: string) => {
    if (showThinkingDrawer && selectedTraceTurnId === messageId) {
      setShowThinkingDrawer(false);
    } else {
      setSelectedTraceTurnId(messageId);
      setShowThinkingDrawer(true);
    }
  };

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

  const topics: readonly string[] = isContactMode
    ? CONTACT_TOPICS
    : isKidsMode
      ? KIDS_TOPICS
      : EYEWEAR_TOPICS;
  const discoverCards = isContactMode
    ? CONTACT_DISCOVER_CARDS
    : isKidsMode
      ? KIDS_DISCOVER_CARDS
      : EYEWEAR_DISCOVER_CARDS;

  const filteredCards =
    activeTopic === "All"
      ? discoverCards
      : discoverCards.filter((c) => c.topic === activeTopic);

  return (
    <section className="glass-card flex h-full min-h-0 flex-col overflow-hidden rounded-[22px] sm:rounded-[26px] lg:h-[calc(100vh-84px)] lg:rounded-[30px] touch-device:lg:h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/70 px-3.5 py-2.5 sm:px-5 sm:py-3.5">
        <div className="flex items-center gap-2.5">
          <div className="violet-pill flex h-8 w-8 items-center justify-center rounded-full text-white">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-[#191726]">
              {isContactMode
                ? "Contact Lenses Chat (Rx Only)"
                : isKidsMode
                  ? "Lenskart Kids Chat (Live)"
                  : "Smart Eyewear Chat"}
            </h2>
            <p className="hidden text-[11px] text-slate-500 sm:block">
              {isContactMode
                ? "Rx + Chat → Live Lenskart Scrape → Verified Box Cart (No Face Photo)"
                : isKidsMode
                  ? "Age Band + Rx → Live Hooper Kids Scrape → Polycarbonate Cart"
                  : "One request → Hybrid Search → Verified Cart"}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={handleToggleThinkingDrawer}
            aria-expanded={showThinkingDrawer}
            title="Open or close the Agent Thinking Steps panel"
            className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[11px] font-bold shadow-xs transition active:scale-95 ${
              showThinkingDrawer
                ? "violet-pill text-white"
                : "bg-white text-[#463196] ring-1 ring-[#cfc3ff] hover:bg-[#f1ecff] hover:text-[#2e1e70]"
            }`}
          >
            <Brain className={`h-3.5 w-3.5 ${isLoading ? "animate-pulse" : ""}`} />
            <span>Thinking Steps</span>
            {isLoading ? (
              <span
                className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[9.5px] font-extrabold ${
                  showThinkingDrawer
                    ? "bg-white/25 text-white"
                    : "bg-[#efeaff] text-[#4c34a6]"
                }`}
              >
                <span className="h-1.5 w-1.5 animate-ping rounded-full bg-current" />
                {liveTrace.length}
              </span>
            ) : latestTraceCount > 0 ? (
              <span
                className={`rounded-full px-1.5 py-0.5 text-[9.5px] font-extrabold ${
                  showThinkingDrawer
                    ? "bg-white/25 text-white"
                    : "bg-[#efeaff] text-[#5e42cf]"
                }`}
              >
                {latestTraceCount}
              </span>
            ) : null}
            {showThinkingDrawer ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>
          {prescription && (
            <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200/80">
              Rx Active
            </span>
          )}
          {!isContactMode && faceProfile && (
            <span className="rounded-full bg-[#efeaff] px-2.5 py-1 text-[11px] font-semibold text-[#6d52df]">
              {faceProfile.face_shape} Fit Active
            </span>
          )}
          {isContactMode && (
            <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 ring-1 ring-emerald-200/70">
              No Face Photo Needed
            </span>
          )}
        </div>
      </div>

      {showThinkingDrawer && (
        <ThinkingStepsDrawer
          turns={tracedTurns}
          selectedTurnId={selectedTraceTurnId}
          onSelectTurn={setSelectedTraceTurnId}
          isLive={isLoading}
          liveTrace={liveTrace}
          liveStatus={liveStatus}
          onClose={() => setShowThinkingDrawer(false)}
        />
      )}

      <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto px-3 py-3 sm:px-5 sm:py-4">
        {messages.length === 0 && (
          <div className="space-y-4 sm:space-y-5">
            <div>
              <p className="text-xs font-medium text-slate-500">
                {isContactMode
                  ? "Dedicated Contact Lenses Mode · Live Lenskart"
                  : isKidsMode
                    ? "Dedicated Kids Section · Live Hooper by Lenskart"
                    : "Welcome back"}
              </p>
              <h3 className="mt-0.5 text-xl font-extrabold leading-tight tracking-tight text-[#191726] sm:text-2xl">
                {isContactMode
                  ? "Find Contact Lenses strictly by Rx & Chat"
                  : isKidsMode
                    ? "Find flexible Kids Glasses by age & comfort"
                    : "Good Morning, How can I help you find frames?"}
              </h3>
            </div>

            {isContactMode ? (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {onOpenRxModal && (
                  <button
                    type="button"
                    onClick={onOpenRxModal}
                    className="glass-tile group flex flex-col justify-between rounded-[24px] p-4 text-left transition hover:-translate-y-0.5"
                  >
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600">
                        <FileText className="h-4.5 w-4.5" />
                      </div>
                      <span className="text-sm font-bold text-[#191726]">
                        {prescription ? "Edit Prescription (Rx)" : "Add / Scan Rx Power"}
                      </span>
                    </div>
                    <div className="mt-3 flex items-end justify-between gap-2">
                      <span className="text-[11px] leading-snug text-slate-500">
                        Auto-matches Spherical, Toric (CYL) &amp; Multifocal (ADD) boxes
                      </span>
                      <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-emerald-600" />
                    </div>
                  </button>
                )}

                <button
                  type="button"
                  onClick={onOpenVoice}
                  className="glass-tile group flex flex-col justify-between rounded-[24px] p-4 text-left transition hover:-translate-y-0.5"
                >
                  <div className="flex items-center gap-2.5">
                    <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#f1ecff] text-[#7c62e8]">
                      <Mic className="h-4.5 w-4.5" />
                    </div>
                    <span className="text-sm font-bold text-[#191726]">Voice Chat</span>
                  </div>
                  <div className="mt-3 flex items-end justify-between gap-2">
                    <span className="text-[11px] leading-snug text-slate-500">
                      Ask for clear, toric, multifocal, or colored lenses by voice
                    </span>
                    <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-[#7c62e8]" />
                  </div>
                </button>
              </div>
            ) : (
              <>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={onOpenVoice}
                    className="glass-tile group flex flex-col justify-between rounded-[24px] p-4 text-left transition hover:-translate-y-0.5"
                  >
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#f1ecff] text-[#7c62e8]">
                        <Mic className="h-4.5 w-4.5" />
                      </div>
                      <span className="text-sm font-bold text-[#191726]">Voice</span>
                    </div>
                    <div className="mt-3 flex items-end justify-between gap-2">
                      <span className="text-[11px] leading-snug text-slate-500">
                        Voice-to-cart shopping orb
                      </span>
                      <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-[#7c62e8]" />
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={onOpenFaceScan}
                    className="glass-tile group flex flex-col justify-between rounded-[24px] p-4 text-left transition hover:-translate-y-0.5"
                  >
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#f1ecff] text-[#7c62e8]">
                        <Camera className="h-4.5 w-4.5" />
                      </div>
                      <span className="text-sm font-bold text-[#191726]">Selfie Fit</span>
                    </div>
                    <div className="mt-3 flex items-end justify-between gap-2">
                      <span className="text-[11px] leading-snug text-slate-500">
                        Face structure + 2D Try-On
                      </span>
                      <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-[#7c62e8]" />
                    </div>
                  </button>
                </div>

                {onOpenRxModal && (
                  <button
                    onClick={onOpenRxModal}
                    className="glass-tile group flex w-full items-center justify-between rounded-[22px] px-4 py-3 text-left transition hover:-translate-y-0.5"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600">
                        <FileText className="h-4 w-4" />
                      </div>
                      <div>
                        <div className="text-xs font-bold text-[#191726]">
                          {isKidsMode
                            ? "Scan Child's Prescription or Enter Power"
                            : "Scan Eye Doctor Prescription or Enter Power"}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {isKidsMode
                            ? "Auto-pairs shatterproof Polycarbonate 1.59 lenses with live Hooper pediatric frames"
                            : "Auto-checks rim compatibility, edge thickness (1.56 → 1.74), PD decentration & progressives"}
                        </div>
                      </div>
                    </div>
                    <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-emerald-600" />
                  </button>
                )}
              </>
            )}

            <div>
              <div className="mb-2.5 flex items-center justify-between">
                <h4 className="text-sm font-bold text-[#191726]">Topics</h4>
                <span className="text-[11px] font-medium text-slate-400">
                  {isContactMode
                    ? "1-Click Live Contact Lenses"
                    : isKidsMode
                      ? "1-Click Live Kids Frames"
                      : "1-Click Verified Flows"}
                </span>
              </div>
              <div className="scrollbar-thin flex gap-2 overflow-x-auto pb-1">
                {topics.map((topic) => {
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
              <div className="violet-pill mt-0.5 hidden h-8 w-8 shrink-0 items-center justify-center rounded-full text-white sm:flex">
                <Sparkles className="h-4 w-4" />
              </div>
            )}

            <div
              className={`${
                m.role === "user"
                  ? "flex max-w-[88%] flex-col items-end sm:max-w-[86%]"
                  : "w-full max-w-full sm:max-w-[92%]"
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
                  onRemoveFromCart={onRemoveFromCart}
                  onTryOn={onTryOn}
                  onSend={onSend}
                  isLoading={isLoading}
                  isViewingSteps={showThinkingDrawer && selectedTraceTurnId === m.id}
                  onInspectSteps={handleInspectMessageSteps}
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
            <div className="violet-pill hidden h-8 w-8 shrink-0 items-center justify-center rounded-full text-white sm:flex">
              <Sparkles className="h-4 w-4 animate-pulse" />
            </div>
            <div className="w-full max-w-full overflow-hidden rounded-[24px] bg-white/95 shadow-sm ring-1 ring-white sm:max-w-[92%]">
              <ThinkingStepsPanel
                steps={liveTrace}
                isLive={true}
                liveStatus={liveStatus || "Finding your best matching frames..."}
                defaultExpanded={!showThinkingDrawer}
                variant="light"
              />
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Persistent Add-to-Cart Quick Bar right under the chat (click or Ctrl+Enter on desktop) */}
      {quickAddTarget && (
        <div className="mx-2.5 mb-1 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#dfd7ff] bg-white/90 px-3 py-2 shadow-xs sm:mx-3.5 sm:px-3.5">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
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
                ₹{quickAddTarget.lenskart_price.toLocaleString("en-IN")} ·{" "}
                <span className="mobile-tablet:hidden">
                  Press{" "}
                  <kbd className="rounded bg-[#f1ecff] px-1.5 py-0.5 font-mono text-[10px] font-bold text-[#6d52df]">
                    Ctrl+Enter
                  </kbd>{" "}
                  to add instantly
                </span>
                <span className="hidden mobile-tablet:inline">Tap to add instantly</span>
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={addingProductId === quickAddTarget.product_id}
            onClick={() => onAddToCart(quickAddTarget)}
            className="violet-pill inline-flex shrink-0 items-center gap-1.5 rounded-full px-3.5 py-2 text-xs font-bold text-white transition active:scale-95 disabled:opacity-50 sm:px-4"
          >
            <ShoppingCart className="h-3.5 w-3.5" />
            {addingProductId === quickAddTarget.product_id ? (
              "Adding..."
            ) : cartQtyByProductId.has(quickAddTarget.product_id) ? (
              <>
                Add Another<span className="hidden lg:inline"> to Cart</span>
              </>
            ) : (
              "Add to Cart"
            )}
            <span className="ml-1 hidden rounded-full bg-white/20 px-1.5 py-0.5 font-mono text-[10px] sm:inline mobile-tablet:hidden">
              Ctrl+↵
            </span>
          </button>
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="shrink-0 p-2.5 pt-1.5 pb-[max(0.625rem,env(safe-area-inset-bottom))] sm:p-3.5 sm:pt-2 lg:p-3.5 lg:pt-2"
      >
        <div className="flex items-center gap-2">
          <div className="flex min-w-0 flex-1 items-center gap-2 rounded-full bg-white px-2.5 py-1.5 shadow-md ring-1 ring-white sm:px-3 sm:py-2">
            <button
              type="button"
              onClick={isContactMode ? onOpenRxModal : onOpenFaceScan}
              title={
                isContactMode
                  ? "Add or Scan Prescription (Rx)"
                  : "Scan Selfie for Face Fit"
              }
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#f4f1fc] text-[#5e4d94] transition hover:bg-[#e9e2ff] lg:h-8 lg:w-8 touch-device:h-9 touch-device:w-9"
            >
              {isContactMode ? (
                <FileText className="h-4 w-4" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
            </button>
            <input
              type="text"
              enterKeyHint="send"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                isContactMode
                  ? "Ask for clear, toric (astigmatism), multifocal, or colored contacts..."
                  : isKidsMode
                    ? "Ask for kids glasses by age (2–5, 5–8, 8–12 yrs), color, or kids sunglasses..."
                    : "Type a message or eyewear request..."
              }
              disabled={isLoading}
              className="min-w-0 flex-1 bg-transparent text-base text-[#191726] placeholder:text-slate-400 focus:outline-none lg:text-sm touch-device:text-base"
            />
            <button
              type="submit"
              disabled={isLoading || !input.trim()}
              aria-label="Send message"
              className={`violet-pill h-9 shrink-0 items-center gap-1 rounded-full px-3.5 text-xs font-bold text-white transition active:scale-95 disabled:opacity-40 lg:h-8 touch-device:h-9 ${
                input.trim() ? "flex" : "hidden mobile-tablet:flex"
              }`}
            >
              <Send className="h-3.5 w-3.5" />
              <span>Send</span>
            </button>
          </div>
          <button
            type="button"
            onClick={onOpenVoice}
            title="Voice Shopping"
            className="violet-pill flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-white transition active:scale-95 sm:h-12 sm:w-12"
          >
            <Mic className="h-5 w-5" />
          </button>
        </div>
      </form>
    </section>
  );
}
