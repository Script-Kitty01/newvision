import { FaceLandmarker, FilesetResolver } from "@mediapipe/tasks-vision";
import type { CapturedSelfie, EyeAnchor } from "../types";

export interface NormalizedLandmark {
  x: number;
  y: number;
  z?: number;
}

let cachedLandmarkerPromise: Promise<FaceLandmarker> | null = null;

export async function getFaceLandmarker(): Promise<FaceLandmarker> {
  if (!cachedLandmarkerPromise) {
    cachedLandmarkerPromise = (async () => {
      const resolver = await FilesetResolver.forVisionTasks(
        "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.22-rc.20250304/wasm"
      );
      const modelAssetPath =
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";
      try {
        return await FaceLandmarker.createFromOptions(resolver, {
          baseOptions: { modelAssetPath, delegate: "GPU" },
          runningMode: "IMAGE",
          numFaces: 1,
        });
      } catch {
        return await FaceLandmarker.createFromOptions(resolver, {
          baseOptions: { modelAssetPath, delegate: "CPU" },
          runningMode: "IMAGE",
          numFaces: 1,
        });
      }
    })().catch((err) => {
      cachedLandmarkerPromise = null;
      throw err;
    });
  }
  return cachedLandmarkerPromise;
}

export function extractGeometry(
  landmarks: NormalizedLandmark[],
  width: number,
  height: number
): { metrics: Record<string, number>; anchor: EyeAnchor } {
  const px = (idx: number) => ({
    x: landmarks[idx].x * width,
    y: landmarks[idx].y * height,
  });
  const dist = (a: { x: number; y: number }, b: { x: number; y: number }) =>
    Math.hypot(a.x - b.x, a.y - b.y);

  // Canonical MediaPipe FaceMesh indices
  const foreheadTop = px(10);
  const chin = px(152);
  const leftCheek = px(234);
  const rightCheek = px(454);
  const leftForehead = px(54);
  const rightForehead = px(284);
  const leftJaw = px(172);
  const rightJaw = px(397);
  const leftEyeOuter = px(33);
  const rightEyeOuter = px(263);
  const sellion = px(168);
  const upperBridge = landmarks[6] ? px(6) : sellion;

  // Eyeglass bridge rests slightly below glabella (168), toward upper nasal bridge (6)
  const noseBridge = {
    x: sellion.x * 0.5 + upperBridge.x * 0.5,
    y: sellion.y * 0.55 + upperBridge.y * 0.45,
  };

  const faceLength = dist(foreheadTop, chin);
  const cheekWidth = Math.max(1, dist(leftCheek, rightCheek));
  const foreheadWidth = dist(leftForehead, rightForehead);
  const jawWidth = Math.max(1, dist(leftJaw, rightJaw));
  const outerEyeSpan = dist(leftEyeOuter, rightEyeOuter);

  // Estimate PD (adult human cheekbone width averages ~138mm; map eye-center ratio to 56-68mm)
  const ipdRatio = outerEyeSpan / cheekWidth;
  const estPd = Math.min(68, Math.max(56, Number((ipdRatio * 94).toFixed(1))));

  return {
    metrics: {
      length_to_width: Number((faceLength / cheekWidth).toFixed(3)),
      jaw_to_cheek: Number((jawWidth / cheekWidth).toFixed(3)),
      forehead_to_jaw: Number((foreheadWidth / jawWidth).toFixed(3)),
      estimated_pd_mm: estPd,
    },
    anchor: {
      leftEyeOuter,
      rightEyeOuter,
      noseBridge,
      faceWidthPx: cheekWidth,
    },
  };
}

export async function detectSelfieFromCanvas(
  canvas: HTMLCanvasElement,
  dataUrl: string
): Promise<{
  selfie: CapturedSelfie;
  metrics: Record<string, number>;
  landmarks: NormalizedLandmark[] | null;
}> {
  let metrics: Record<string, number> = {};
  let anchor: EyeAnchor | undefined;
  let landmarks: NormalizedLandmark[] | null = null;

  try {
    const landmarker = await getFaceLandmarker();
    const det = landmarker.detect(canvas);
    if (det.faceLandmarks && det.faceLandmarks.length > 0) {
      landmarks = det.faceLandmarks[0];
      const extracted = extractGeometry(landmarks, canvas.width, canvas.height);
      metrics = extracted.metrics;
      anchor = extracted.anchor;
    }
  } catch {
    // Graceful fallback when MediaPipe WASM/model cannot load
  }

  return {
    selfie: {
      dataUrl,
      width: canvas.width,
      height: canvas.height,
      anchor,
    },
    metrics,
    landmarks,
  };
}

export interface FrameCutout {
  canvas: HTMLCanvasElement;
  minX: number;
  minY: number;
  cropW: number;
  cropH: number;
}

const cutoutCache = new Map<string, FrameCutout>();

/**
 * Removes the white/light-gray studio background, folded temple arms visible behind
 * clear lenses, translucent nose-pad glare, and anti-aliased edge halos from a
 * front-facing studio eyewear photo so it composites realistically onto a face.
 */
export function extractFrameCutout(
  cacheKey: string,
  frameImg: HTMLImageElement,
  isSunglasses: boolean,
  frameType?: string
): FrameCutout | null {
  const ftLower = (frameType || "").toLowerCase();
  const fullKey = `v5::${cacheKey}::${isSunglasses ? "sun" : "opt"}::${ftLower}`;
  const cached = cutoutCache.get(fullKey);
  if (cached) return cached;

  const w = frameImg.naturalWidth || frameImg.width;
  const h = frameImg.naturalHeight || frameImg.height;
  if (!w || !h) return null;

  const off = document.createElement("canvas");
  off.width = w;
  off.height = h;
  const ctx = off.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;

  ctx.drawImage(frameImg, 0, 0, w, h);
  const imgData = ctx.getImageData(0, 0, w, h);
  const d = imgData.data;
  const total = w * h;

  // Estimate studio backdrop color from the 4 corners
  const cornerIdx = [
    0,
    (w - 1) * 4,
    (h - 1) * w * 4,
    ((h - 1) * w + (w - 1)) * 4,
  ];
  let bgR = 0;
  let bgG = 0;
  let bgB = 0;
  for (const ci of cornerIdx) {
    bgR += d[ci];
    bgG += d[ci + 1];
    bgB += d[ci + 2];
  }
  bgR /= 4;
  bgG /= 4;
  bgB /= 4;

  // Precompute luminance, chroma spread, color distance, and strict studio-white mask
  const lumaArr = new Float32Array(total);
  const satArr = new Uint8Array(total);
  const cdistArr = new Float32Array(total);
  const rawBg = new Uint8Array(total);
  let sealedFg = new Uint8Array(total);

  for (let p = 0; p < total; p++) {
    const i = p * 4;
    const r = d[i];
    const g = d[i + 1];
    const b = d[i + 2];
    const luma = 0.299 * r + 0.587 * g + 0.114 * b;
    lumaArr[p] = luma;
    const maxC = r > g ? (r > b ? r : b) : g > b ? g : b;
    const minC = r < g ? (r < b ? r : b) : g < b ? g : b;
    const sat = maxC - minC;
    satArr[p] = sat;
    const dr = r - bgR;
    const dg = g - bgG;
    const db = b - bgB;
    const cdist = Math.sqrt(dr * dr + dg * dg + db * db);
    cdistArr[p] = cdist;

    if (d[i + 3] < 20 || (luma >= 247 && sat < 12 && cdist <= 14)) {
      rawBg[p] = 1;
    } else {
      sealedFg[p] = 1;
    }
  }

  // 1. Watertight outer flood-fill: dilate foreground by 2px to seal tiny specular glints
  // on crystal/silver rims so outer backdrop can never leak into clear lens cavities
  let scratch = new Uint8Array(total);
  for (let step = 0; step < 2; step++) {
    scratch.set(sealedFg);
    for (let y = 0; y < h; y++) {
      const rowOff = y * w;
      for (let x = 0; x < w; x++) {
        const idx = rowOff + x;
        if (sealedFg[idx]) {
          if (x > 0) scratch[idx - 1] = 1;
          if (x + 1 < w) scratch[idx + 1] = 1;
          if (y > 0) scratch[idx - w] = 1;
          if (y + 1 < h) scratch[idx + w] = 1;
        }
      }
    }
    const tmp = sealedFg;
    sealedFg = scratch;
    scratch = tmp;
  }

  const isBg = new Uint8Array(total);
  const queue = new Int32Array(total);
  let qHead = 0;
  let qTail = 0;

  const enqueueOuter = (x: number, y: number) => {
    const idx = y * w + x;
    if (isBg[idx] || sealedFg[idx]) return;
    isBg[idx] = 1;
    queue[qTail++] = idx;
  };

  for (let x = 0; x < w; x++) {
    enqueueOuter(x, 0);
    enqueueOuter(x, h - 1);
  }
  for (let y = 1; y < h - 1; y++) {
    enqueueOuter(0, y);
    enqueueOuter(w - 1, y);
  }

  while (qHead < qTail) {
    const idx = queue[qHead++];
    const x = idx % w;
    const y = (idx - x) / w;
    if (x > 0) enqueueOuter(x - 1, y);
    if (x + 1 < w) enqueueOuter(x + 1, y);
    if (y > 0) enqueueOuter(x, y - 1);
    if (y + 1 < h) enqueueOuter(x, y + 1);
  }

  // Expand outer background back by 3px strictly into rawBg pixels to restore exact contour
  for (let step = 0; step < 3; step++) {
    scratch.fill(0);
    for (let y = 0; y < h; y++) {
      const rowOff = y * w;
      for (let x = 0; x < w; x++) {
        const idx = rowOff + x;
        if (isBg[idx] !== 0 || !rawBg[idx]) continue;
        if (
          (x > 0 && isBg[idx - 1] === 1) ||
          (x + 1 < w && isBg[idx + 1] === 1) ||
          (y > 0 && isBg[idx - w] === 1) ||
          (y + 1 < h && isBg[idx + w] === 1)
        ) {
          scratch[idx] = 1;
        }
      }
    }
    for (let p = 0; p < total; p++) {
      if (scratch[p]) isBg[p] = 1;
    }
  }

  // Measure luminance distribution of non-white frame pixels via fast 256-bin histogram
  const lumaHist = new Int32Array(256);
  let nonWhiteCount = 0;
  let minX = w;
  let minY = h;
  let maxX = 0;
  let maxY = 0;

  for (let y = 0; y < h; y++) {
    const rowOff = y * w;
    for (let x = 0; x < w; x++) {
      const idx = rowOff + x;
      if (isBg[idx] === 0) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        if (!rawBg[idx]) {
          const bin = Math.max(0, Math.min(255, Math.round(lumaArr[idx])));
          lumaHist[bin]++;
          nonWhiteCount++;
        }
      }
    }
  }

  if (maxX <= minX || maxY <= minY || nonWhiteCount === 0) {
    return null;
  }

  const percentile = (frac: number): number => {
    const target = Math.floor(nonWhiteCount * frac);
    let acc = 0;
    for (let b = 0; b < 256; b++) {
      acc += lumaHist[b];
      if (acc >= target) return b;
    }
    return 255;
  };
  const p25Luma = percentile(0.25);
  const p50Luma = percentile(0.5);
  const isClearFrame = !isSunglasses && p50Luma >= 205 && p25Luma >= 165;
  const isDarkFrame = !isSunglasses && p50Luma < 145;

  const cropW = maxX - minX + 1;
  const cropH = maxY - minY + 1;
  const minLensArea = Math.max(80, Math.round(cropW * cropH * 0.006));

  // 2. Clear enclosed studio-white lens interiors
  const isLensPixel = (pIdx: number): boolean => {
    if (d[pIdx * 4 + 3] < 20) return true;
    if (isDarkFrame) {
      return lumaArr[pIdx] >= 220 && satArr[pIdx] < 22 && cdistArr[pIdx] <= 42;
    }
    return lumaArr[pIdx] >= 245 && satArr[pIdx] < 14 && cdistArr[pIdx] <= 16;
  };

  const visited = new Uint8Array(total);
  const compQueue = new Int32Array(total);

  for (let y = minY; y <= maxY; y++) {
    for (let x = minX; x <= maxX; x++) {
      const start = y * w + x;
      if (isBg[start] || visited[start] || !isLensPixel(start)) continue;

      let cHead = 0;
      let cTail = 0;
      visited[start] = 1;
      compQueue[cTail++] = start;

      while (cHead < cTail) {
        const idx = compQueue[cHead++];
        const cx = idx % w;
        const cy = (idx - cx) / w;
        if (cx > minX) {
          const n = idx - 1;
          if (!isBg[n] && !visited[n] && isLensPixel(n)) {
            visited[n] = 1;
            compQueue[cTail++] = n;
          }
        }
        if (cx < maxX) {
          const n = idx + 1;
          if (!isBg[n] && !visited[n] && isLensPixel(n)) {
            visited[n] = 1;
            compQueue[cTail++] = n;
          }
        }
        if (cy > minY) {
          const n = idx - w;
          if (!isBg[n] && !visited[n] && isLensPixel(n)) {
            visited[n] = 1;
            compQueue[cTail++] = n;
          }
        }
        if (cy < maxY) {
          const n = idx + w;
          if (!isBg[n] && !visited[n] && isLensPixel(n)) {
            visited[n] = 1;
            compQueue[cTail++] = n;
          }
        }
      }

      if (cTail >= minLensArea) {
        for (let k = 0; k < cTail; k++) {
          isBg[compQueue[k]] = 2; // 2 = enclosed lens opening
        }
      }
    }
  }

  // 3. For optical frames, remove folded temple arms BEFORE any shadow/halo cleanup
  if (!isSunglasses) {
    const fgDist = new Int32Array(total);
    fgDist.fill(9999);
    let dHead = 0;
    let dTail = 0;

    for (let y = minY; y <= maxY; y++) {
      const rowOff = y * w;
      for (let x = minX; x <= maxX; x++) {
        const idx = rowOff + x;
        if (isBg[idx] !== 0) continue;
        if (
          (y > 0 && isBg[idx - w] === 1) ||
          (y + 1 < h && isBg[idx + w] === 1) ||
          (x > 0 && isBg[idx - 1] === 1) ||
          (x + 1 < w && isBg[idx + 1] === 1)
        ) {
          fgDist[idx] = 1;
          queue[dTail++] = idx;
        }
      }
    }

    while (dHead < dTail) {
      const idx = queue[dHead++];
      const nd = fgDist[idx] + 1;
      const cx = idx % w;
      const cy = (idx - cx) / w;
      if (cx > minX) {
        const n = idx - 1;
        if (isBg[n] === 0 && fgDist[n] > nd) {
          fgDist[n] = nd;
          queue[dTail++] = n;
        }
      }
      if (cx < maxX) {
        const n = idx + 1;
        if (isBg[n] === 0 && fgDist[n] > nd) {
          fgDist[n] = nd;
          queue[dTail++] = n;
        }
      }
      if (cy > minY) {
        const n = idx - w;
        if (isBg[n] === 0 && fgDist[n] > nd) {
          fgDist[n] = nd;
          queue[dTail++] = n;
        }
      }
      if (cy < maxY) {
        const n = idx + w;
        if (isBg[n] === 0 && fgDist[n] > nd) {
          fgDist[n] = nd;
          queue[dTail++] = n;
        }
      }
    }

    // Sample bottom-rim thickness across 6 vertical slices (uncontaminated by folded temples)
    const sliceFracs = [0.2, 0.25, 0.3, 0.7, 0.75, 0.8];
    const bottomThicknesses: number[] = [];
    const midY = minY + Math.floor(cropH * 0.55);
    const maxRimCap = Math.floor(cropH * 0.28);

    for (const frac of sliceFracs) {
      const sx = minX + Math.floor(cropW * frac);
      let y = maxY;
      let found = 0;
      let bestSmall = 0;
      while (y >= midY) {
        if (isBg[y * w + sx] === 0) {
          let run = 0;
          while (y >= midY && isBg[y * w + sx] === 0 && run < maxRimCap) {
            run++;
            y--;
          }
          if (run >= 3) {
            found = run;
            break;
          }
          if (run > bestSmall) bestSmall = run;
        } else {
          y--;
        }
      }
      if (found > 0) bottomThicknesses.push(found);
      else if (bestSmall > 0) bottomThicknesses.push(bestSmall);
    }

    bottomThicknesses.sort((a, b) => a - b);
    const medBot =
      bottomThicknesses.length > 0
        ? bottomThicknesses[Math.floor(bottomThicknesses.length / 2)]
        : 10;

    const isRimless = ftLower.includes("rimless");
    const isHalfOrRimless =
      isRimless || ftLower.includes("half") || bottomThicknesses.length < 3;

    const bridgeLeft = minX + Math.floor(cropW * 0.415);
    const bridgeRight = minX + Math.floor(cropW * 0.585);
    const topBrowY = minY + Math.floor(cropH * 0.16);

    if (isHalfOrRimless) {
      const hingeMargin = Math.floor(cropW * 0.068);
      const maxTopD = Math.max(12, Math.floor(cropH * 0.075));
      const topLimitY = minY + Math.floor(cropH * 0.22);
      const hingeLimitY = minY + Math.floor(cropH * 0.55);
      const botLimitY = maxY - Math.floor(cropH * 0.12);
      const botKeepD = Math.max(7, Math.floor(medBot * 1.35));
      const midKeepD = Math.max(6, Math.floor(medBot * 1.2));

      for (let y = minY; y <= maxY; y++) {
        const rowOff = y * w;
        for (let x = minX; x <= maxX; x++) {
          const idx = rowOff + x;
          if (isBg[idx] !== 0) continue;
          if (x >= bridgeLeft && x <= bridgeRight) continue;
          const inOuterHinge = x <= minX + hingeMargin || x >= maxX - hingeMargin;
          if (isRimless) {
            if (!inOuterHinge) isBg[idx] = 2;
          } else if (y <= topLimitY) {
            if (fgDist[idx] > maxTopD) isBg[idx] = 2;
          } else if (inOuterHinge && y <= hingeLimitY) {
            if (fgDist[idx] > maxTopD) isBg[idx] = 2;
          } else if (y >= botLimitY) {
            if (fgDist[idx] > botKeepD) isBg[idx] = 2;
          } else if (fgDist[idx] > midKeepD) {
            isBg[idx] = 2;
          }
        }
      }
    } else {
      const maxKeep = Math.max(9, Math.round(medBot * 1.25 + 3));
      const maxKeepTop = Math.max(12, Math.round(medBot * 1.45 + 4));
      for (let y = minY; y <= maxY; y++) {
        const rowOff = y * w;
        const limit = y <= topBrowY ? maxKeepTop : maxKeep;
        for (let x = minX; x <= maxX; x++) {
          const idx = rowOff + x;
          if (isBg[idx] !== 0) continue;
          if (x >= bridgeLeft && x <= bridgeRight) continue;
          if (fgDist[idx] > limit) {
            isBg[idx] = 2;
          }
        }
      }
    }

    // 4. AFTER temple removal: strip faint tabletop shadow strictly on dark opaque frames
    if (isDarkFrame) {
      let sHead = 0;
      let sTail = 0;
      const isShadow = (pIdx: number): boolean =>
        lumaArr[pIdx] >= 202 && satArr[pIdx] < 24 && cdistArr[pIdx] <= 60;

      for (let y = minY; y <= maxY; y++) {
        const rowOff = y * w;
        for (let x = minX; x <= maxX; x++) {
          const idx = rowOff + x;
          if (isBg[idx] === 0 && isShadow(idx)) {
            if (
              (y > 0 && isBg[idx - w] === 1) ||
              (y + 1 < h && isBg[idx + w] === 1) ||
              (x > 0 && isBg[idx - 1] === 1) ||
              (x + 1 < w && isBg[idx + 1] === 1)
            ) {
              isBg[idx] = 1;
              queue[sTail++] = idx;
            }
          }
        }
      }
      while (sHead < sTail) {
        const idx = queue[sHead++];
        const cx = idx % w;
        const cy = (idx - cx) / w;
        if (cx > minX) {
          const n = idx - 1;
          if (isBg[n] === 0 && isShadow(n)) {
            isBg[n] = 1;
            queue[sTail++] = n;
          }
        }
        if (cx < maxX) {
          const n = idx + 1;
          if (isBg[n] === 0 && isShadow(n)) {
            isBg[n] = 1;
            queue[sTail++] = n;
          }
        }
        if (cy > minY) {
          const n = idx - w;
          if (isBg[n] === 0 && isShadow(n)) {
            isBg[n] = 1;
            queue[sTail++] = n;
          }
        }
        if (cy < maxY) {
          const n = idx + w;
          if (isBg[n] === 0 && isShadow(n)) {
            isBg[n] = 1;
            queue[sTail++] = n;
          }
        }
      }
    }

    // 5. Clear bright translucent nose-pad glare on non-clear frames
    if (!isClearFrame) {
      const npLeft = minX + Math.floor(cropW * 0.37);
      const npRight = minX + Math.floor(cropW * 0.63);
      const npTop = minY + Math.floor(cropH * 0.3);
      const npLumaThresh = isDarkFrame ? 160 : 210;
      for (let y = npTop; y <= maxY; y++) {
        const rowOff = y * w;
        for (let x = npLeft; x <= npRight; x++) {
          const idx = rowOff + x;
          if (isBg[idx] === 0 && lumaArr[idx] > npLumaThresh && satArr[idx] < 22) {
            isBg[idx] = 1;
          }
        }
      }
    }
  }

  // 6. Apply alpha, subtle optical glass sheen, crystal translucency, or edge decontamination
  const lensAlpha = isSunglasses ? 20 : 7;
  const ring1 = new Uint8Array(total);

  for (let y = 0; y < h; y++) {
    const rowOff = y * w;
    for (let x = 0; x < w; x++) {
      const idx = rowOff + x;
      const i = idx * 4;
      if (isBg[idx] === 1) {
        d[i + 3] = 0;
      } else if (isBg[idx] === 2) {
        d[i] = 225;
        d[i + 1] = 236;
        d[i + 2] = 250;
        d[i + 3] = lensAlpha;
      } else {
        const touchesTrans =
          (x > 0 && isBg[idx - 1] > 0) ||
          (x + 1 < w && isBg[idx + 1] > 0) ||
          (y > 0 && isBg[idx - w] > 0) ||
          (y + 1 < h && isBg[idx + w] > 0);
        if (touchesTrans) ring1[idx] = 1;

        if (isClearFrame) {
          // Glossy crystal-acetate optical translucency on skin (avoids chalky white rim)
          const luma = lumaArr[idx];
          const darkness = Math.max(0, Math.min(1, (255 - luma) / 110));
          const chroma = Math.max(0, Math.min(1, satArr[idx] / 55));
          const strength = darkness > chroma ? darkness : chroma;
          const crystalAlpha = Math.max(0, Math.min(1, 0.28 + strength * 0.72)) * 255;
          const effA = Math.max(0.35, crystalAlpha / 255);
          const denom = 0.45 + 0.55 * effA;
          const whiteSub = 255 * (1 - effA) * 0.55;
          d[i] = Math.max(0, Math.min(255, Math.round((d[i] - whiteSub) / denom)));
          d[i + 1] = Math.max(0, Math.min(255, Math.round((d[i + 1] - whiteSub) / denom)));
          d[i + 2] = Math.max(0, Math.min(255, Math.round((d[i + 2] - whiteSub) / denom)));
          d[i + 3] = Math.min(d[i + 3], Math.round(crystalAlpha));
          if (touchesTrans && satArr[idx] < 14 && luma > 235) {
            const t = Math.max(0, Math.min(1, (249 - luma) / 14));
            d[i + 3] = Math.min(d[i + 3], Math.round(t * 255));
          }
        }
      }
    }
  }

  if (!isClearFrame) {
    const r1Lo = isDarkFrame || isSunglasses ? 145 : 195;
    const r1Hi = isDarkFrame || isSunglasses ? 208 : 240;
    const r2Lo = isDarkFrame || isSunglasses ? 175 : 218;
    const r2Hi = isDarkFrame || isSunglasses ? 222 : 246;

    for (let y = 0; y < h; y++) {
      const rowOff = y * w;
      for (let x = 0; x < w; x++) {
        const idx = rowOff + x;
        if (isBg[idx] !== 0) continue;
        const luma = lumaArr[idx];
        if (satArr[idx] >= 26) continue;
        if (ring1[idx]) {
          if (luma > r1Lo) {
            const t = Math.max(0, Math.min(1, (r1Hi - luma) / (r1Hi - r1Lo)));
            const i = idx * 4;
            d[i + 3] = Math.min(d[i + 3], Math.round(t * 255));
          }
        } else {
          const touchesRing1 =
            (x > 0 && ring1[idx - 1] === 1) ||
            (x + 1 < w && ring1[idx + 1] === 1) ||
            (y > 0 && ring1[idx - w] === 1) ||
            (y + 1 < h && ring1[idx + w] === 1);
          if (touchesRing1 && luma > r2Lo) {
            const t = Math.max(0, Math.min(1, (r2Hi - luma) / (r2Hi - r2Lo)));
            const i = idx * 4;
            d[i + 3] = Math.min(d[i + 3], Math.round(t * 255));
          }
        }
      }
    }
  }

  ctx.putImageData(imgData, 0, 0);

  // 7. Recompute tight crop bounds on final visible frame pixels
  let finalMinX = w;
  let finalMinY = h;
  let finalMaxX = 0;
  let finalMaxY = 0;
  for (let y = minY; y <= maxY; y++) {
    const rowOff = y * w;
    for (let x = minX; x <= maxX; x++) {
      if (d[(rowOff + x) * 4 + 3] > 28) {
        if (x < finalMinX) finalMinX = x;
        if (x > finalMaxX) finalMaxX = x;
        if (y < finalMinY) finalMinY = y;
        if (y > finalMaxY) finalMaxY = y;
      }
    }
  }

  const outMinX = finalMaxX > finalMinX ? finalMinX : minX;
  const outMinY = finalMaxY > finalMinY ? finalMinY : minY;
  const outCropW = finalMaxX > finalMinX ? finalMaxX - finalMinX + 1 : cropW;
  const outCropH = finalMaxY > finalMinY ? finalMaxY - finalMinY + 1 : cropH;

  const result: FrameCutout = {
    canvas: off,
    minX: outMinX,
    minY: outMinY,
    cropW: outCropW,
    cropH: outCropH,
  };
  if (cutoutCache.size > 40) {
    const firstKey = cutoutCache.keys().next().value;
    if (firstKey) cutoutCache.delete(firstKey);
  }
  cutoutCache.set(fullKey, result);
  return result;
}
