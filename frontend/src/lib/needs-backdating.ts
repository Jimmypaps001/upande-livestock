/**
 * Animals standing in a herd their records do not support.
 *
 * The server decides who is on the list and which record comes first
 * (serverscripts/common/needs_backdating.py); the desk shows it and links each
 * row to the screen that records that step, pre-filled for her and dated back.
 *
 * THE LINK CARRIES THE ANIMAL AND THE DATE IN THE HASH — `#/calving?animal=X&on=2026-11-27&fix=1`.
 * The record screens read it (`fixParams`): they pick her even when she is not
 * on their usual list, and open the date picker even while Backdating Open is
 * off, because the server lets a flagged animal's settling records through
 * (common/backdate.flagged_allowance). The server still refuses anything else.
 */
import { useCallback, useEffect, useState } from "react";
import { call, isError, type Envelope } from "@/lib/frappe";

export type BackdateRule = "uncalved_in_milk" | "open_in_dry_herd" | "carrying_in_service";

export interface BackdateStep {
  event_type: "Service" | "Pregnancy Diagnosis" | "Calving" | "Abortion";
  /** The desk view that records it. */
  view: "service" | "diagnosis" | "calving" | "abortion";
  label: string;
  then?: string | null;
}

export interface BackdateRow {
  animal: string;
  label: string;
  burn_name: string;
  book_number: string;
  herd: string;
  /** The day she was moved into this herd, or null when no Movement says. */
  since: string | null;
  rule: BackdateRule;
  missing: string;
  action: string;
  step: BackdateStep;
  alternatives: BackdateStep[];
  allowed: string[];
}

export interface BackdateGroup {
  rule: BackdateRule;
  heading: string;
  rows: BackdateRow[];
}

export interface NeedsBackdating {
  count: number;
  rows: BackdateRow[];
  groups: BackdateGroup[];
  backdating_open: boolean;
  may_record: boolean;
}

const METHOD = "upande_livestock.serverscripts.breeding.needs_backdating.needs_backdating";

export const getNeedsBackdating = (animal?: string): Promise<Envelope<NeedsBackdating>> =>
  call<NeedsBackdating>(METHOD, animal ? { animal } : {});

/** The list, loaded once per mount; `null` until it arrives or when it failed. */
export function useNeedsBackdating(animal?: string, enabled = true) {
  const [data, setData] = useState<NeedsBackdating | null>(null);
  const load = useCallback(async () => {
    if (!enabled) return;
    const r = await getNeedsBackdating(animal);
    setData(isError(r) || !Array.isArray(r.rows) ? null : r);
  }, [animal, enabled]);
  useEffect(() => {
    setData(null);
    void load();
  }, [load]);
  return { data, reload: load };
}

/** The sentence the banner leads with. */
export function bannerLine(count: number): string {
  return count === 1
    ? "The data below needs to be backdated — 1 animal is in a herd her records don't support."
    : `The data below needs to be backdated — ${count} animals are in a herd their records don't support.`;
}

/** Where a step is recorded, pre-filled for her and dated back to her move. */
export function stepHref(row: Pick<BackdateRow, "animal" | "since">, step: BackdateStep): string {
  const q = new URLSearchParams({ animal: row.animal, fix: "1" });
  if (row.since) q.set("on", row.since);
  return `#/${step.view}?${q.toString()}`;
}

export interface FixParams {
  animal: string;
  on: string | null;
}

/** The `?animal=…&on=…&fix=1` a banner link put on the hash, or null. */
export function fixParams(hash: string = window.location.hash): FixParams | null {
  const i = hash.indexOf("?");
  if (i < 0) return null;
  const q = new URLSearchParams(hash.slice(i + 1));
  const animal = q.get("animal");
  if (!animal || q.get("fix") !== "1") return null;
  const on = q.get("on");
  return { animal, on: on && /^\d{4}-\d{2}-\d{2}$/.test(on) ? on : null };
}

/** Today's hash without the fix parameters — once the record is in. */
export function dropFixParams(): void {
  const h = window.location.hash;
  const i = h.indexOf("?");
  if (i >= 0) window.history.replaceState(null, "", h.slice(0, i) || "#/");
}

/** The fix link this screen was opened with, and the row behind it (fetched once). */
export function useFixTarget(): { fix: FixParams | null; row: BackdateRow | null; clear: () => void } {
  const [fix, setFix] = useState<FixParams | null>(() => fixParams());
  const [row, setRow] = useState<BackdateRow | null>(null);
  useEffect(() => {
    const onHash = () => setFix(fixParams());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    let live = true;
    setRow(null);
    if (!fix) return;
    void getNeedsBackdating(fix.animal).then((r) => {
      if (live && !isError(r)) setRow((r.rows ?? []).find((x) => x.animal === fix.animal) ?? null);
    });
    return () => {
      live = false;
    };
  }, [fix?.animal]); // eslint-disable-line react-hooks/exhaustive-deps
  const clear = useCallback(() => {
    dropFixParams();
    setFix(null);
    setRow(null);
  }, []);
  return { fix, row, clear };
}

/**
 * A record screen's view of a fix link: whether it applies to this screen's
 * event type, the animal to offer when the screen's own list leaves her out
 * (a cow in Steamers is not on the service list), and the date to start at.
 */
export function useFixFor(eventType: string | undefined) {
  const { fix, row, clear } = useFixTarget();
  const active = !!(eventType && fix && row && row.allowed.includes(eventType));
  const choice = active && row
    ? {
        name: row.animal,
        label: row.book_number && row.book_number !== row.label ? `${row.label} (${row.book_number})` : row.label,
        herd: row.herd,
        herd_label: row.herd,
        repro: "records need backdating",
      }
    : null;
  return { active, animal: active ? fix!.animal : null, on: active ? fix!.on : null, row: active ? row : null, choice, clear };
}

/** The screen's list with the flagged animal in it, first, when it was left out. */
export function withFixChoice<T extends { name: string }>(animals: T[], choice: T | null): T[] {
  if (!choice || animals.some((a) => a.name === choice.name)) return animals;
  return [choice, ...animals];
}
