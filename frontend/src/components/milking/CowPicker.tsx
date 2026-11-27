import { useMemo, useState } from "react";
import { Input } from "@/components/ui/input";
import type { MilkingCow, SessionCow } from "@/lib/milking";
import { cn } from "@/lib/utils";

/**
 * Pick the cows that gave an antibiotic or colostrum milking.
 *
 * Multi-select over the cows of the herd being milked, searchable by tag or
 * name; a kilogram box beside each picked cow is optional (leave it empty to
 * record only that she was milked, fill it when she was weighed).
 */
export function CowPicker({
  cows,
  herd,
  value,
  onChange,
}: {
  cows: MilkingCow[];
  herd: string;
  value: SessionCow[];
  onChange: (next: SessionCow[]) => void;
}) {
  const [q, setQ] = useState("");
  const [everyHerd, setEveryHerd] = useState(false);
  const picked = useMemo(() => new Map(value.map((c) => [c.animal, c])), [value]);
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return cows
      .filter((c) => (everyHerd || !herd || c.herd === herd || picked.has(c.id)))
      .filter((c) => !needle || `${c.label} ${c.name}`.toLowerCase().includes(needle));
  }, [cows, herd, q, everyHerd, picked]);

  const toggle = (id: string) =>
    onChange(picked.has(id) ? value.filter((c) => c.animal !== id) : [...value, { animal: id, kg: "" }]);
  const setKg = (id: string, kg: string) => onChange(value.map((c) => (c.animal === id ? { ...c, kg } : c)));
  const label = (id: string) => cows.find((c) => c.id === id)?.label ?? id;

  return (
    <div className="flex flex-col gap-3" data-testid="cow-picker">
      <div className="flex flex-wrap items-center gap-3">
        <Input
          aria-label="Search cows"
          placeholder="Search by tag or name"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="max-w-xs"
        />
        <label className="flex items-center gap-2 text-[12.5px] text-[var(--sd-muted)]">
          <input type="checkbox" checked={everyHerd} onChange={(e) => setEveryHerd(e.target.checked)} />
          Cows of every milking herd
        </label>
        <span className="text-[12.5px] text-[var(--sd-muted)]">{value.length} picked</span>
        {value.length > 0 && (
          <button type="button" className="text-[12.5px] underline" onClick={() => onChange([])}>
            Clear
          </button>
        )}
      </div>
      <ul className="grid max-h-64 gap-1 overflow-y-auto rounded-md border border-[var(--sd-line)] p-2 sm:grid-cols-2 lg:grid-cols-3">
        {shown.length === 0 && <li className="text-[13px] text-[var(--sd-muted)]">No cows match.</li>}
        {shown.map((c) => {
          const on = picked.has(c.id);
          return (
            <li key={c.id} className={cn("flex items-center gap-2 rounded px-2 py-1", on && "bg-[var(--sd-bg-soft)]")}>
              <input id={`cow-${c.id}`} type="checkbox" checked={on} onChange={() => toggle(c.id)} />
              <label htmlFor={`cow-${c.id}`} className="min-w-0 flex-1 truncate text-[13px]">
                {c.label}
                {c.name && c.name !== c.label ? <span className="text-[var(--sd-quiet)]"> · {c.name}</span> : null}
              </label>
              {on && (
                <Input
                  aria-label={`Kilograms from ${c.label}`}
                  type="number"
                  min={0}
                  step="any"
                  placeholder="kg"
                  className="h-7 w-20"
                  value={picked.get(c.id)?.kg ?? ""}
                  onChange={(e) => setKg(c.id, e.target.value)}
                />
              )}
            </li>
          );
        })}
      </ul>
      {value.length > 0 && (
        <p className="text-[12px] text-[var(--sd-quiet)]">
          Picked: {value.map((c) => label(c.animal)).join(", ")}
        </p>
      )}
    </div>
  );
}
