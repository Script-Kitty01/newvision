import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, MessageSquare, ShoppingBag } from "lucide-react";
import {
  addCartItem,
  applyCustomerProfile,
  clearCart,
  fetchHealth,
  fetchSampleCustomers,
  removeCartItem,
  streamChatTurn,
  swapCartItem,
  syncSessionFaceProfile,
  updateCartQuantity,
} from "./api";
import { ChatPanel } from "./components/ChatPanel";
import { FaceFitModal } from "./components/FaceFitModal";
import { Header } from "./components/Header";
import { TryOnModal } from "./components/TryOnModal";
import { VerifiedCartPanel } from "./components/VerifiedCartPanel";
import { VoiceModal } from "./components/VoiceModal";
import type {
  CapturedSelfie,
  ChatMessage,
  CustomerSample,
  EyewearProduct,
  FaceFitProfile,
  HealthInfo,
  TraceStep,
  VerifiedCart,
} from "./types";

export default function App() {
  const sessionId = useMemo(
    () => `sess-${Math.random().toString(36).slice(2, 10)}`,
    []
  );

  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [customers, setCustomers] = useState<CustomerSample[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState("");
  const [faceProfile, setFaceProfile] = useState<FaceFitProfile | null>(null);
  const [capturedSelfie, setCapturedSelfie] = useState<CapturedSelfie | null>(null);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [cart, setCart] = useState<VerifiedCart | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [liveStatus, setLiveStatus] = useState("");
  const [liveTrace, setLiveTrace] = useState<TraceStep[]>([]);
  const [busyLineId, setBusyLineId] = useState<string | null>(null);
  const [addingProductId, setAddingProductId] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const [faceModalOpen, setFaceModalOpen] = useState(false);
  const [voiceModalOpen, setVoiceModalOpen] = useState(false);
  const [tryOnProduct, setTryOnProduct] = useState<EyewearProduct | null>(null);
  const [mobileTab, setMobileTab] = useState<"chat" | "cart">("chat");

  useEffect(() => {
    fetchHealth().then(setHealth).catch(() => {});
    fetchSampleCustomers().then(setCustomers).catch(() => {});
  }, []);

  const handleSend = async (text: string, viaVoice = false) => {
    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: text,
      viaVoice,
    };
    setMessages((prev) => [...prev, userMsg]);
    setIsLoading(true);
    setLiveStatus("Planning hybrid search across Lenskart catalog...");
    setLiveTrace([]);

    try {
      const res = await streamChatTurn(
        {
          session_id: sessionId,
          message: text,
          face_profile: faceProfile,
        },
        {
          onStatus: (msg) => setLiveStatus(msg),
          onTrace: (step) => setLiveTrace((prev) => [...prev, step]),
        }
      );

      setCart(res.cart);
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          content: res.reply,
          trace: res.trace,
          candidates: res.candidates,
          tradeoffs: res.tradeoff_suggestions,
          latencyMs: res.latency_ms,
          groundingVerified: res.grounding_verified,
          modelUsed: res.model_used,
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "assistant",
          content: `Sorry, I hit an error while building your cart: ${
            err instanceof Error ? err.message : "Unknown error"
          }. Please try again.`,
        },
      ]);
    } finally {
      setIsLoading(false);
      setLiveStatus("");
      setLiveTrace([]);
    }
  };

  const handleSelectCustomer = async (customerId: string) => {
    setSelectedCustomerId(customerId);
    if (!customerId) {
      setFaceProfile(null);
      const updated = await syncSessionFaceProfile(sessionId, null).catch(() => null);
      if (updated) setCart(updated);
      return;
    }
    try {
      const data = await applyCustomerProfile(customerId, sessionId);
      setFaceProfile(data.face_profile);
      setCart(data.cart);
    } catch {
      // ignore
    }
  };

  const handleApplyFaceProfile = async (
    profile: FaceFitProfile,
    selfie?: CapturedSelfie
  ) => {
    setFaceProfile(profile);
    setSelectedCustomerId("");
    if (selfie) setCapturedSelfie(selfie);
    const updated = await syncSessionFaceProfile(sessionId, profile).catch(() => null);
    if (updated) setCart(updated);
  };

  const handleClearProfile = async () => {
    setFaceProfile(null);
    setSelectedCustomerId("");
    const updated = await syncSessionFaceProfile(sessionId, null).catch(() => null);
    if (updated) setCart(updated);
  };

  const handleQuantityChange = async (cartLineId: string, quantity: number) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await updateCartQuantity(sessionId, cartLineId, quantity);
      setCart(updated);
    } finally {
      setBusyLineId(null);
    }
  };

  const handleSwap = async (cartLineId: string, newProductId: string) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await swapCartItem(sessionId, cartLineId, newProductId);
      setCart(updated);
    } finally {
      setBusyLineId(null);
    }
  };

  const handleRemove = async (cartLineId: string) => {
    setBusyLineId(cartLineId);
    try {
      const updated = await removeCartItem(sessionId, cartLineId);
      setCart(updated);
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
        setCart(updated);
        showToast(`Added ${product.brand_name} ${product.frame_shape} to Verified Cart ✓`);
      } finally {
        setAddingProductId(null);
      }
    },
    [sessionId, showToast]
  );

  // Global Ctrl+Enter / Cmd+Enter shortcut to add recommended frame directly to cart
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
    if (updated) setCart(updated);
  };

  return (
    <div className="aurora-bg flex min-h-screen flex-col">
      <Header
        health={health}
        faceProfile={faceProfile}
        customers={customers}
        selectedCustomerId={selectedCustomerId}
        onSelectCustomer={handleSelectCustomer}
        onOpenFaceScan={() => setFaceModalOpen(true)}
        onOpenVoice={() => setVoiceModalOpen(true)}
        onClearProfile={handleClearProfile}
      />

      {/* Mobile Tab Switcher */}
      <div className="mx-auto flex w-full max-w-[1520px] gap-2 px-4 pt-3 lg:hidden">
        <button
          onClick={() => setMobileTab("chat")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-full py-2 text-xs font-bold transition ${
            mobileTab === "chat" ? "violet-pill text-white" : "bg-white/80 text-slate-600"
          }`}
        >
          <MessageSquare className="h-3.5 w-3.5" />
          Smart Chat
        </button>
        <button
          onClick={() => setMobileTab("cart")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-full py-2 text-xs font-bold transition ${
            mobileTab === "cart" ? "violet-pill text-white" : "bg-white/80 text-slate-600"
          }`}
        >
          <ShoppingBag className="h-3.5 w-3.5" />
          Verified Cart ({cart?.total_quantity ?? 0})
        </button>
      </div>

      {/* Main Split Workspace */}
      <main className="mx-auto grid w-full max-w-[1520px] flex-1 grid-cols-1 gap-4 p-4 sm:px-6 lg:grid-cols-12">
        <div className={`lg:col-span-7 ${mobileTab === "cart" ? "hidden lg:block" : "block"}`}>
          <ChatPanel
            messages={messages}
            cart={cart}
            isLoading={isLoading}
            addingProductId={addingProductId}
            quickAddTarget={quickAddTarget}
            liveStatus={liveStatus}
            liveTrace={liveTrace}
            faceProfile={faceProfile}
            onSend={handleSend}
            onAddToCart={handleAddToCart}
            onTryOn={(p) => setTryOnProduct(p)}
            onOpenFaceScan={() => setFaceModalOpen(true)}
            onOpenVoice={() => setVoiceModalOpen(true)}
          />
        </div>

        <div className={`lg:col-span-5 ${mobileTab === "chat" ? "hidden lg:block" : "block"}`}>
          <VerifiedCartPanel
            cart={cart}
            busyLineId={busyLineId}
            onQuantityChange={handleQuantityChange}
            onSwap={handleSwap}
            onRemove={handleRemove}
            onClear={handleClearCart}
            onTryOn={(p) => setTryOnProduct(p)}
          />
        </div>
      </main>

      <VoiceModal
        open={voiceModalOpen}
        onClose={() => setVoiceModalOpen(false)}
        onSubmitTranscript={(text) => handleSend(text, true)}
      />

      <FaceFitModal
        open={faceModalOpen}
        existingProfile={faceProfile}
        onClose={() => setFaceModalOpen(false)}
        onApplyProfile={handleApplyFaceProfile}
      />

      <TryOnModal
        product={tryOnProduct}
        selfie={capturedSelfie}
        onClose={() => setTryOnProduct(null)}
        onRequestSelfie={() => setFaceModalOpen(true)}
      />

      {toastMsg && (
        <div className="fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-full bg-[#191726] px-4 py-2.5 text-xs font-semibold text-white shadow-xl">
          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          {toastMsg}
        </div>
      )}
    </div>
  );
}
