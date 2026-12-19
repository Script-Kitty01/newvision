import { useEffect, useMemo, useState } from "react";
import { MessageSquare, ShoppingBag } from "lucide-react";
import {
  applyCustomerProfile,
  clearCart,
  fetchHealth,
  fetchSampleCustomers,
  removeCartItem,
  streamChatTurn,
  swapCartItem,
  syncSessionFaceProfile,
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
          Verified Cart ({cart?.lines.length || 0})
        </button>
      </div>

      {/* Main Split Workspace */}
      <main className="mx-auto grid w-full max-w-[1520px] flex-1 grid-cols-1 gap-4 p-4 sm:px-6 lg:grid-cols-12">
        <div className={`lg:col-span-7 ${mobileTab === "cart" ? "hidden lg:block" : "block"}`}>
          <ChatPanel
            messages={messages}
            isLoading={isLoading}
            liveStatus={liveStatus}
            liveTrace={liveTrace}
            faceProfile={faceProfile}
            onSend={handleSend}
            onOpenFaceScan={() => setFaceModalOpen(true)}
            onOpenVoice={() => setVoiceModalOpen(true)}
          />
        </div>

        <div className={`lg:col-span-5 ${mobileTab === "chat" ? "hidden lg:block" : "block"}`}>
          <VerifiedCartPanel
            cart={cart}
            busyLineId={busyLineId}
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
    </div>
  );
}
