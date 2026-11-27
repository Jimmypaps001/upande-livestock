import { call } from "@/lib/frappe";

/**
 * Feeding colostrum to calves picked one by one.
 *
 * `feed_milk_options` answers what the colostrum store holds and which young
 * calves can be fed; `feed_calf_milk` posts the issue and one Feeding record per
 * calf. The quantity helpers here only preview the split: the server is the
 * authority and rounds the same way (the last calf takes the rounding).
 */

const OPTIONS = "upande_livestock.serverscripts.feeding.feed_milk_options.feed_milk_options";
const FEED = "upande_livestock.serverscripts.feeding.feed_calf_milk.feed_calf_milk";

export type MilkKind = { key: string; item: string | null; warehouse: string | null; stock_kg: number; ready: boolean; uom?: string };
export type Calf = {
  id: string;
  label: string;
  name: string;
  herd: string;
  herd_label: string;
  sex: string | null;
  age_days: number | null;
  weight_kg: number | null;
  suggested_kg: Record<string, number>;
};
export type FeedMilkOptions = { kinds: MilkKind[]; calves: Calf[]; herds: { name: string; label: string }[] };
export type QuantityMode = "each" | "total" | "weight";
export type FeedMilkResult = {
  kind: string;
  calves: number;
  total_kg: number;
  per_animal: { animal: string; qty: number }[];
  stock_entries: string[];
  events: string[];
};

export const feedMilkOptions = () => call<FeedMilkOptions>(OPTIONS, {});
export const feedCalfMilk = (payload: Record<string, unknown>) => call<FeedMilkResult>(FEED, { payload });

const round3 = (v: number) => Math.round(v * 1000) / 1000;

/** kg each picked calf is given for the chosen mode; null when the mode cannot say (a calf with no weight). */
export function previewQuantities(
  picked: Calf[],
  mode: QuantityMode,
  amount: number,
  kind = "Colostrum",
): Record<string, number> | null {
  if (!picked.length || !(amount > 0 || mode === "weight")) return null;
  if (mode === "each") return Object.fromEntries(picked.map((c) => [c.id, round3(amount)]));
  if (mode === "weight") {
    const out: Record<string, number> = {};
    for (const c of picked) {
      const q = c.suggested_kg[kind];
      if (!q) return null;
      out[c.id] = q;
    }
    return out;
  }
  const share = round3(amount / picked.length);
  const out = Object.fromEntries(picked.map((c) => [c.id, share]));
  out[picked[picked.length - 1].id] = round3(amount - share * (picked.length - 1));
  return out;
}

export const ageLabel = (days: number | null) => (days == null ? "—" : days < 14 ? `${days} d` : `${Math.round(days / 7)} wk`);
