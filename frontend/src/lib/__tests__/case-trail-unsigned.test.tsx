import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CaseTrail } from "@/components/culling/CaseTrail";

describe("the case trail", () => {
  it("says Not signed yet for a step with no date, and never draws an image", () => {
    const { container } = render(
      <CaseTrail steps={[{ label: "CEO signed", by: null, by_name: null, on: "" }, { label: "Manager signed", by: "a", by_name: "Ann", on: "2026-11-01T10:00:00" }]} />,
    );
    expect(screen.getByText("Not signed yet")).toBeTruthy();
    expect(screen.getByText(/Ann · 2026-11-01 10:00/)).toBeTruthy();
    expect(container.querySelector("img")).toBeNull();
  });
});
