import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const fetchMilkDashboard = vi.fn();
vi.mock("@/lib/milk-charts", async (orig) => ({
  ...(await orig<typeof import("@/lib/milk-charts")>()),
  fetchMilkDashboard: (...a: unknown[]) => fetchMilkDashboard(...a),
}));

import { TooltipProvider } from "@/components/ui/tooltip";
import { MilkComparisonCards } from "@/components/milking/MilkComparison";

describe("MilkComparisonCards with nothing to show", () => {
  beforeEach(() => fetchMilkDashboard.mockReset());

  it("shows empty-state messages when the server returns {}", async () => {
    fetchMilkDashboard.mockResolvedValue({});
    render(<TooltipProvider><MilkComparisonCards /></TooltipProvider>);
    await waitFor(() => expect(screen.getByText("No milk to compare yet.")).toBeTruthy());
    expect(screen.getByText("No milkings by session yet.")).toBeTruthy();
    expect(screen.getByText(/No milkings in the last 30 days/)).toBeTruthy();
  });

  it("survives partial data", async () => {
    fetchMilkDashboard.mockResolvedValue({ herds: [], days: [], purposes: { normal_kg: 3 }, session_split: { sessions: [] } });
    render(<TooltipProvider><MilkComparisonCards /></TooltipProvider>);
    await waitFor(() => expect(screen.getByText("No milkings by session yet.")).toBeTruthy());
    expect(screen.getByText("No milk to compare yet.")).toBeTruthy();
  });
});
