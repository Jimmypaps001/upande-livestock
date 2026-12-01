import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * "The data below needs to be backdated."
 *
 * The server finds the animals standing in a herd their records do not support
 * and names the first record each one is missing; the banner shows the line,
 * the list grouped by what is missing, and a link per row into the record
 * screen pre-filled for her and dated back. The record screen then picks her
 * — even off its own list — and opens the date with backdating closed.
 */

const row = (animal: string, over: Record<string, unknown> = {}) => ({
  animal,
  label: animal,
  burn_name: animal,
  book_number: `${animal}-BK`,
  herd: "Lactating group 1",
  since: "2026-11-27",
  rule: "uncalved_in_milk",
  missing: "No calving recorded",
  action: "Record the service, then the pregnancy check and her calving",
  step: { event_type: "Service", view: "service", label: "Record the service", then: "then the pregnancy check and her calving" },
  alternatives: [{ event_type: "Calving", view: "calving", label: "Record her calving" }],
  allowed: ["Service", "Pregnancy Diagnosis", "Calving"],
  ...over,
});

const GYAN = row("GYAN");
const NDUATI = row("NDUATI", {
  herd: "STEAMERS",
  rule: "open_in_dry_herd",
  missing: "No confirmed pregnancy",
  action: "Record the pregnancy check",
  step: { event_type: "Pregnancy Diagnosis", view: "diagnosis", label: "Record the pregnancy check", then: null },
  alternatives: [],
  allowed: ["Service", "Pregnancy Diagnosis"],
});

const list = (rows: ReturnType<typeof row>[], over: Record<string, unknown> = {}) => ({
  ok: true,
  count: rows.length,
  rows,
  groups: [
    { rule: "uncalved_in_milk", heading: "In a milking herd with no calving recorded", rows: rows.filter((r) => r.rule === "uncalved_in_milk") },
    { rule: "open_in_dry_herd", heading: "In a dry or in-calf herd with no confirmed pregnancy", rows: rows.filter((r) => r.rule === "open_in_dry_herd") },
  ].filter((g) => g.rows.length),
  backdating_open: false,
  may_record: true,
  ...over,
});

let answer: Record<string, unknown> = list([GYAN, NDUATI]);

const breeding = {
  ok: true,
  animals: [],
  diagnosis_animals: [{ name: "SITA", label: "SITA", herd: "LACTATION GROUP 2", herd_label: "LACTATION GROUP 2", repro: "Served" }],
  service_types: ["A.I."],
  diagnosis_results: ["Confirmed", "Not Pregnant"],
  sires: [],
  semen_items: [],
  employee: "HR-EMP-001",
};

const call = vi.fn(async (method?: string, args?: Record<string, unknown>) => {
  const m = method || "";
  if (m.includes("needs_backdating")) {
    if (args?.animal) {
      const a = answer as ReturnType<typeof list>;
      return { ...a, rows: a.rows.filter((r) => r.animal === args.animal) };
    }
    return answer;
  }
  if (m.includes("posting_day")) return { ok: true, today: "2026-12-01", backdating_open: false };
  if (m.includes("create_pregnancy_diagnosis")) return { ok: true, name: "PD-1" };
  return breeding;
});

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return { ...actual, call };
});

const { BackdateNeededBanner, AnimalBackdateNotice } = await import("@/components/BackdateNeeded");
const { fixParams, stepHref } = await import("@/lib/needs-backdating");
const { Diagnosis } = await import("@/pages/Breeding");

const draw = (node: React.ReactElement) =>
  render(
    <TooltipProvider>
      <ToastProvider>{node}</ToastProvider>
    </TooltipProvider>,
  );

describe("the backdating banner", () => {
  beforeEach(() => {
    call.mockClear();
    answer = list([GYAN, NDUATI]);
    window.LIVESTOCK = { bootstrap: { roles: ["System Manager"] } };
    window.location.hash = "";
  });

  it("leads with how many animals and what it means", async () => {
    draw(<BackdateNeededBanner />);
    expect(
      await screen.findByText(
        "The data below needs to be backdated — 2 animals are in a herd their records don't support.",
      ),
    ).toBeTruthy();
  });

  it("opens to the list grouped by what is missing, each row linked to its record", async () => {
    draw(<BackdateNeededBanner />);
    fireEvent.click(await screen.findByRole("button", { name: /Show the list/ }));
    expect(screen.getByText(/In a milking herd with no calving recorded · 1/)).toBeTruthy();
    expect(screen.getByText(/In a dry or in-calf herd with no confirmed pregnancy · 1/)).toBeTruthy();
    const pd = screen.getByRole("link", { name: "Record the pregnancy check" });
    expect(pd.getAttribute("href")).toBe("#/diagnosis?animal=NDUATI&fix=1&on=2026-11-27");
    const service = screen.getByRole("link", { name: "Record the service" });
    expect(service.getAttribute("href")).toContain("#/service?animal=GYAN");
    expect(screen.getByRole("link", { name: "Record her calving" })).toBeTruthy();
    // Backdating is closed, and the banner says the links still date back.
    expect(screen.getByText(/Backdating is closed, but these records may still be dated back/)).toBeTruthy();
  });

  it("is not there at all when nothing needs backdating", async () => {
    answer = list([]);
    const { container } = draw(<BackdateNeededBanner />);
    await waitFor(() => expect(call).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("shows the list without buttons to someone who may not record", async () => {
    window.LIVESTOCK = {
      bootstrap: {
        roles: ["Livestock User"],
        can: { read: { "Livestock Event": true, Animal: true }, create: {}, write: {} },
      },
    } as unknown as typeof window.LIVESTOCK;
    draw(<BackdateNeededBanner />);
    fireEvent.click(await screen.findByRole("button", { name: /Show the list/ }));
    expect(screen.getByText("NDUATI")).toBeTruthy();
    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });

  it("is hidden from someone who may not read events", async () => {
    window.LIVESTOCK = {
      bootstrap: { roles: ["Livestock Quality"], can: { read: {}, create: {}, write: {} } },
    } as unknown as typeof window.LIVESTOCK;
    const { container } = draw(<BackdateNeededBanner />);
    await new Promise((r) => setTimeout(r, 10));
    expect(container.textContent).toBe("");
    expect(call).not.toHaveBeenCalledWith(expect.stringContaining("needs_backdating"), expect.anything());
  });

  it("on her own page says why, and what to record", async () => {
    draw(<AnimalBackdateNotice animal="NDUATI" />);
    expect(await screen.findByText(/Her records need backdating — no confirmed pregnancy/)).toBeTruthy();
    expect(screen.getByText(/In STEAMERS since/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Record the pregnancy check" })).toBeTruthy();
  });
});

describe("the fix link", () => {
  it("reads the animal and the date off the hash, and only with fix=1", () => {
    expect(fixParams("#/calving?animal=GYAN&fix=1&on=2026-11-27")).toEqual({ animal: "GYAN", on: "2026-11-27" });
    expect(fixParams("#/calving?animal=GYAN")).toBeNull();
    expect(fixParams("#/calving?animal=GYAN&fix=1&on=junk")).toEqual({ animal: "GYAN", on: null });
    expect(stepHref({ animal: "A/1", since: null }, { event_type: "Calving", view: "calving", label: "x" })).toBe(
      "#/calving?animal=A%2F1&fix=1",
    );
  });

  it("opens the record screen on her, off its own list, with the date open while backdating is closed", async () => {
    answer = list([GYAN, NDUATI]);
    window.LIVESTOCK = { bootstrap: { roles: ["System Manager"] } };
    window.location.hash = "#/diagnosis?animal=NDUATI&fix=1&on=2026-11-27";
    draw(<Diagnosis />);
    // Not on the diagnosis list the server offered, and offered anyway.
    expect(await screen.findByText("NDUATI (NDUATI-BK)", undefined, { timeout: 3000 })).toBeTruthy();
    expect(await screen.findByText(/Backdating for NDUATI/)).toBeTruthy();
    // The date is a picker, not the locked "today" box.
    expect(screen.queryByText(/Backdating is closed, so this is recorded against today/)).toBeNull();
  });

  it("leaves a screen opened without the link exactly as it was", async () => {
    window.location.hash = "#/diagnosis";
    draw(<Diagnosis />);
    expect(await screen.findByText("SITA")).toBeTruthy();
    expect(screen.queryByText(/NDUATI/)).toBeNull();
  });
});
