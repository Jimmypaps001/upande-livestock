import { call } from "@/lib/frappe";

/** Insurance cover entered through Upande Asset's Insurance Policy (serverscripts/animals). */
const A = "upande_livestock.serverscripts.animals";

export interface PolicyDocument {
  name: string;
  url: string;
  private: boolean;
  kind: "pdf" | "image";
}

export interface CoverCurrent {
  policy: string;
  policyNumber: string | null;
  insurer: string | null;
  policyType: string | null;
  start: string;
  end: string;
  status: string;
  sumInsured: number | null;
  premium: number;
  levies: number;
  totalPremium: number;
  deductible: number;
  notes: string;
  premiumLocked: boolean;
  animalsOnPolicy: number;
  document: PolicyDocument | null;
}

export interface CoverForm {
  available: boolean;
  asset: string | null;
  state: string;
  current: CoverCurrent | null;
  policyTypes: string[];
  defaultType: string | null;
  insurers: string[];
}

export interface CoverInput {
  policy_number?: string;
  insurer?: string;
  policy_type?: string;
  start?: string;
  end?: string;
  sum_insured?: number;
  premium?: number;
  deductible?: number;
  notes?: string;
  file?: { name: string; content: string };
}

export function getCoverForm(animal: string) {
  return call<CoverForm>(`${A}.animal_cover_form.animal_cover_form`, { payload: { animal } });
}

/** New policy over `animals`, or (with `policy` and one `animal`) a change to its details. */
export function saveAnimalCover(p: CoverInput & { animals?: string[]; animal?: string; policy?: string }) {
  return call<{ policy: string; document: PolicyDocument | null }>(`${A}.save_animal_cover.save_animal_cover`, { payload: p });
}

export type InsuranceState = "insured" | "expiring" | "expired" | "none" | "no_asset";

export interface InsuranceRow {
  id: string;
  name: string;
  sex: string | null;
  herd: string;
  retired: boolean;
  asset: string | null;
  state: InsuranceState;
  policy: string | null;
  policyNumber: string | null;
  insurer: string | null;
  start: string | null;
  end: string | null;
  daysLeft: number | null;
  sumInsured: number | null;
  document: PolicyDocument | null;
  claims: number;
  claimedAmount: number;
}

export interface InsuranceStats {
  insured: number;
  notInsured: number;
  noAsset: number;
  expiring: number;
  claimsOpen: number;
  claimsSettled: number;
  claimedAmount: number;
  receivedAmount: number;
  premiums: number;
  policies: number;
  expiringDays: number;
}

export function getInsuranceOverview() {
  return call<{ available: boolean; stats: InsuranceStats; rows: InsuranceRow[] }>(`${A}.insurance_overview.insurance_overview`, {});
}

/** File -> base64 (no data: prefix), for save_animal_cover. */
export function readFileBase64(file: File): Promise<{ name: string; content: string }> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve({ name: file.name, content: String(r.result).split(",").pop() ?? "" });
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}
