import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, MessageSquare, ShoppingBag } from "lucide-react";
import {
  addCartItem,
  clearCart,
  fetchHealth,
  removeCartItem,
  streamChatTurn,
  swapCartItem,
  syncSessionFaceProfile,
  syncSessionPrescription,
  updateCartLineLens,
  updateCartQuantity,
} from "./api";
import { ChatPanel } from "./components/ChatPanel";
import { FaceFitModal } from "./components/FaceFitModal";
import { Header } from "./components/Header";
import { PrescriptionModal } from "./components/PrescriptionModal";
import { TryOnModal } from "./components/TryOnModal";
import { VerifiedCartPanel } from "./components/VerifiedCartPanel";
import { VoiceModal } from "./components/VoiceModal";
import type {
  CapturedSelfie,
  ChatMessage,
  EyewearProduct,
  FaceFitProfile,
  HealthInfo,
  PrescriptionProfile,
  ShoppingMode,
  TraceStep,
  VerifiedCart,
} from "./types";

function buildProfileRecommendationPrompt(
  face: FaceFitProfile | null,
  rx: PrescriptionProfile | null,
  mode: ShoppingMode = "eyewear"
): string {
  const rxBits: string[] = [];
  if (rx) {
    if (rx.sph_right != null || rx.sph_left != null) {
      const od = rx.sph_right != null ? `${rx.sph_right >= 0 ? "+" : ""}${rx.sph_right.toFixed(2)}` : "0.00";
      const os = rx.sph_left != null ? `${rx.sph_left >= 0 ? "+" : ""}${rx.sph_left.toFixed(2)}` : "0.00";
      rxBits.push(`OD ${od} / OS ${os}`);
    }
    if (rx.cyl_right || rx.cyl_left) {
      rxBits.push(`CYL ${rx.cyl_right ?? 0}/${rx.cyl_left ?? 0}`);
    }
    const maxAdd = Math.max(rx.add_right || 0, rx.add_left || 0);
    if (maxAdd > 0) {
      rxBits.push(`ADD +${maxAdd.toFixed(2)}`);
    }
    if (rx.pd_mm && mode !== "contact_lenses") {
      rxBits.push(`PD ${rx.pd_mm}mm`);
    }
    if (rx.rx_type !== "single_vision") {
      rxBits.push(rx.rx_type.replace("_", " "));
    }
    if (rx.lens_preference !== "clear" && mode !== "contact_lenses") {
      rxBits.push(rx.lens_preference.replace("_", " "));
    }
    if (rx.activity_use !== "everyday") {
      rxBits.push(`for ${rx.activity_use.replace("_", " ")}`);
    }
    if (rx.patient_age_group === "child") {
      rxBits.push("child under 12 (pediatric)");
    } else if (rx.patient_age_group === "teen") {
      rxBits.push("teen (12–17)");
    } else if (rx.patient_age_group === "senior") {
      rxBits.push("45+ wearer");
    }
  }

  if (mode === "contact_lenses") {
    const rxDesc = rxBits.join(", ") || rx?.rx_type || "my prescription";
    return `Recommend and add the best live Lenskart contact lenses to my verified cart for my prescription (${rxDesc}).`;
  }

  const parts: string[] = [];
  if (face) {
    parts.push(
      `my ${face.face_shape} (${face.face_proportion}) face and ${face.skin_tone} skin tone`
    );
  }
  if (rx) {
    parts.push(`my prescription (${rxBits.join(", ") || rx.rx_type})`);
  }
  if (mode === "kids" || rx?.patient_age_group === "child") {
    return `Recommend and build a verified cart with live Lenskart Hooper kids frames and shatterproof Polycarbonate lenses for ${parts.join(" and ")}.`;
  }
  return `Recommend and build a verified cart with the best compatible eyeglasses and paired lenses for ${parts.join(" and ")}.`;
}

export default function App() {
  const [mode, setMode] = useState<ShoppingMode>("eyewear");
  const sessionIds = useMemo<Record<ShoppingMode, string>>(
    () => ({
      eyewear: `sess-eye-${Math.random().toString(36).slice(2, 10)}`,
      kids: `sess-kids-${Math.random().toString(36).slice(2, 10)}`,
      contact_lenses: `sess-cl-${Math.random().toString(36).slice(2, 10)}`,
    }),
    []
  );
  const sessionId = sessionIds[mode];

  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [faceProfile, setFaceProfile] = useState<FaceFitProfile | null>(null);
  const [prescription, setPrescription] = useState<PrescriptionProfile | null>(null);
  const [capturedSelfie, setCapturedSelfie] = useState<CapturedSelfie | null>(null);

  const [messagesByMode, setMessagesByMode] = useState<
    Record<ShoppingMode, ChatMessage[]>
  >({
    eyewear: [],
    kids: [],
    contact_lenses: [],
  });
  const [cartsByMode, setCartsByMode] = useState<
    Record<ShoppingMode, VerifiedCart | null>
  >({
    eyewear: null,
    kids: null,
    contact_lenses: null,
  });

  const messages = messagesByMode[mode];
  const cart = cartsByMode[mode];

  const setMessagesForMode = useCallback(
    (
      targetMode: ShoppingMode,
      updater: (prev: ChatMessage[]) => ChatMessage[]
    ) => {
      setMessagesByMode((prev) => ({
        ...prev,
        [targetMode]: updater(prev[targetMode]),
      }));
    },
    []
  );

  const setCartForMode = useCallback(
    (targetMode: ShoppingMode, nextCart: VerifiedCart | null) => {
      setCartsByMode((prev) => ({ ...prev, [targetMode]: nextCart }));
    },
    []
  );

  const [loadingByMode, setLoadingByMode] = useState<Record<ShoppingMode, boolean>>({
    eyewear: false,
    kids: false,
    contact_lenses: false,
  });
  const [liveStatusByMode, setLiveStatusByMode] = useState<Record<ShoppingMode, string>>({
    eyewear: "",
    kids: "",
    contact_lenses: "",
  });
  const [liveTraceByMode, setLiveTraceByMode] = useState<Record<ShoppingMode, TraceStep[]>>({
    eyewear: [],
    kids: [],
    contact_lenses: [],
  });
  const isLoading = loadingByMode[mode];
  const liveStatus = liveStatusByMode[mode];
  const liveTrace = liveTraceByMode[mode];
  const [busyLineId, setBusyLineId] = useState<string | null>(null);
  const [addingProductId, setAddingProductId] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const [faceModalOpen, setFaceModalOpen] = useState(false);
  const [rxModalOpen, setRxModalOpen] = useState(false);
  const [voiceModalOpen, setVoiceModalOpen] = useState(false);
  const [tryOnProduct, setTryOnProduct] = useState<EyewearProduct | null>(null);
  const [tryOnCandidates, setTryOnCandidates] = useState<EyewearProduct[]>([]);
  const [mobileTab, setMobileTab] = useState<"chat" | "cart">("chat");

  useEffect(() => {
    fetchHealth().then(setHealth).catch(() => {});
  }, []);

  const handleModeChange = (nextMode: ShoppingMode) => {
    setMode(nextMode);
    if (nextMode === "contact_lenses") {
      setFaceModalOpen(false);
      setTryOnProduct(null);
    }
  };

  const handleSend = async (
    text: string,
    viaVoice = false,
    overrides?: {
      faceProfile?: FaceFitProfile | null;
      prescription?: PrescriptionProfile | null;
      mode?: ShoppingMode;
    }
  ) => {
    const activeMode = overrides?.mode ?? mode;
    const activeSessionId = sessionIds[activeMode];
    // Contact Lenses mode strictly ignores face photos / face profile (Rx + chat only)
    const effectiveFace =
      activeMode === "contact_lenses"
        ? null
        : overrides && "faceProfile" in overrides
          ? overrides.faceProfile
          : faceProfile;
    const effectiveRx =
      overrides && "prescription" in overrides ? overrides.prescription : prescription;

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: text,
      viaVoice,
    };
    setMobileTab("chat");
    setMessagesForMode(activeMode, (prev) => [...prev, userMsg]);
    setLoadingByMode((prev) => ({ ...prev, [activeMode]: true }));
    setLiveStatusByMode((prev) => ({
      ...prev,
      [activeMode]:
        activeMode === "contact_lenses"
          ? "Scraping live Lenskart Contact Lenses by Rx & chat..."
          : activeMode === "kids"
            ? "Scraping live Lenskart Hooper Kids catalog..."
            : "Matching compatible frames & lenses across Lenskart catalog...",
    }));
    setLiveTraceByMode((prev) => ({ ...prev, [activeMode]: [] }));

    const streamedTrace: TraceStep[] = [];
    try {
      const res = await streamChatTurn(
        {
          session_id: activeSessionId,
          message: text,
          mode: activeMode,
          face_profile: effectiveFace,
          prescription: effectiveRx,
        },
        {
          onStatus: (msg) =>
            setLiveStatusByMode((prev) => ({ ...prev, [activeMode]: msg })),
          onTrace: (step) => {
            streamedTrace.push(step);
            setLiveTraceByMode((prev) => ({
              ...prev,
              [activeMode]: [...prev[activeMode], step],
            }));
          },
        }
      );

      setCartForMode(activeMode, res.cart);
      setMessagesForMode(activeMode, (prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          content: res.reply,
          trace: res.trace && res.trace.length > 0 ? res.trace : streamedTrace,
          candidates: res.candidates,
          tradeoffs: res.tradeoff_suggestions,
          latencyMs: res.latency_ms,
          groundingVerified: res.grounding_verified,
          modelUsed: res.model_used,
          modelRoutingReason: res.model_routing_reason,
          totalCostInr: res.total_cost_inr,
          totalInputTokens: res.total_input_tokens,
          totalOutputTokens: res.total_output_tokens,
          guardVerdict: res.guard_verdict,
          hitlRequired: res.hitl_required,
          hitlReason: res.hitl_reason,
        },
      ]);
    } catch (err) {
      setMessagesForMode(activeMode, (prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "assistant",
          content: `Sorry, I hit an error while building your cart: ${
            err instanceof Error ? err.message : "Unknown error"
          }. Please try again.`,
          trace: streamedTrace.length > 0 ? streamedTrace : undefined,
        },
      ]);
    } finally {
      setLoadingByMode((prev) => ({ ...prev, [activeMode]: false }));
      setLiveStatusByMode((prev) => ({ ...prev, [activeMode]: "" }));
      setLiveTraceByMode((prev) => ({ ...prev, [activeMode]: [] }));
    }
  };

  const handleApplyFaceProfile = async (
    profile: FaceFitProfile,
    selfie?: CapturedSelfie,
    options?: { autoRecommend?: boolean }
  ) => {
    setFaceProfile(profile);
    if (selfie) setCapturedSelfie(selfie);
    if (mode === "contact_lenses") return;

    const shouldAutoRecommend = options?.autoRecommend ?? true;
    if (shouldAutoRecommend) {
      setMobileTab("chat");
      if (!isLoading) {
        // Start the chat turn synchronously before the modal closes so the UI transitions
        // directly into chat instead of flashing the home screen. /api/chat/stream syncs
        // face_profile onto the session and returns the updated verified cart.
        void handleSend(
          buildProfileRecommendationPrompt(profile, prescription, mode),
          false,
          { faceProfile: profile, prescription, mode }
        );
        return;
      }
    }

    const updated = await syncSessionFaceProfile(sessionId, profile).catch(() => null);
    if (updated) setCartForMode(mode, updated);
    if (shouldAutoRecommend) {
      showToast("Face Fit applied — verified cart checks updated ✓");
    }
  };

  const handleClearProfile = async () => {
    setFaceProfile(null);
    if (mode !== "contact_lenses") {
      const updated = await syncSessionFaceProfile(sessionId, null).catch(() => null);
      if (updated) setCartForMode(mode, updated);
    }
  };

  const handleApplyPrescription = async (rx: PrescriptionProfile) => {
    setPrescription(rx);
    const updated = await syncSessionPrescription(sessionId, rx).catch(() => null);
    if (updated) setCartForMode(mode, updated);

    const cartHasItems = (updated?.lines.length ?? cart?.lines.length ?? 0) > 0;
    if (!cartHasItems && !isLoading) {
      void handleSend(
        buildProfileRecommendationPrompt(
          mode === "contact_lenses" ? null : faceProfile,
          rx,
          mode
        ),
        false,
        { faceProfile: mode === "contact_lenses" ? null : faceProfile, prescription: rx, mode }
      );
    } else {
      showToast(
        mode === "contact_lenses"
          ? "Prescription applied — Contact Lens box compatibility updated ✓"
          : rx.patient_age_group === "child" && mode === "eyewear"
            ? "Child Rx applied — switch to the live Kids section for Hooper pediatric frames"
            : "Prescription applied — cart lenses & compatibility updated ✓"
      );
    }
  };

  const handleClearPrescription = async () => {
    setPrescription(null);
    const updated = await syncSessionPrescription(sessionId, null).catch(() => null);
    if (updated) setCartForMode(mode, updated);
  };

  const handleLensChange = async (cartLineId: string, lensCode: string) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await updateCartLineLens(sessionId, cartLineId, lensCode);
      setCartForMode(mode, updated);
      showToast("Lens package updated & re-verified ✓");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not update lens");
    } finally {
      setBusyLineId(null);
    }
  };

  const handleQuantityChange = async (cartLineId: string, quantity: number) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await updateCartQuantity(sessionId, cartLineId, quantity);
      setCartForMode(mode, updated);
    } finally {
      setBusyLineId(null);
    }
  };

  const handleSwap = async (cartLineId: string, newProductId: string) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await swapCartItem(sessionId, cartLineId, newProductId);
      setCartForMode(mode, updated);
    } finally {
      setBusyLineId(null);
    }
  };

  const handleRemove = async (cartLineId: string) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await removeCartItem(sessionId, cartLineId);
      setCartForMode(mode, updated);
    } finally {
      setBusyLineId(null);
    }
  };

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    window.setTimeout(() => {
      setToastMsg((cur) => (cur === msg ? null : cur));
    }, 2800);
  }, []);

  const quickAddTarget = useMemo<EyewearProduct | null>(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      const cands = messages[i].candidates;
      if (cands && cands.length > 0) {
        const inCartIds = new Set((cart?.lines || []).map((l) => l.product.product_id));
        const nextUnadded = cands.find((c) => !inCartIds.has(c.product_id));
        return nextUnadded || cands[0];
      }
    }
    return null;
  }, [messages, cart]);

  const handleAddToCart = useCallback(
    async (product: EyewearProduct) => {
      setAddingProductId(product.product_id);
      try {
        const updated = await addCartItem(sessionId, product.product_id);
        setCartForMode(mode, updated);
        showToast(`Added ${product.brand_name} ${product.frame_shape} to Verified Cart ✓`);
      } finally {
        setAddingProductId(null);
      }
    },
    [sessionId, mode, setCartForMode, showToast]
  );

  const handleRemoveFromCart = useCallback(
    async (product: EyewearProduct) => {
      const matchingLine = (cart?.lines || []).find(
        (l) => l.product.product_id === product.product_id
      );
      if (!matchingLine) return;
      setAddingProductId(product.product_id);
      try {
        const updated = await removeCartItem(sessionId, matchingLine.cart_line_id);
        setCartForMode(mode, updated);
        showToast(`Removed ${product.brand_name} ${product.frame_shape} from Verified Cart`);
      } finally {
        setAddingProductId(null);
      }
    },
    [cart, sessionId, mode, setCartForMode, showToast]
  );

  // Global Ctrl+Enter / Cmd+Enter shortcut to add recommended item directly to cart
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        if (quickAddTarget && !addingProductId && !isLoading) {
          e.preventDefault();
          void handleAddToCart(quickAddTarget);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [quickAddTarget, addingProductId, isLoading, handleAddToCart]);

  const handleClearCart = async () => {
    const updated = await clearCart(sessionId).catch(() => null);
    if (updated) setCartForMode(mode, updated);
  };

  return (
    <div className="aurora-bg flex h-[100dvh] flex-col overflow-hidden lg:h-auto lg:min-h-screen lg:overflow-visible touch-device:lg:h-[100dvh] touch-device:lg:overflow-hidden">
      <Header
        mode={mode}
        onModeChange={handleModeChange}
        health={health}
        faceProfile={faceProfile}
        prescription={prescription}
        onOpenFaceScan={() => {
          if (mode !== "contact_lenses") setFaceModalOpen(true);
        }}
        onOpenRxModal={() => setRxModalOpen(true)}
        onOpenVoice={() => setVoiceModalOpen(true)}
        onClearProfile={handleClearProfile}
        onClearPrescription={handleClearPrescription}
      />

      {/* Mobile Tab Switcher */}
      <div className="mx-auto flex w-full max-w-[1520px] shrink-0 gap-2 px-3 pt-2 sm:px-4 sm:pt-3 lg:hidden">
        <button
          onClick={() => setMobileTab("chat")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-full py-2.5 text-xs font-bold transition sm:py-2 ${
            mobileTab === "chat" ? "violet-pill text-white" : "bg-white/80 text-slate-600"
          }`}
        >
          <MessageSquare className="h-3.5 w-3.5" />
          {mode === "contact_lenses"
            ? "Contacts Chat"
            : mode === "kids"
              ? "Kids Chat"
              : "Smart Chat"}
        </button>
        <button
          onClick={() => setMobileTab("cart")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-full py-2.5 text-xs font-bold transition sm:py-2 ${
            mobileTab === "cart" ? "violet-pill text-white" : "bg-white/80 text-slate-600"
          }`}
        >
          <ShoppingBag className="h-3.5 w-3.5" />
          Verified Cart ({cart?.total_quantity ?? 0})
        </button>
      </div>

      {/* Main Split Workspace */}
      <main className="mx-auto grid min-h-0 w-full max-w-[1520px] flex-1 grid-cols-1 gap-3 p-2.5 sm:gap-4 sm:p-4 sm:px-6 lg:grid-cols-12 lg:p-4 lg:px-6">
        <div
          className={`min-h-0 lg:col-span-7 ${
            mobileTab === "cart"
              ? "hidden lg:block touch-device:lg:flex touch-device:lg:flex-col"
              : "flex flex-col lg:block touch-device:lg:flex touch-device:lg:flex-col"
          }`}
        >
          <ChatPanel
            mode={mode}
            messages={messages}
            cart={cart}
            isLoading={isLoading}
            addingProductId={addingProductId}
            quickAddTarget={quickAddTarget}
            liveStatus={liveStatus}
            liveTrace={liveTrace}
            faceProfile={mode === "contact_lenses" ? null : faceProfile}
            prescription={prescription}
            onSend={handleSend}
            onAddToCart={handleAddToCart}
            onRemoveFromCart={handleRemoveFromCart}
            onTryOn={(p, cands) => {
              if (p.classification === "contact_lens") return;
              setTryOnProduct(p);
              const frameCands = (cands || []).filter(
                (c) => c.classification !== "contact_lens"
              );
              setTryOnCandidates(frameCands.length > 0 ? frameCands : [p]);
            }}
            onOpenFaceScan={() => {
              if (mode !== "contact_lenses") setFaceModalOpen(true);
            }}
            onOpenRxModal={() => setRxModalOpen(true)}
            onOpenVoice={() => setVoiceModalOpen(true)}
          />
        </div>

        <div
          className={`min-h-0 lg:col-span-5 ${
            mobileTab === "chat"
              ? "hidden lg:block touch-device:lg:flex touch-device:lg:flex-col"
              : "flex flex-col lg:block touch-device:lg:flex touch-device:lg:flex-col"
          }`}
        >
          <VerifiedCartPanel
            mode={mode}
            cart={cart}
            busyLineId={busyLineId}
            onQuantityChange={handleQuantityChange}
            onLensChange={handleLensChange}
            onSwap={handleSwap}
            onRemove={handleRemove}
            onClear={handleClearCart}
            onTryOn={(p) => {
              if (p.classification === "contact_lens") return;
              setTryOnProduct(p);
              const cartProducts = (cart?.lines || [])
                .map((l) => l.product)
                .filter((prod) => prod.classification !== "contact_lens");
              setTryOnCandidates(cartProducts.length > 1 ? cartProducts : [p]);
            }}
          />
        </div>
      </main>

      <VoiceModal
        open={voiceModalOpen}
        onClose={() => setVoiceModalOpen(false)}
        onSubmitTranscript={(text) => handleSend(text, true)}
      />

      {mode !== "contact_lenses" && (
        <FaceFitModal
          open={faceModalOpen}
          existingProfile={faceProfile}
          onClose={() => setFaceModalOpen(false)}
          onApplyProfile={handleApplyFaceProfile}
          onOpenRxModal={() => setRxModalOpen(true)}
        />
      )}

      <PrescriptionModal
        open={rxModalOpen}
        existingRx={prescription}
        faceProfile={mode === "contact_lenses" ? null : faceProfile}
        hasCartItems={(cart?.lines.length ?? 0) > 0}
        onClose={() => setRxModalOpen(false)}
        onApplyPrescription={handleApplyPrescription}
      />

      {mode !== "contact_lenses" && (
        <TryOnModal
          product={tryOnProduct}
          candidates={tryOnCandidates}
          selfie={capturedSelfie}
          isInCart={Boolean(
            tryOnProduct &&
              (cart?.lines || []).some((l) => l.product.product_id === tryOnProduct.product_id)
          )}
          isAddingToCart={Boolean(
            tryOnProduct && addingProductId === tryOnProduct.product_id
          )}
          onCaptureSelfie={(s) => setCapturedSelfie(s)}
          onSelectProduct={(p) => setTryOnProduct(p)}
          onAddToCart={handleAddToCart}
          onClose={() => setTryOnProduct(null)}
        />
      )}

      {toastMsg && (
        <div className="fixed right-4 bottom-24 left-4 z-50 flex items-center justify-center gap-2 rounded-full bg-[#191726] px-4 py-2.5 text-xs font-semibold text-white shadow-xl lg:right-5 lg:bottom-5 lg:left-auto lg:justify-start">
          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          {toastMsg}
        </div>
      )}
    </div>
  );
}
