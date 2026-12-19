export interface LensPackage {
  code: string;
  name: string;
  addon_price: number;
  lens_index: string;
  features: string[];
  reason: string;
}

export interface EyewearProduct {
  product_id: string;
  product_name: string;
  brand_name: string;
  brand_family: string;
  collection_group?: string | null;
  classification: "eyeframe" | "sunglasses";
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
  model_name?: string | null;
  bridge_mm?: number | null;
  frame_width_mm?: number | null;
  lens_width_mm?: number | null;
  temple_length_mm?: number | null;
  purchase_count: number;
  match_score: number;
  cohort_matches: number;
  cohort_note?: string | null;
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
  latency_ms: number;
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
}

export interface CustomerSample {
  customer_id: string;
  customer_name: string;
  customer_gender: string;
  age_years: number;
  zone: string;
  face_shape: FaceShape;
  skin_tone: string;
  face_proportion: FaceProportion;
  vision: string;
  astigmatism: string;
  sph_right: number;
  cyl_right: number;
  sph_left: number;
  cyl_left: number;
  pd_mm: number;
  pd_band: string;
  past_purchases: number;
}

export interface HealthInfo {
  status: string;
  products_indexed: number;
  purchases_indexed: number;
  embeddings_ready: boolean;
  chat_model: string;
  embed_model: string;
}
