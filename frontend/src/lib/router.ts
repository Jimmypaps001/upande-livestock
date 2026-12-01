import { useCallback, useEffect, useState } from "react";

/**
 * Hash routing — one segment, one surface: `#/feeding`, `#/animals`.
 *
 * A hash router rather than a history one because the page is served by Frappe
 * at a single route (/livestock_app); a path router would need a server-side
 * catch-all that does not exist.
 */

export const VIEWS = [
  "dashboard",
  "animals",
  "herds",
  "quality",
  "events",
  "health",
  "production",
  "reports",
  "feeding",
  "concentrate",
  "stock",
  "rations",
  "feed-report",
  "ration-editor",
  "procurement",
  "milking",
  "movement",
  "drying-off",
  "calving",
  "service",
  "diagnosis",
  "husbandry",
  "abortion",
  "heat",
  "weight",
  "performance",
  "forecast",
  "check-up",
  "treatment",
  "health-case",
  "culling",
  "approvals",
  "settings",
  "notifications",
  "transactions",
  "feed-quality",
  "vets",
  "sires",
  "insurance",
] as const;

export type View = (typeof VIEWS)[number];

const KNOWN: ReadonlySet<string> = new Set<string>(VIEWS);

/** Feeding is the surface this frontend actually implements, so it is where an
 *  unrecognised or empty hash lands. */
export const DEFAULT_VIEW: View = "feeding";

export function isView(v: string): v is View {
  return KNOWN.has(v);
}

/** Last week's screens, folded into the Culling page's claims flow: an old bookmark lands there. */
const MOVED: Record<string, View> = { claims: "culling", "loss-scenarios": "culling" };

function parseHash(): View {
  const raw = (window.location.hash || "").replace(/^#\/?/, "");
  const first = (raw.split("?")[0].split("/").filter(Boolean)[0] || "").toLowerCase();
  if (MOVED[first]) return MOVED[first];
  return first && isView(first) ? (first as View) : DEFAULT_VIEW;
}

export function routeHash(view: View): string {
  return `#/${view}`;
}

export function useRoute(): [View, (next: View) => void] {
  const [view, setView] = useState<View>(parseHash);

  useEffect(() => {
    const onChange = () => setView(parseHash());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  const navigate = useCallback((next: View) => {
    const h = routeHash(next);
    if (window.location.hash !== h) window.location.hash = h;
  }, []);

  return [view, navigate];
}
