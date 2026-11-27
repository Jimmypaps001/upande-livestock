import type { TrailStep } from "@/lib/culling";

/** Who approved or signed what, and when — oldest first. */
export function CaseTrail({ steps }: { steps?: TrailStep[] }) {
  if (!steps?.length) return null;
  return (
    <ol className="flex flex-col gap-1 text-[12px]" data-testid="case-trail">
      {steps.map((s) => (
        <li key={s.label} className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span className="text-[var(--sd-ink)]">{s.label}</span>
          <span className="tabular-nums text-[var(--sd-muted)]">
            {s.on ? `${s.by_name || s.by || "—"} · ${s.on.slice(0, 16).replace("T", " ")}` : "Not signed yet"}
          </span>
        </li>
      ))}
    </ol>
  );
}
