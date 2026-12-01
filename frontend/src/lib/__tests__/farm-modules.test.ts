import { describe, expect, it } from "vitest";

import { can, DAIRY_ROLES, offRoles } from "@/lib/can";
import type { Capabilities } from "@/lib/frappe";
import { viewPermitted } from "@/lib/roles";

/** FARM-TYPE: the `can` map's farm modules. A beef farm leaves out the dairy
 *  screens, a dairy farm the beef ones; a map without the flags (a stale page)
 *  hides neither. Everything else on the map is granted, so only the module
 *  decides here. */
function farm(modules: { beef?: boolean; dairy?: boolean }): Capabilities {
  const yes = new Proxy({}, { get: () => true });
  return new Proxy({ ...modules } as Record<string, unknown>, {
    get: (target, key: string) =>
      key in target ? target[key] : key === "read" || key === "create" || key === "write" ? yes : true,
  }) as unknown as Capabilities;
}

const DAIRY_VIEWS = ["milking", "quality", "feed-quality", "drying-off", "production"] as const;
const BEEF_VIEWS = ["performance", "forecast", "paddocks", "shoats", "costs", "labour"] as const;
const SHARED_VIEWS = ["dashboard", "animals", "feeding", "calving", "service", "culling", "insurance", "settings"] as const;

describe("farm modules", () => {
  it("a beef farm hides the dairy screens and keeps the beef and shared ones", () => {
    const beef = farm({ beef: true, dairy: false });
    for (const v of DAIRY_VIEWS) expect(viewPermitted(v, beef), v).toBe(false);
    for (const v of BEEF_VIEWS) expect(viewPermitted(v, beef), v).toBe(true);
    for (const v of SHARED_VIEWS) expect(viewPermitted(v, beef), v).toBe(true);
  });

  it("a dairy farm hides the beef screens and keeps the dairy and shared ones", () => {
    const dairy = farm({ beef: false, dairy: true });
    for (const v of BEEF_VIEWS) expect(viewPermitted(v, dairy), v).toBe(false);
    for (const v of DAIRY_VIEWS) expect(viewPermitted(v, dairy), v).toBe(true);
    for (const v of SHARED_VIEWS) expect(viewPermitted(v, dairy), v).toBe(true);
  });

  it("a map without the flags hides neither module", () => {
    const stale = farm({});
    expect(can.module("beef", stale)).toBe(true);
    expect(can.module("dairy", stale)).toBe(true);
    for (const v of [...DAIRY_VIEWS, ...BEEF_VIEWS]) expect(viewPermitted(v, stale), v).toBe(true);
  });

  it("no map at all (a page from before the map) hides nothing", () => {
    expect(can.module("beef", null)).toBe(true);
    expect(can.module("dairy", null)).toBe(true);
  });

  it("reads each flag on its own", () => {
    expect(can.module("dairy", farm({ dairy: false }))).toBe(false);
    expect(can.module("beef", farm({ dairy: false }))).toBe(true);
    expect(can.module("beef", farm({ beef: false }))).toBe(false);
    expect(can.module("dairy", farm({ beef: false }))).toBe(true);
  });

  it("leaves the dairy roles out of role pickers on a beef farm only", () => {
    expect(offRoles(farm({ beef: true, dairy: false }))).toEqual(DAIRY_ROLES);
    expect(offRoles(farm({ beef: false, dairy: true }))).toEqual([]);
    expect(offRoles(null)).toEqual([]);
  });
});
