import { useState } from "react";
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  FileText,
  Globe,
  RefreshCw,
  Search,
  ShieldCheck,
  ShoppingCart,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import type { TraceStep } from "../types";

export interface TracedTurn {
  id: string;
  turnNumber: number;
  prompt: string;
  steps: TraceStep[];
  latencyMs?: number;
  groundingVerified?: boolean;
  modelUsed?: string;
  modelRoutingReason?: string;
  totalCostInr?: number;
  totalInputTokens?: number;
  totalOutputTokens?: number;
  guardVerdict?: Record<string, unknown>;
  hitlRequired?: boolean;
  hitlReason?: string | null;
}

interface ThinkingStepsPanelProps {
  steps: TraceStep[];
  isLive?: boolean;
  liveStatus?: string;
  latencyMs?: number;
  groundingVerified?: boolean;
  modelUsed?: string;
  defaultExpanded?: boolean;
  variant?: "dark" | "light";
}

interface ThinkingStepsDrawerProps {
  turns: TracedTurn[];
  selectedTurnId: string | null;
  onSelectTurn: (turnId: string | null) => void;
  isLive: boolean;
  liveTrace: TraceStep[];
  liveStatus: string;
  onClose: () => void;
}

function formatModelLabel(modelId?: string): string | null {
  if (!modelId) return null;
  if (modelId.includes("claude-sonnet-4-6")) return "Claude Sonnet 4.6";
  if (modelId.includes("claude-sonnet-4-5")) return "Claude Sonnet 4.5";
  if (modelId.includes("claude-sonnet-4")) return "Claude Sonnet 4";
  if (modelId.includes("claude-3-7")) return "Claude 3.7 Sonnet";
  if (modelId.includes("claude-3-5")) return "Claude 3.5 Sonnet";
  if (modelId.includes("nova-lite")) return "Amazon Nova Lite";
  if (modelId.includes("nova-pro")) return "Amazon Nova Pro";
  return modelId.split(":").shift() || modelId;
}

function getStepIcon(step: TraceStep) {
  switch (step.step) {
    case "intent":
    case "thinking":
      return Brain;
    case "face_profile":
      return Sparkles;
    case "prescription":
      return FileText;
    case "search_live_lenskart":
      return Globe;
    case "search_catalog":
      return Search;
    case "get_product_details":
      return Eye;
    case "compare_rx_sun":
      return SlidersHorizontal;
    case "set_cart_item":
    case "remove_cart_item":
    case "clear_cart":
      return ShoppingCart;
    case "auto_repair":
      return RefreshCw;
    case "verify_cart":
    case "grounding_guard":
      return ShieldCheck;
    case "capability_guardrail":
      return AlertTriangle;
    case "response":
      return CheckCircle2;
    default:
      return step.status === "ok" ? CheckCircle2 : AlertTriangle;
  }
}

function ThinkingStepsList({
  steps,
  isLive = false,
  liveStatus,
  groundingVerified,
  modelUsed,
  variant = "light",
}: {
  steps: TraceStep[];
  isLive?: boolean;
  liveStatus?: string;
  groundingVerified?: boolean;
  modelUsed?: string;
  variant?: "dark" | "light";
}) {
  const isDark = variant === "dark";
  const modelLabel = formatModelLabel(modelUsed);

  return (
    <div className="space-y-2">
      <ol className="relative space-y-2">
        {steps.map((step, idx) => {
          const Icon = getStepIcon(step);
          const isWarn = step.status === "warn";
          const isRetry = step.status === "retry";
          const badgeColor = isWarn
            ? isDark
              ? "bg-amber-400/20 text-amber-200 ring-1 ring-amber-300/30"
              : "bg-amber-50 text-amber-700 ring-1 ring-amber-200"
            : isRetry
              ? isDark
                ? "bg-sky-400/20 text-sky-200 ring-1 ring-sky-300/30"
                : "bg-sky-50 text-sky-700 ring-1 ring-sky-200"
              : step.step === "thinking" || step.step === "intent"
                ? isDark
                  ? "bg-violet-400/25 text-violet-100 ring-1 ring-violet-300/30"
                  : "bg-[#efeaff] text-[#6d52df] ring-1 ring-[#d8ceff]"
                : isDark
                  ? "bg-emerald-400/20 text-emerald-200 ring-1 ring-emerald-300/30"
                  : "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200";

          return (
            <li
              key={`${step.step}-${idx}`}
              className={`flex items-start gap-2.5 rounded-2xl px-3 py-2 text-[11px] ${
                isDark
                  ? "bg-white/7 text-white/90"
                  : "bg-white text-[#191726] shadow-2xs ring-1 ring-[#efeaff]"
              }`}
            >
              <span
                className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ${badgeColor}`}
              >
                <Icon className="h-3 w-3" />
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`font-bold ${
                      isDark ? "text-white" : "text-[#191726]"
                    }`}
                  >
                    <span
                      className={`mr-1.5 font-mono text-[10px] font-semibold ${
                        isDark ? "text-white/45" : "text-slate-400"
                      }`}
                    >
                      {idx + 1}.
                    </span>
                    {step.title}
                  </span>
                  <div className="flex shrink-0 items-center gap-1.5 font-mono text-[10px]">
                    {step.cost_inr !== undefined && step.cost_inr > 0 && (
                      <span
                        className={`rounded px-1.5 py-0.2 ${
                          isDark
                            ? "bg-white/10 text-emerald-200"
                            : "bg-emerald-50 text-emerald-700"
                        }`}
                      >
                        ₹{step.cost_inr < 0.01 ? step.cost_inr.toFixed(4) : step.cost_inr.toFixed(2)}
                        {step.input_tokens ? ` · ${step.input_tokens}→${step.output_tokens ?? 0}t` : ""}
                      </span>
                    )}
                    {step.duration_ms > 0 && (
                      <span className={isDark ? "text-white/50" : "text-slate-400"}>
                        {step.duration_ms >= 1000
                          ? `${(step.duration_ms / 1000).toFixed(1)}s`
                          : `${step.duration_ms}ms`}
                      </span>
                    )}
                  </div>
                </div>
                {step.detail && (
                  <p
                    className={`mt-0.5 break-words text-[11px] leading-relaxed ${
                      isDark ? "text-white/72" : "text-slate-600"
                    }`}
                  >
                    {step.detail}
                  </p>
                )}
              </div>
            </li>
          );
        })}

        {isLive && (
          <li
            className={`flex items-center gap-2.5 rounded-2xl px-3 py-2 text-[11px] font-semibold ${
              isDark
                ? "bg-violet-400/15 text-violet-100"
                : "bg-[#f3eeff] text-[#6d52df]"
            }`}
          >
            <span className="relative flex h-2.5 w-2.5 shrink-0">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#7c62e8] opacity-75" />
              <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-[#7c62e8]" />
            </span>
            <span>{liveStatus || "Thinking through next step..."}</span>
          </li>
        )}
      </ol>

      {!isLive && (modelLabel || groundingVerified) && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 pt-1 text-[10px] ${
            isDark ? "text-white/55" : "text-slate-500"
          }`}
        >
          {modelLabel && <span>Model: {modelLabel}</span>}
          {groundingVerified && (
            <span
              className={`inline-flex items-center gap-1 font-semibold ${
                isDark ? "text-emerald-200/90" : "text-emerald-700"
              }`}
            >
              <ShieldCheck className="h-3 w-3" />0 Hallucinated SKUs
            </span>
          )}
        </div>
      )}
    </div>
  );
}

export function ThinkingStepsPanel({
  steps,
  isLive = false,
  liveStatus,
  latencyMs,
  groundingVerified,
  modelUsed,
  defaultExpanded = false,
  variant = "light",
}: ThinkingStepsPanelProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);

  if (!isLive && steps.length === 0) return null;

  const isDark = variant === "dark";
  const latestStep = steps.length > 0 ? steps[steps.length - 1] : null;

  return (
    <div
      className={
        isDark
          ? "border-b border-white/12 bg-black/20 px-4 py-2.5"
          : `${isLive ? "" : "border-b border-[#ece7ff] "}bg-[#f8f6ff]/85 px-4 py-2.5`
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setExpanded((o) => !o)}
          aria-expanded={expanded}
          className={`inline-flex max-w-full items-center gap-2 rounded-full px-3 py-1.5 text-left text-[11px] font-bold shadow-xs transition active:scale-[0.98] ${
            isDark
              ? expanded
                ? "bg-white text-[#2f2168]"
                : "bg-white/14 text-white ring-1 ring-white/25 hover:bg-white/22"
              : expanded
                ? "violet-pill text-white"
                : "bg-white text-[#3f2c8c] ring-1 ring-[#d6cbff] hover:bg-[#efeaff]"
          }`}
        >
          <Brain className={`h-3.5 w-3.5 shrink-0 ${isLive ? "animate-pulse" : ""}`} />
          <span className="truncate">
            {isLive
              ? expanded
                ? "Hide Live Thinking"
                : liveStatus || latestStep?.title || "Model thinking..."
              : expanded
                ? "Hide Thinking Steps"
                : "View Thinking Steps"}
          </span>
          {steps.length > 0 && (
            <span
              className={`rounded-full px-1.5 py-0.5 text-[10px] font-extrabold ${
                isDark
                  ? expanded
                    ? "bg-[#efeaff] text-[#4c34a6]"
                    : "bg-white/20 text-white"
                  : expanded
                    ? "bg-white/25 text-white"
                    : "bg-[#f1ecff] text-[#6d52df]"
              }`}
            >
              {steps.length}
            </span>
          )}
          {expanded ? (
            <ChevronUp className="h-3.5 w-3.5 shrink-0" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5 shrink-0" />
          )}
        </button>

        {!isLive && (
          <div className="flex items-center gap-1.5">
            {latencyMs !== undefined && latencyMs > 0 && (
              <span
                className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                  isDark
                    ? "bg-white/10 text-white/75"
                    : "bg-white/90 text-slate-500 ring-1 ring-slate-200/70"
                }`}
              >
                {(latencyMs / 1000).toFixed(1)}s
              </span>
            )}
            {groundingVerified && (
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                  isDark
                    ? "bg-emerald-400/20 text-emerald-200"
                    : "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200/70"
                }`}
              >
                <ShieldCheck className="h-3 w-3" />
                Verified
              </span>
            )}
          </div>
        )}
      </div>

      {expanded && (
        <div
          className={`mt-2.5 border-t pt-2.5 ${
            isDark ? "border-white/12" : "border-[#e6e0ff]"
          }`}
        >
          <ThinkingStepsList
            steps={steps}
            isLive={isLive}
            liveStatus={liveStatus}
            groundingVerified={groundingVerified}
            modelUsed={modelUsed}
            variant={variant}
          />
        </div>
      )}
    </div>
  );
}

export function ThinkingStepsDrawer({
  turns,
  selectedTurnId,
  onSelectTurn,
  isLive,
  liveTrace,
  liveStatus,
  onClose,
}: ThinkingStepsDrawerProps) {
  const [flaggedIds, setFlaggedIds] = useState<Record<string, boolean>>({});
  const showingLive = isLive && (selectedTurnId === null || selectedTurnId === "__live__");
  const activeTurn = showingLive
    ? null
    : turns.find((t) => t.id === selectedTurnId) ||
      (turns.length > 0 ? turns[turns.length - 1] : null);

  const steps = showingLive ? liveTrace : activeTurn?.steps || [];
  const hasMultipleTabs = turns.length + (isLive ? 1 : 0) > 1;
  const guardStatus = String(activeTurn?.guardVerdict?.verdict || "");

  const handleCaptureFailure = async () => {
    if (!activeTurn || flaggedIds[activeTurn.id]) return;
    try {
      await fetch("/api/ops/failures", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: activeTurn.id,
          prompt: activeTurn.prompt,
          failure_type: "judge_or_user_flagged",
          severity: "MAJOR",
          details: `Flagged turn #${activeTurn.turnNumber} (${activeTurn.modelUsed || "agent"}, cost ₹${(activeTurn.totalCostInr ?? 0).toFixed(3)})`,
          expected_behavior: "Review trace and promote to regression eval suite.",
        }),
      });
      setFlaggedIds((prev) => ({ ...prev, [activeTurn.id]: true }));
    } catch {
      // ignore network error
    }
  };

  return (
    <div
      role="region"
      aria-label="Agent Thinking Steps"
      className="shrink-0 border-b border-[#dfd7ff] bg-[#f8f6ff]/95 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#ebe5ff] px-5 py-2.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#ebe4ff] text-[#6d52df]">
            <Brain className={`h-3.5 w-3.5 ${showingLive ? "animate-pulse" : ""}`} />
          </span>
          <span className="text-xs font-extrabold text-[#2a1f5d]">
            {showingLive ? "Live Agent Thinking" : "Agent Trace & Cost Autopsy"}
          </span>
          {steps.length > 0 && (
            <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-bold text-[#6d52df] ring-1 ring-[#dfd7ff]">
              {steps.length} {steps.length === 1 ? "step" : "steps"}
            </span>
          )}
          {!showingLive && activeTurn?.latencyMs && activeTurn.latencyMs > 0 && (
            <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-500 ring-1 ring-slate-200/70">
              {(activeTurn.latencyMs / 1000).toFixed(1)}s
            </span>
          )}
          {!showingLive && activeTurn?.totalCostInr !== undefined && activeTurn.totalCostInr > 0 && (
            <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-mono text-[10px] font-bold text-emerald-700 ring-1 ring-emerald-200/70">
              ₹{activeTurn.totalCostInr < 0.01 ? activeTurn.totalCostInr.toFixed(4) : activeTurn.totalCostInr.toFixed(2)}
              {activeTurn.totalInputTokens ? ` · ${activeTurn.totalInputTokens + (activeTurn.totalOutputTokens ?? 0)} tok` : ""}
            </span>
          )}
          {!showingLive && guardStatus && (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ${
                guardStatus === "BLOCK"
                  ? "bg-rose-50 text-rose-700 ring-rose-200"
                  : guardStatus === "ESCALATE_HITL"
                    ? "bg-amber-50 text-amber-700 ring-amber-200"
                    : "bg-emerald-50 text-emerald-700 ring-emerald-200/70"
              }`}
            >
              <ShieldCheck className="h-3 w-3" />
              Guard: {guardStatus}
            </span>
          )}
          {!showingLive && activeTurn?.groundingVerified && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 ring-1 ring-emerald-200/70">
              <ShieldCheck className="h-3 w-3" />
              Verified
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {!showingLive && activeTurn && (
            <button
              type="button"
              onClick={handleCaptureFailure}
              disabled={Boolean(flaggedIds[activeTurn.id])}
              className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-1 text-[10px] font-bold text-amber-700 ring-1 ring-amber-200 transition hover:bg-amber-100 disabled:opacity-60"
            >
              <AlertTriangle className="h-3 w-3" />
              {flaggedIds[activeTurn.id] ? "Captured to Eval" : "Flag → Eval"}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 text-[10.5px] font-bold text-slate-600 ring-1 ring-[#dfd7ff] transition hover:bg-[#efeaff] hover:text-[#3f2c8c]"
          >
            <X className="h-3 w-3" />
            Close
          </button>
        </div>
      </div>

      {hasMultipleTabs && (
        <div className="scrollbar-thin flex items-center gap-1.5 overflow-x-auto border-b border-[#ebe5ff] bg-white/60 px-5 py-1.5">
          {turns.map((turn, idx) => {
            const isSelected = !showingLive && activeTurn?.id === turn.id;
            const isLatest = idx === turns.length - 1;
            return (
              <button
                key={turn.id}
                type="button"
                onClick={() => onSelectTurn(turn.id)}
                className={`shrink-0 rounded-full px-2.5 py-1 text-[10.5px] font-bold transition ${
                  isSelected
                    ? "violet-pill text-white"
                    : "bg-white text-slate-600 ring-1 ring-[#e2daff] hover:bg-[#f2eeff] hover:text-[#3f2c8c]"
                }`}
              >
                Turn {turn.turnNumber}
                {isLatest && !isLive ? " (Latest)" : ""} · {turn.steps.length}
              </button>
            );
          })}
          {isLive && (
            <button
              type="button"
              onClick={() => onSelectTurn("__live__")}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[10.5px] font-bold transition ${
                showingLive
                  ? "violet-pill text-white"
                  : "bg-white text-[#6d52df] ring-1 ring-[#d6cbff] hover:bg-[#f2eeff]"
              }`}
            >
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-current" />
              Live · {liveTrace.length}
            </button>
          )}
        </div>
      )}

      <div className="scrollbar-thin max-h-[38vh] overflow-y-auto px-5 py-3">
        {!showingLive && !activeTurn ? (
          <p className="text-[11.5px] leading-relaxed text-[#4e3d8b]">
            Send a message or click any <strong className="font-bold">Discover</strong> card to
            inspect every reasoning round, live catalog search, optical rule check, and cart
            verification step here.
          </p>
        ) : (
          <div className="space-y-2.5">
            {!showingLive && activeTurn?.prompt && (
              <p className="truncate rounded-xl bg-white/80 px-3 py-1.5 text-[11px] text-slate-600 ring-1 ring-[#ece7ff]">
                <span className="mr-1.5 font-bold text-[#4c34a6]">Request:</span>
                {activeTurn.prompt}
              </p>
            )}
            <ThinkingStepsList
              steps={steps}
              isLive={showingLive}
              liveStatus={liveStatus}
              groundingVerified={activeTurn?.groundingVerified}
              modelUsed={activeTurn?.modelUsed}
              variant="light"
            />
          </div>
        )}
      </div>
    </div>
  );
}
