import type { EyewearProduct } from "../types";

const MATERIAL_BASE_WEIGHT_G: Record<string, number> = {
  Titanium: 11,
  Wire: 11.5,
  Ultem: 12,
  TR90: 14,
  Polycarbonate: 16,
  "Stainless Steel": 18,
  Metal: 20,
  "Non-Metal": 21,
  Acetate: 24,
  "HD Acetate": 24.5,
  "Italian Acetate": 26,
  "Japanese Acetate": 26,
};

const RIM_WEIGHT_DELTA_G: Record<string, number> = {
  Rimless: -5,
  "Half Rim": -3,
  "Full Rim": 0,
};

const SIZE_WEIGHT_DELTA_G: Record<string, number> = {
  "Extra Narrow": -2,
  Narrow: -1,
  Medium: 0,
  Wide: 2,
  "Extra Wide": 3.5,
};

const MATERIAL_TRAIT: Record<string, string> = {
  Titanium: "Featherlight, hypoallergenic & corrosion-resistant",
  Wire: "Minimalist, ultra-thin & weightless feel",
  Ultem: "Heat-resistant, ultra-flexible & featherlight",
  TR90: "Ultra-light, flexible & impact-resistant for all-day wear",
  Polycarbonate: "Impact-resistant & lightweight everyday build",
  "Stainless Steel": "Slim metal profile, durable & rust-resistant",
  Metal: "Structured alloy finish with balanced weight",
  "Non-Metal": "Smooth polymer frame with comfortable grip",
  Acetate: "Rich sculpted finish, sturdy rim that conceals thicker lenses",
  "HD Acetate": "High-density sculpted acetate with slim durable rims",
  "Italian Acetate": "Premium handcrafted acetate with lustrous depth",
  "Japanese Acetate": "Precision-milled acetate with high structural rigidity",
};

const SIZE_TYPICAL_WIDTH_MM: Record<string, string> = {
  "Extra Narrow": "124–128 mm (approx)",
  Narrow: "129–133 mm (approx)",
  Medium: "134–138 mm (approx)",
  Wide: "139–144 mm (approx)",
  "Extra Wide": "145–152 mm (approx)",
};

export const FULL_SPECIALTY_LABELS: Record<string, string> = {
  clip_on_switch: "Magnetic Clip-On 2-in-1",
  computer_blu: "Computer / Blue-Block",
  sports_active: "Sports / Active TR90",
  polarized_sun: "Polarized UV400",
  petite_teen_fit: "Petite / Narrow Fit",
  high_rx_friendly: "High-Rx Friendly",
  progressive_friendly: "Progressive Ready",
  featherlight: "Featherlight Build",
  kids_pediatric: "Kids Pediatric Fit",
  kids_2_5: "Age 2–5 Yrs",
  kids_5_8: "Age 5–8 Yrs",
  kids_8_12: "Age 8–12 Yrs",
  contact_daily: "Daily Disposable",
  contact_monthly: "Monthly Disposable",
  contact_toric: "Toric (Astigmatism)",
  contact_multifocal: "Multifocal (ADD)",
  contact_colored: "Colored Contacts",
  contact_clear: "Clear Contacts",
  contact_zero_power: "Zero Power",
};

export interface FrameStatsSummary {
  estimatedWeightG: number;
  weightTier: string;
  weightPercent: number;
  weightBasis: string;
  materialTrait: string;
  sizeBand: string;
  typicalWidthRange: string | null;
  hasExactDims: boolean;
  opticalCode: string | null;
  rxSuitability: string;
  specialtyBadges: string[];
  savingsAmount: number;
}

export function getFrameStats(product: EyewearProduct): FrameStatsSummary {
  let estimatedWeightG: number;
  if (typeof product.estimated_weight_g === "number" && product.estimated_weight_g > 0) {
    estimatedWeightG = Math.round(product.estimated_weight_g);
  } else {
    const base = MATERIAL_BASE_WEIGHT_G[product.frame_material] ?? 19;
    const rimDelta = RIM_WEIGHT_DELTA_G[product.frame_type] ?? 0;
    let sizeDelta = SIZE_WEIGHT_DELTA_G[product.frame_size || ""] ?? 0;
    if (sizeDelta === 0 && product.frame_width_mm != null) {
      if (product.frame_width_mm < 130) sizeDelta = -1.5;
      else if (product.frame_width_mm > 142) sizeDelta = 2.5;
    }
    const sunDelta = product.classification === "sunglasses" ? 5 : 0;
    estimatedWeightG = Math.round(Math.max(8, base + rimDelta + sizeDelta + sunDelta));
  }

  const weightTier =
    product.weight_tier ||
    (estimatedWeightG <= 15
      ? "Featherlight"
      : estimatedWeightG <= 20
        ? "Lightweight"
        : estimatedWeightG <= 26
          ? "Balanced"
          : "Substantial");

  // Map 8g–36g onto a 18%–100% bar
  const weightPercent = Math.min(
    100,
    Math.max(18, Math.round(((estimatedWeightG - 6) / 30) * 100))
  );

  const basisParts = [product.frame_material, product.frame_type];
  if (product.frame_size) basisParts.push(product.frame_size);
  if (product.classification === "sunglasses") basisParts.push("Sun Lenses");
  const weightBasis = basisParts.join(" · ");

  const materialTrait =
    MATERIAL_TRAIT[product.frame_material] ||
    "Durable eyewear-grade build designed for everyday comfort";

  const sizeBand = product.frame_size || "Standard";
  const typicalWidthRange = SIZE_TYPICAL_WIDTH_MM[product.frame_size || ""] || null;

  const hasExactDims =
    product.lens_width_mm != null ||
    product.bridge_mm != null ||
    product.temple_length_mm != null ||
    product.frame_width_mm != null;

  let opticalCode: string | null = null;
  if (
    product.lens_width_mm != null &&
    product.bridge_mm != null &&
    product.temple_length_mm != null
  ) {
    opticalCode = `${Math.round(product.lens_width_mm)} □ ${Math.round(product.bridge_mm)} — ${Math.round(product.temple_length_mm)}`;
  } else if (product.lens_width_mm != null && product.bridge_mm != null) {
    opticalCode = `${Math.round(product.lens_width_mm)} □ ${Math.round(product.bridge_mm)}`;
  }

  let rxSuitability: string;
  if (product.classification === "contact_lens") {
    rxSuitability = `${product.cl_power_type || "Contact Lens"} · ${
      product.cl_disposability || "Disposable"
    }${product.cl_pack_size ? ` · ${product.cl_pack_size}` : ""}${
      product.cl_usage_hours ? ` · ${product.cl_usage_hours} wear` : ""
    }. Priced per box directly — confirm BC & DIA from a contact lens fitting.`;
  } else if (product.classification === "sunglasses") {
    rxSuitability = product.specialty_tags?.includes("polarized_sun")
      ? "UV400 Polarized sun protection; supports tinted Rx sun lenses."
      : "UV400 tinted sun lenses included; supports prescription sun lens upgrade.";
  } else if (product.frame_type === "Rimless") {
    rxSuitability =
      "Drilled rimless mount — pair with shatterproof Polycarbonate (1.59) for light-to-moderate Rx.";
  } else if (product.frame_type === "Half Rim") {
    rxSuitability =
      "Grooved nylon-wire half rim — Polycarbonate (1.59) recommended to prevent edge chipping.";
  } else {
    rxSuitability =
      "Full Rim enclosure — supports Single Vision, Blue-Cut, Photochromic, Progressive & High-Rx lenses.";
  }

  const specialtyBadges = (product.specialty_tags || [])
    .map((t) => FULL_SPECIALTY_LABELS[t])
    .filter((v): v is string => Boolean(v));

  const savingsAmount = Math.max(0, Math.round(product.market_price - product.lenskart_price));

  return {
    estimatedWeightG,
    weightTier,
    weightPercent,
    weightBasis,
    materialTrait,
    sizeBand,
    typicalWidthRange,
    hasExactDims,
    opticalCode,
    rxSuitability,
    specialtyBadges,
    savingsAmount,
  };
}
