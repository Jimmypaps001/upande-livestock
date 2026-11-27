import { call } from "@/lib/frappe";

/**
 * An animal's finances and milk over time. Both are DERIVED today: milk income
 * and a herd's costs are shared among the animals, and each figure says so;
 * what was recorded against this animal alone is ACTUAL. A milk point says
 * whether it is derived (herd yield over cows milked) or actual (the cow's own
 * weighed yield), so per-cow records can replace derived ones with no UI change.
 */

const FINANCES = "upande_livestock.serverscripts.animals.animal_finances.animal_finances";
const MILK = "upande_livestock.serverscripts.animals.animal_milk_yield.animal_milk_yield";

export type Basis = "Actual" | "Derived";
export type MoneyLine = { date: string; amount: number; kind: Basis; label: string; ref?: string; type: "income" | "cost"; category?: string };
export type AnimalFinances = {
  animal: string;
  herd: string | null;
  head_count: number;
  earns_milk_income: boolean;
  days: number;
  currency: string | null;
  totals: {
    income: number; cost: number; net: number; actual_cost: number; derived_cost: number;
    derived_income: number; milk_kg: number; cost_per_day: number; income_per_day: number;
  };
  by_day: { date: string; income: number; cost: number; milk_kg: number }[];
  by_category: { category: string; kind: Basis; amount: number }[];
  lines: MoneyLine[];
};
export type MilkPoint = { date: string; kg: number; source: "derived" | "actual" };
export type AnimalMilk = { animal: string; herd: string | null; milked: boolean; derived_only: boolean; points: MilkPoint[] };

export const PERIODS = [
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "Year" },
] as const;

export function range(days: number, today: Date = new Date()) {
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const from = new Date(today);
  from.setDate(from.getDate() - (days - 1));
  return { from_date: iso(from), to_date: iso(today) };
}

export const getAnimalFinances = (animal: string, days: number) => call<AnimalFinances>(FINANCES, { animal, ...range(days) });
export const getAnimalMilk = (animal: string, days: number) => call<AnimalMilk>(MILK, { animal, ...range(days) });
