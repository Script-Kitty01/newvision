import {
  Baby,
  Camera,
  CheckCircle2,
  CircleDot,
  FileText,
  Glasses,
  Mic,
  Sparkles,
  X,
} from "lucide-react";
import type {
  FaceFitProfile,
  HealthInfo,
  PrescriptionProfile,
  ShoppingMode,
} from "../types";

interface HeaderProps {
  mode: ShoppingMode;
  onModeChange: (mode: ShoppingMode) => void;
  health: HealthInfo | null;
  faceProfile: FaceFitProfile | null;
  prescription: PrescriptionProfile | null;
  onOpenFaceScan: () => void;
  onOpenRxModal: () => void;
  onOpenVoice: () => void;
  onClearProfile: () => void;
  onClearPrescription: () => void;
}

function formatRxBadge(rx: PrescriptionProfile): string {
  const parts: string[] = [];
  if (rx.sph_right != null || rx.sph_left != null) {
    const r = rx.sph_right != null ? (rx.sph_right >= 0 ? `+${rx.sph_right.toFixed(2)}` : rx.sph_right.toFixed(2)) : "0";
    const l = rx.sph_left != null ? (rx.sph_left >= 0 ? `+${rx.sph_left.toFixed(2)}` : rx.sph_left.toFixed(2)) : "0";
    parts.push(`${r}/${l}`);
  } else {
    parts.push(rx.rx_type.replace("_", " "));
  }
  const maxAdd = Math.max(rx.add_right || 0, rx.add_left || 0);
  if (maxAdd > 0) parts.push(`ADD +${maxAdd.toFixed(2)}`);
  if (rx.pd_mm) parts.push(`PD ${rx.pd_mm}`);
  return `Rx ${parts.join(" · ")}`;
}

export function Header({
  mode,
  onModeChange,
  health,
  faceProfile,
  prescription,
  onOpenFaceScan,
  onOpenRxModal,
  onOpenVoice,
  onClearProfile,
  onClearPrescription,
}: HeaderProps) {
  const isContactMode = mode === "contact_lenses";
  const isKidsMode = mode === "kids";

  return (
    <header className="sticky top-0 z-30 shrink-0 border-b border-white/60 bg-white/55 backdrop-blur-xl">
      <div className="mx-auto flex max-w-[1520px] flex-wrap items-center justify-between gap-2 px-3 py-2 sm:gap-3 sm:px-6 sm:py-2.5 lg:py-3">
        <div className="flex items-center gap-2.5 sm:gap-3">
          <div className="violet-pill flex h-8 w-8 items-center justify-center rounded-xl text-white sm:h-10 sm:w-10 sm:rounded-2xl">
            {isContactMode ? (
              <CircleDot className="h-4 w-4 sm:h-5 sm:w-5" />
            ) : isKidsMode ? (
              <Baby className="h-4 w-4 sm:h-5 sm:w-5" />
            ) : (
              <Glasses className="h-4 w-4 sm:h-5 sm:w-5" />
            )}
          </div>
          <div>
            <div className="flex items-center gap-1.5 sm:gap-2">
              <h1 className="text-base font-extrabold tracking-tight text-[#191726] sm:text-lg">
                VisionCart
              </h1>
              <span className="inline-flex items-center gap-1 rounded-full bg-[#efeaff] px-2 py-0.5 text-[10px] font-semibold text-[#6d52df] sm:px-2.5 sm:text-[11px]">
                <Sparkles className="h-3 w-3" />
                {isContactMode
                  ? "Contacts · Live"
                  : isKidsMode
                    ? "Kids · Live"
                    : "Lenskart AI"}
              </span>
            </div>
            <p className="hidden text-[11px] text-slate-500 sm:block">
              {isContactMode ? (
                <>
                  <span className="font-semibold text-emerald-700">
                    Live Lenskart Contact Lenses
                  </span>{" "}
                  · Rx &amp; Chat Only (No Face Photo)
                </>
              ) : isKidsMode ? (
                <>
                  <span className="font-semibold text-[#6d52df]">
                    Live Lenskart Hooper Kids (Ages 2–12)
                  </span>{" "}
                  · Polycarbonate Safe
                </>
              ) : health ? (
                <>
                  <span className="font-semibold text-[#6d52df]">
                    {health.products_indexed.toLocaleString()} curated frames
                  </span>{" "}
                  · AI Eyewear Stylist
                </>
              ) : (
                "Loading eyewear catalog..."
              )}
            </p>
          </div>
        </div>

        {/* 3-Section Mode Switcher: Eyewear | Kids | Contact Lenses (Rx Only) */}
        <div
          role="tablist"
          aria-label="Shopping section"
          className="order-3 grid w-full grid-cols-3 items-center rounded-full border border-[#e3dbff] bg-white/85 p-1 shadow-xs sm:order-none sm:inline-flex sm:w-auto"
        >
          {(
            [
              { id: "eyewear", label: "Eyewear", shortLabel: "Eyewear", icon: Glasses },
              { id: "kids", label: "Kids", shortLabel: "Kids", icon: Baby },
              {
                id: "contact_lenses",
                label: "Contact Lenses",
                shortLabel: "Contacts",
                icon: CircleDot,
              },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
            const active = mode === tab.id;
            return (
              <button
                key={tab.id}
                role="tab"
                type="button"
                aria-selected={active}
                onClick={() => onModeChange(tab.id)}
                className={`inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-full px-2 py-1.5 text-xs font-bold transition sm:px-3 ${
                  active
                    ? "violet-pill text-white shadow-xs"
                    : "text-slate-600 hover:bg-[#f6f3ff] hover:text-[#3f2c8c]"
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span className="sm:hidden">{tab.shortLabel}</span>
                <span className="hidden sm:inline">{tab.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
          {!isContactMode && faceProfile && (
            <div className="flex items-center gap-1.5 rounded-full bg-white/90 px-2.5 py-1 text-[11px] font-semibold text-[#3f2c8c] shadow-xs ring-1 ring-[#d8ceff] sm:px-3 sm:py-1.5 sm:text-xs">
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

          {prescription && (
            <div className="flex items-center gap-1.5 rounded-full bg-emerald-50/95 px-2.5 py-1 text-[11px] font-semibold text-emerald-900 shadow-xs ring-1 ring-emerald-200 sm:px-3 sm:py-1.5 sm:text-xs">
              <FileText className="h-3.5 w-3.5 text-emerald-600" />
              <button
                type="button"
                onClick={onOpenRxModal}
                className="hover:underline"
                title="Edit prescription"
              >
                {formatRxBadge(prescription)}
              </button>
              <button
                onClick={onClearPrescription}
                title="Clear prescription"
                className="rounded-full p-0.5 text-emerald-500 hover:bg-emerald-100 hover:text-emerald-800"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <button
            onClick={onOpenRxModal}
            className={
              isContactMode
                ? "violet-pill inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-xs font-semibold text-white transition active:scale-[0.98] sm:h-9 sm:px-4"
                : "inline-flex h-8 items-center gap-1.5 rounded-full border border-[#d8ceff] bg-white/95 px-2.5 text-xs font-semibold text-[#5d42c7] shadow-xs transition hover:bg-[#f7f4ff] sm:h-9 sm:px-3.5"
            }
          >
            <FileText
              className={`h-3.5 w-3.5 ${isContactMode ? "text-white" : "text-[#7c62e8]"}`}
            />
            {prescription ? "Edit Rx" : "Add Rx"}
          </button>

          <button
            onClick={onOpenVoice}
            aria-label="Voice"
            className="inline-flex h-8 items-center gap-1.5 rounded-full border border-white bg-white/90 px-2.5 text-xs font-semibold text-[#191726] shadow-xs transition hover:bg-white sm:h-9 sm:px-3.5"
          >
            <Mic className="h-3.5 w-3.5 text-[#7c62e8]" />
            <span className="hidden sm:inline">Voice</span>
          </button>

          {!isContactMode && (
            <button
              onClick={onOpenFaceScan}
              className="violet-pill inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-xs font-semibold text-white transition active:scale-[0.98] sm:h-9 sm:px-4"
            >
              <Camera className="h-3.5 w-3.5" />
              <span className="sm:hidden">
                {faceProfile?.source === "selfie" ? "Rescan" : "Fit"}
              </span>
              <span className="hidden sm:inline">
                {faceProfile?.source === "selfie" ? "Rescan Face" : "Selfie Fit"}
              </span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
