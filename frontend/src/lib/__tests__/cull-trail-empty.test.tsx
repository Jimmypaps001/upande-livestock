import { render, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const getCullTrail = vi.fn();
vi.mock("@/lib/culling", async (orig) => ({
  ...(await orig<typeof import("@/lib/culling")>()),
  getCullTrail: (...a: unknown[]) => getCullTrail(...a),
}));
vi.mock("@/lib/can", () => ({ can: { read: () => true } }));

import { CullTrailCard } from "@/components/culling/CullTrailCard";

describe("CullTrailCard with an empty server answer", () => {
  it("renders nothing instead of crashing when the answer has no cases", async () => {
    getCullTrail.mockResolvedValue({});
    const { container } = render(<CullTrailCard animal="A001/16" />);
    await waitFor(() => expect(getCullTrail).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(container.innerHTML).toBe("");
  });
});
