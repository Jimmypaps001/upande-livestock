import { useState } from "react";
import { ChevronDown, ChevronUp, History } from "lucide-react";
import { can } from "@/lib/can";
import { viewOpen } from "@/lib/roles";
import {
  bannerLine,
  stepHref,
  useNeedsBackdating,
  type BackdateRow,
  type BackdateStep,
  type NeedsBackdating,
} from "@/lib/needs-backdating";
import { cn, parseYmd } from "@/lib/utils";

/**
 * "The data below needs to be backdated."
 *
 * The farm moved animals by its own herd list before the breeding history
 * behind those moves was on the system: heifers in a milking herd with no
 * calving, cows in Steamers with no confirmed pregnancy. The server finds them
 * (common/needs_backdating.py) and says, for each, which record comes first;
 * this banner shows that list and opens each record screen pre-filled for her
 * and dated back to the day she was moved.
 *
 * NOTHING SHOWS WHEN THE LIST IS EMPTY, and a person who cannot record a
 * Livestock Event sees the list without its buttons — and no button for a
 * screen they cannot open.
 */

function when(day: string | null): string {
  if (!day) return "no move on file";
  const d = parseYmd(day);
  return d ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : day;
}

function mayOpen(step: BackdateStep, data: NeedsBackdating): boolean {
  return data.may_record && can.create("Livestock Event") && viewOpen(step.view);
}

function StepLink({ row, step, primary, data }: { row: BackdateRow; step: BackdateStep; primary?: boolean; data: NeedsBackdating }) {
  if (!mayOpen(step, data)) return null;
  return (
    <a
      href={stepHref(row, step)}
      className={cn(
        "inline-flex h-7 shrink-0 items-center rounded-[var(--sd-radius-pill)] px-3 text-[12px] font-medium transition-colors",
        primary
          ? "bg-[var(--sd-ink)] text-[var(--sd-card)] hover:opacity-90"
          : "border border-[var(--sd-line)] text-[var(--sd-ink)] hover:bg-[var(--sd-bg-soft)]",
      )}
    >
      {step.label}
    </a>
  );
}

function Row({ row, data }: { row: BackdateRow; data: NeedsBackdating }) {
  const book = row.book_number && row.book_number !== row.label ? row.book_number : "";
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t border-[var(--sd-line)] py-2 first:border-t-0">
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-[13px] font-medium text-[var(--sd-ink)]">
          {row.label}
          {book && <span className="ml-1.5 font-normal text-[var(--sd-muted)]">{book}</span>}
        </span>
        <span className="text-[11.5px] text-[var(--sd-muted)]">
          {row.herd} since {when(row.since)} · {row.missing}
          {row.step.then ? ` · ${row.action}` : ""}
        </span>
      </span>
      <span className="flex flex-wrap gap-1.5">
        <StepLink row={row} step={row.step} primary data={data} />
        {row.alternatives.map((s) => (
          <StepLink key={s.event_type} row={row} step={s} data={data} />
        ))}
      </span>
    </li>
  );
}

const SHELL =
  "rounded-[var(--sd-radius-lg)] border border-[var(--sd-sev-high)] bg-[color-mix(in_srgb,var(--sd-sev-high)_8%,transparent)] px-4 py-3";

/** The farm-wide banner: the line, and the list grouped by what is missing. */
export function BackdateNeededBanner({ className }: { className?: string }) {
  const allowed = can.read("Livestock Event") && can.read("Animal");
  const { data } = useNeedsBackdating(undefined, allowed);
  const [open, setOpen] = useState(false);
  if (!allowed || !data || !data.count) return null;
  return (
    <section className={cn(SHELL, className)} aria-label="Records that need backdating">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-start gap-2.5 text-left"
      >
        <History className="mt-0.5 h-4 w-4 shrink-0 text-[var(--sd-sev-high)]" />
        <span className="flex-1 text-[13px] font-medium text-[var(--sd-ink)]">{bannerLine(data.count)}</span>
        <span className="inline-flex shrink-0 items-center gap-1 text-[12px] text-[var(--sd-muted)]">
          {open ? "Hide" : "Show the list"}
          {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </span>
      </button>
      {open && (
        <div className="mt-3 flex flex-col gap-4">
          {!data.backdating_open && data.may_record && (
            <p className="text-[11.5px] text-[var(--sd-muted)]">
              Backdating is closed, but these records may still be dated back: each link opens the
              screen for that animal with the date picker open.
            </p>
          )}
          {data.groups.map((g) => (
            <div key={g.rule}>
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-[var(--sd-muted)]">
                {g.heading} · {g.rows.length}
              </h3>
              <ul className="mt-1">
                {g.rows.map((r) => (
                  <Row key={r.animal} row={r} data={data} />
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

/** One animal's page: why her herd and her records disagree, and the record to enter. */
export function AnimalBackdateNotice({ animal, className }: { animal: string; className?: string }) {
  const allowed = can.read("Livestock Event") && can.read("Animal");
  const { data } = useNeedsBackdating(animal, allowed);
  const row = data?.rows.find((r) => r.animal === animal);
  if (!allowed || !data || !row) return null;
  return (
    <section className={cn(SHELL, "flex flex-wrap items-center gap-3", className)} aria-label="Her records need backdating">
      <History className="h-4 w-4 shrink-0 text-[var(--sd-sev-high)]" />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="text-[13px] font-medium text-[var(--sd-ink)]">
          Her records need backdating — {row.missing.charAt(0).toLowerCase() + row.missing.slice(1)}.
        </span>
        <span className="text-[11.5px] text-[var(--sd-muted)]">
          In {row.herd} since {when(row.since)}. {row.action}.
        </span>
      </span>
      <span className="flex flex-wrap gap-1.5">
        <StepLink row={row} step={row.step} primary data={data} />
        {row.alternatives.map((s) => (
          <StepLink key={s.event_type} row={row} step={s} data={data} />
        ))}
      </span>
    </section>
  );
}
