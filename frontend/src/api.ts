import type {
  ChatResponse,
  FaceFitProfile,
  HealthInfo,
  PrescriptionProfile,
  RxParseResponse,
  ShoppingMode,
  TraceStep,
  VerifiedCart,
} from "./types";

const API_BASE = "";

export async function fetchHealth(): Promise<HealthInfo> {
  const res = await fetch(`${API_BASE}/api/health`);
  if (!res.ok) throw new Error("Health check failed");
  return res.json();
}

export async function analyzeFace(params: {
  image_base64?: string;
  geometry_metrics: Record<string, number>;
  gender_hint?: string;
  vision_hint?: string;
}): Promise<FaceFitProfile> {
  const res = await fetch(`${API_BASE}/api/face/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  if (!res.ok) throw new Error("Face analysis failed");
  return res.json();
}

export async function syncSessionFaceProfile(
  sessionId: string,
  profile: FaceFitProfile | null
): Promise<VerifiedCart> {
  const res = await fetch(
    `${API_BASE}/api/face/profile/${encodeURIComponent(sessionId)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(profile),
    }
  );
  if (!res.ok) throw new Error("Failed to sync face profile");
  return res.json();
}

export async function parsePrescriptionImage(params: {
  image_base64: string;
  existing_pd_mm?: number | null;
}): Promise<RxParseResponse> {
  const res = await fetch(`${API_BASE}/api/rx/parse`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  if (!res.ok) throw new Error("Prescription scan failed");
  return res.json();
}

export async function validatePrescription(
  rx: PrescriptionProfile
): Promise<RxParseResponse> {
  const res = await fetch(`${API_BASE}/api/rx/validate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(rx),
  });
  if (!res.ok) throw new Error("Prescription validation failed");
  return res.json();
}

export async function syncSessionPrescription(
  sessionId: string,
  prescription: PrescriptionProfile | null
): Promise<VerifiedCart> {
  const res = await fetch(
    `${API_BASE}/api/rx/profile/${encodeURIComponent(sessionId)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(prescription),
    }
  );
  if (!res.ok) throw new Error("Failed to sync prescription");
  return res.json();
}

export async function updateCartLineLens(
  sessionId: string,
  cartLineId: string,
  lensCode: string
): Promise<VerifiedCart> {
  const res = await fetch(`${API_BASE}/api/cart/lens`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      cart_line_id: cartLineId,
      lens_code: lensCode,
    }),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => "");
    throw new Error(errText || "Failed to update lens package");
  }
  return res.json();
}

export async function streamChatTurn(
  params: {
    session_id: string;
    message: string;
    mode?: ShoppingMode;
    face_profile?: FaceFitProfile | null;
    prescription?: PrescriptionProfile | null;
  },
  callbacks: {
    onStatus?: (message: string) => void;
    onTrace?: (step: TraceStep) => void;
  }
): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  if (!res.ok || !res.body) {
    throw new Error(`Chat request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult: ChatResponse | null = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";

    for (const chunk of parts) {
      const line = chunk
        .split("\n")
        .find((l) => l.startsWith("data: "));
      if (!line) continue;
      const evt = JSON.parse(line.slice(6));
      if (evt.type === "status" && callbacks.onStatus) {
        callbacks.onStatus(evt.message);
      } else if (evt.type === "trace" && callbacks.onTrace) {
        callbacks.onTrace(evt.step);
      } else if (evt.type === "result") {
        finalResult = evt.payload as ChatResponse;
      } else if (evt.type === "error") {
        throw new Error(evt.message || "Agent error");
      }
    }
  }

  if (!finalResult) {
    throw new Error("Stream ended without a response payload");
  }
  return finalResult;
}

export async function addCartItem(
  sessionId: string,
  productId: string,
  slotLabel?: string
): Promise<VerifiedCart> {
  const res = await fetch(`${API_BASE}/api/cart/add`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      product_id: productId,
      slot_label: slotLabel,
      quantity: 1,
    }),
  });
  if (!res.ok) throw new Error("Failed to add item to cart");
  return res.json();
}

export async function updateCartQuantity(
  sessionId: string,
  cartLineId: string,
  quantity: number
): Promise<VerifiedCart> {
  const res = await fetch(`${API_BASE}/api/cart/quantity`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      cart_line_id: cartLineId,
      quantity,
    }),
  });
  if (!res.ok) throw new Error("Failed to update item quantity");
  return res.json();
}

export async function swapCartItem(
  sessionId: string,
  cartLineId: string,
  newProductId: string
): Promise<VerifiedCart> {
  const res = await fetch(`${API_BASE}/api/cart/swap`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      cart_line_id: cartLineId,
      new_product_id: newProductId,
    }),
  });
  if (!res.ok) throw new Error("Failed to swap item");
  return res.json();
}

export async function removeCartItem(
  sessionId: string,
  cartLineId: string
): Promise<VerifiedCart> {
  const res = await fetch(`${API_BASE}/api/cart/remove`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      cart_line_id: cartLineId,
    }),
  });
  if (!res.ok) throw new Error("Failed to remove item");
  return res.json();
}

export async function clearCart(sessionId: string): Promise<VerifiedCart> {
  const res = await fetch(
    `${API_BASE}/api/cart/clear/${encodeURIComponent(sessionId)}`,
    { method: "POST" }
  );
  if (!res.ok) throw new Error("Failed to clear cart");
  return res.json();
}

export function getProxiedImageUrl(imageUrl: string): string {
  return `${API_BASE}/api/image-proxy?url=${encodeURIComponent(imageUrl)}`;
}

const _tryOnFrontCache = new Map<string, Promise<import("./types").TryOnFrontResponse>>();

export function generateTryOnFront(
  product: import("./types").EyewearProduct
): Promise<import("./types").TryOnFrontResponse> {
  const cacheKey = `${product.product_id}::${product.image_url}`;
  const existing = _tryOnFrontCache.get(cacheKey);
  if (existing) return existing;

  const promise = fetch(`${API_BASE}/api/tryon/generate-front`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      product_id: product.product_id,
      product_name: product.product_name,
      brand_name: product.brand_name,
      classification: product.classification,
      frame_shape: product.frame_shape,
      frame_type: product.frame_type,
      frame_material: product.frame_material,
      frame_color: product.frame_color,
      image_url: product.image_url,
      side_image_url: product.side_image_url ?? null,
    }),
  })
    .then(async (res) => {
      if (!res.ok) {
        throw new Error(`Front overlay generation failed (${res.status})`);
      }
      return (await res.json()) as import("./types").TryOnFrontResponse;
    })
    .catch((err) => {
      _tryOnFrontCache.delete(cacheKey);
      throw err;
    });

  _tryOnFrontCache.set(cacheKey, promise);
  return promise;
}

export async function transcribeVoiceAudio(
  pcmBuffer: ArrayBuffer,
  sampleRate = 16000
): Promise<{ transcript: string; duration_ms: number; engine: string }> {
  const res = await fetch(
    `${API_BASE}/api/voice/transcribe?sample_rate=${sampleRate}&language_code=en-IN`,
    {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: pcmBuffer,
    }
  );
  if (!res.ok) {
    const errText = await res.text().catch(() => "");
    throw new Error(errText || `Transcription failed (${res.status})`);
  }
  return res.json();
}
