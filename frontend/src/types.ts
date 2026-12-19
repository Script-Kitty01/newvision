export type ShoppingMode = "eyewear" | "kids" | "contact_lenses";

export interface LensThicknessEstimate {
  index: string;
  label: string;
  edge_mm: number;
  center_mm: number;
  recommended: boolean;
  protrudes_rim: boolean;
  addon_price: number;
}

export interface LensPackage {
  code: string;
  name: string;
  addon_price: number;
  lens_index: string;
  lens_category:
    | "single_vision"
    | "progressive"
    | "bifocal"
    | "reading"
    | "sun_non_rx"
    | "sun_rx"
    | "contact_lens";
  lens_material: string;
  tint_type:
    | "clear"
    | "blue_cut"
    | "photochromic"
    | "driving"
    | "tinted_sun"
    | "polarized_sun"
    | "colored_contact";
  features: string[];
  reason: string;
  compatible: boolean;
  compatibility_note: string;
  thickness_comparison: LensThicknessEstimate[];
}

export type RxType =
  | "single_vision"
  | "reading"
  | "computer"
  | "bifocal"
  | "progressive"
  | "zero_power";

export type LensPreference =
  | "clear"
  | "blue_cut"
  | "photochromic"
  | "driving_ag"
  | "polarized_sun";

export type ActivityUse =
  | "everyday"
  | "screen_office"
  | "driving"
  | "sports_active"
  | "reading";

export type PatientAgeGroup = "adult" | "teen" | "child" | "senior";

export interface PrescriptionProfile {
  sph_right?: number | null;
  cyl_right?: number | null;
  axis_right?: number | null;
  add_right?: number | null;
  prism_right?: string | null;

  sph_left?: number | null;
  cyl_left?: number | null;
  axis_left?: number | null;
  add_left?: number | null;
  prism_left?: string | null;

  pd_mm?: number | null;
  pd_right?: number | null;
  pd_left?: number | null;

  rx_type: RxType;
  lens_preference: LensPreference;
  activity_use: ActivityUse;
  patient_age_group: PatientAgeGroup;
  rx_date?: string | null;
  doctor_name?: string | null;
  source: "rx_scan" | "manual_rx" | "customer_profile" | "chat_inferred";
  confidence: number;
  warnings: string[];
}

export interface RxParseResponse {
  prescription: PrescriptionProfile;
  validation_checks: VerificationCheck[];
  raw_notes: string;
}

export interface EyewearProduct {
  product_id: string;
  product_name: string;
  brand_name: string;
  brand_family: string;
  collection_group?: string | null;
  classification: "eyeframe" | "sunglasses" | "contact_lens";
  product_gender: string;
  frame_shape: string;
  frame_type: string;
  frame_material: string;
  temple_material?: string | null;
  frame_color: string;
  normalized_color: string;
  frame_size?: string | null;
  market_price: number;
  lenskart_price: number;
  discount_pct: number;
  image_url: string;
  side_image_url?: string | null;
  product_url?: string | null;
  model_name?: string | null;
  bridge_mm?: number | null;
  frame_width_mm?: number | null;
  lens_width_mm?: number | null;
  temple_length_mm?: number | null;
  purchase_count: number;
  match_score: number;
  cohort_matches: number;
  cohort_note?: string | null;
  specialty_tags?: string[];
  estimated_weight_g?: number | null;
  weight_tier?: string | null;
  is_similar_option?: boolean;
  similar_reason?: string | null;
  source?: "catalog_csv" | "live_lenskart";
  age_group?: string | null;
  cl_disposability?: string | null;
  cl_pack_size?: string | null;
  cl_usage_hours?: string | null;
  cl_power_type?: string | null;
  avg_rating?: number | null;
  stock_qty?: number | null;
}

export type FaceShape = "Heart" | "Oblong" | "Oval" | "Round" | "Square";
export type FaceProportion = "balanced" | "long / narrow" | "wide / short";

export interface FaceFitProfile {
  face_shape: FaceShape;
  skin_tone: string;
  face_proportion: FaceProportion;
  recommended_frame_shapes: string[];
  avoid_frame_shapes: string[];
  recommended_sizes: string[];
  recommended_colors: string[];
  pd_mm?: number | null;
  pd_band?: string | null;
  vision?: string | null;
  astigmatism?: string | null;
  sph_right?: number | null;
  sph_left?: number | null;
  cyl_right?: number | null;
  cyl_left?: number | null;
  axis_right?: number | null;
  axis_left?: number | null;
  add_right?: number | null;
  add_left?: number | null;
  gender?: string | null;
  source: "selfie" | "customer_profile" | "manual";
  confidence: number;
  reasoning: string;
  geometry_metrics: Record<string, number>;
}

export interface EyeAnchor {
  leftEyeOuter: { x: number; y: number };
  rightEyeOuter: { x: number; y: number };
  noseBridge: { x: number; y: number };
  faceWidthPx: number;
}

export interface CapturedSelfie {
  dataUrl: string;
  width: number;
  height: number;
  anchor?: EyeAnchor;
}

export interface TryOnFrontResponse {
  product_id: string;
  svg: string;
  model: string;
  cached: boolean;
  viewbox_width: number;
  viewbox_height: number;
  left_lens_cx: number;
  right_lens_cx: number;
  lens_cy: number;
}

export interface VerificationCheck {
  rule: string;
  label: string;
  status: "pass" | "warn" | "fail" | "info";
  detail: string;
}

export interface CartLine {
  cart_line_id: string;
  slot_label: string;
  product: EyewearProduct;
  lens_package: LensPackage;
  available_lens_packages?: LensPackage[];
  quantity: number;
  unit_total: number;
  line_total: number;
  savings: number;
  checks: VerificationCheck[];
  verified: boolean;
  alternatives: EyewearProduct[];
}

export interface VerifiedCart {
  session_id: string;
  lines: CartLine[];
  total_quantity: number;
  frame_subtotal: number;
  lens_subtotal: number;
  total_price: number;
  total_market_price: number;
  total_savings: number;
  currency: string;
  budget_limit?: number | null;
  overall_verified: boolean;
  cart_checks: VerificationCheck[];
  tradeoffs: string[];
}

export interface TraceStep {
  step: string;
  title: string;
  detail: string;
  status: "ok" | "retry" | "warn";
  duration_ms: number;
  model_id?: string | null;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  cost_inr?: number;
  data?: Record<string, unknown>;
}

export interface ChatResponse {
  session_id: string;
  reply: string;
  cart: VerifiedCart;
  candidates: EyewearProduct[];
  trace: TraceStep[];
  tradeoff_suggestions: string[];
  grounding_verified: boolean;
  model_used: string;
  model_routing_reason?: string;
  latency_ms: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  total_cost_usd?: number;
  total_cost_inr?: number;
  guard_verdict?: Record<string, unknown>;
  hitl_required?: boolean;
  hitl_reason?: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  viaVoice?: boolean;
  trace?: TraceStep[];
  candidates?: EyewearProduct[];
  tradeoffs?: string[];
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

export interface HealthInfo {
  status: string;
  products_indexed: number;
  purchases_indexed: number;
  embeddings_ready: boolean;
  chat_model: string;
  embed_model: string;
}
