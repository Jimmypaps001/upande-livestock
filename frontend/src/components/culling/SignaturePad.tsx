import { useEffect, useRef, useState } from "react";
import { Eraser } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * A box to draw a signature in, handed back as a PNG data URL.
 *
 * This is the desk's signing, today: the same thing Frappe's Signature field
 * stores. It is deliberately one small component with one callback, so a
 * certified e-sign provider can replace it (server side: common/signing.py)
 * without any page that asks for a signature changing.
 */
export function SignaturePad({
  onChange,
  label = "Sign here",
}: {
  /** The drawn signature as a data URL, or "" when the box is blank. */
  onChange: (dataUrl: string) => void;
  label?: string;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const [inked, setInked] = useState(false);

  useEffect(() => {
    const c = ref.current;
    const ctx = c?.getContext?.("2d");
    if (!c || !ctx) return;
    ctx.lineWidth = 2.2;
    ctx.lineCap = "round";
    ctx.strokeStyle = "#111";
  }, []);

  function at(e: React.PointerEvent<HTMLCanvasElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    const sx = e.currentTarget.width / (r.width || 1);
    const sy = e.currentTarget.height / (r.height || 1);
    return { x: (e.clientX - r.left) * sx, y: (e.clientY - r.top) * sy };
  }

  function down(e: React.PointerEvent<HTMLCanvasElement>) {
    const ctx = e.currentTarget.getContext?.("2d");
    if (!ctx) return;
    drawing.current = true;
    const p = at(e);
    ctx.beginPath();
    ctx.moveTo(p.x, p.y);
  }
  function move(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!drawing.current) return;
    const ctx = e.currentTarget.getContext?.("2d");
    if (!ctx) return;
    const p = at(e);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
  }
  function up() {
    if (!drawing.current) return;
    drawing.current = false;
    setInked(true);
    onChange(ref.current?.toDataURL?.("image/png") ?? "");
  }
  function clear() {
    const c = ref.current;
    c?.getContext?.("2d")?.clearRect(0, 0, c.width, c.height);
    setInked(false);
    onChange("");
  }

  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[12px] text-[var(--sd-muted)]">{label}</span>
      <canvas
        ref={ref}
        width={480}
        height={140}
        data-testid="signature-pad"
        aria-label={label}
        className="h-[110px] w-full max-w-[420px] touch-none rounded-[var(--sd-radius-lg)] border border-[var(--sd-line)] bg-white"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerLeave={up}
      />
      <Button type="button" variant="outline" size="sm" className="self-start" onClick={clear} disabled={!inked}>
        <Eraser className="mr-1.5 h-3.5 w-3.5" />
        Clear
      </Button>
    </div>
  );
}
