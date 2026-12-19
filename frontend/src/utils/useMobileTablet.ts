import { useEffect, useState } from "react";

const MOBILE_TABLET_QUERY = "(max-width: 1023px), (hover: none) and (pointer: coarse)";
const TOUCH_DEVICE_QUERY = "(hover: none) and (pointer: coarse)";

function subscribeMediaQuery(query: string): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia(query).matches;
}

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState<boolean>(() => subscribeMediaQuery(query));

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mq = window.matchMedia(query);
    const update = () => setMatches(mq.matches);
    update();

    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", update);
      return () => mq.removeEventListener("change", update);
    }
    mq.addListener(update);
    return () => mq.removeListener(update);
  }, [query]);

  return matches;
}

/** True on phones, portrait iPads (<1024px), and landscape iPads (coarse touch pointer). False on PC/desktop. */
export function useIsMobileOrTablet(): boolean {
  return useMediaQuery(MOBILE_TABLET_QUERY);
}

/** True on touch-primary devices (phones and iPads in any orientation). False on mouse/trackpad PCs. */
export function useIsTouchDevice(): boolean {
  return useMediaQuery(TOUCH_DEVICE_QUERY);
}
