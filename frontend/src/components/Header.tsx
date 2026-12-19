import {
  Camera,
  CheckCircle2,
  Glasses,
  Mic,
  Sparkles,
  UserCheck,
  X,
} from "lucide-react";
import type { CustomerSample, FaceFitProfile, HealthInfo } from "../types";

interface HeaderProps {
  health: HealthInfo | null;
  faceProfile: FaceFitProfile | null;
  customers: CustomerSample[];
  selectedCustomerId: string;
  onSelectCustomer: (customerId: string) => void;
  onOpenFaceScan: () => void;
  onOpenVoice: () => void;
  onClearProfile: () => void;
}

export function Header({
  health,
  faceProfile,
  customers,
  selectedCustomerId,
  onSelectCustomer,
  onOpenFaceScan,
  onOpenVoice,
  onClearProfile,
}: HeaderProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-white/60 bg-white/55 backdrop-blur-xl">
      <div className="mx-auto flex max-w-[1520px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="violet-pill flex h-10 w-10 items-center justify-center rounded-2xl text-white">
            <Glasses className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-extrabold tracking-tight text-[#191726] sm:text-lg">
                VisionCart
              </h1>
              <span className="inline-flex items-center gap-1 rounded-full bg-[#efeaff] px-2.5 py-0.5 text-[11px] font-semibold text-[#6d52df]">
                <Sparkles className="h-3 w-3" />
                Lenskart AI
              </span>
            </div>
            <p className="text-[11px] text-slate-500">
              {health ? (
                <>
                  <span className="font-semibold text-[#6d52df]">
                    {health.products_indexed.toLocaleString()} real frames
                  </span>{" "}
                  · {health.purchases_indexed.toLocaleString()} fit records · AWS Bedrock
                </>
              ) : (
                "Connecting to AWS Bedrock & catalog..."
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {faceProfile && (
            <div className="flex items-center gap-1.5 rounded-full bg-white/90 px-3 py-1.5 text-xs font-semibold text-[#3f2c8c] shadow-xs ring-1 ring-[#d8ceff]">
              <CheckCircle2 className="h-3.5 w-3.5 text-[#7c62e8]" />
              <span>
                {faceProfile.face_shape} · {faceProfile.face_proportion}
                {faceProfile.pd_mm ? ` · PD ${faceProfile.pd_mm}mm` : ""}
              </span>
              <button
                onClick={onClearProfile}
                title="Clear profile"
                className="rounded-full p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <div className="relative flex items-center">
            <UserCheck className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-[#7c62e8]" />
            <select
              value={selectedCustomerId}
              onChange={(e) => onSelectCustomer(e.target.value)}
              className="h-9 rounded-full border border-white bg-white/85 pl-8 pr-7 text-xs font-medium text-slate-700 shadow-xs transition hover:border-[#c8bbff] focus:border-[#7c62e8] focus:outline-none"
            >
              <option value="">Load Rx Profile...</option>
              {customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>
                  {c.customer_name} · {c.face_shape} · {c.vision}
                </option>
              ))}
            </select>
          </div>

          <button
            onClick={onOpenVoice}
            className="inline-flex h-9 items-center gap-1.5 rounded-full border border-white bg-white/90 px-3.5 text-xs font-semibold text-[#191726] shadow-xs transition hover:bg-white"
          >
            <Mic className="h-3.5 w-3.5 text-[#7c62e8]" />
            Voice
          </button>

          <button
            onClick={onOpenFaceScan}
            className="violet-pill inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-semibold text-white transition active:scale-[0.98]"
          >
            <Camera className="h-3.5 w-3.5" />
            {faceProfile?.source === "selfie" ? "Rescan Face" : "Selfie Fit"}
          </button>
        </div>
      </div>
    </header>
  );
}
