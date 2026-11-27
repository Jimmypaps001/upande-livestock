import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { PhotoGallery } from "@/components/animals/PhotoGallery";

const getGallery = vi.fn(async (a: string) => ({
  photos: [{ url: `/${a}.jpg`, thumb: `/${a}.jpg`, date: "2026-01-01", source: "Animal", caption: "", name: a }],
}));
vi.mock("@/lib/photos", async (orig) => ({
  ...(await orig<typeof import("@/lib/photos")>()),
  getGallery: (a: string) => getGallery(a),
}));

describe("PhotoGallery when the animal changes", () => {
  it("is one gallery that shows the new animal's photos and clears the caption", async () => {
    const view = (id: string) => (
      <ToastProvider>
        <PhotoGallery animal={id} profileUrl={null} />
      </ToastProvider>
    );
    const { rerender } = render(view("A1"));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /Animal photo/ }).length).toBe(1));
    const caption = screen.getByLabelText("Caption for new photos") as HTMLInputElement;
    caption.focus();
    rerender(view("A2"));
    await waitFor(() => expect(getGallery).toHaveBeenCalledWith("A2"));
    expect(screen.getAllByText("Add photos").length).toBe(1);
    expect((screen.getByLabelText("Caption for new photos") as HTMLInputElement).value).toBe("");
    expect(document.querySelector("img")?.getAttribute("src")).toBe("/A2.jpg");
  });
});
