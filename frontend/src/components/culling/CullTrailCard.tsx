import { useEffect, useState } from "react";
import { Card, CardContent, CardDescription, CardHeaderRow, CardHeading, CardTitle } from "@/components/ui/card";
import { CaseTrail } from "@/components/culling/CaseTrail";
import { can } from "@/lib/can";
import { getCullTrail, type CullTrail } from "@/lib/culling";
import { isError } from "@/lib/frappe";

/**
 * The animal page's culling trail: whether the CEO has approved her for culling,
 * and for each case who approved or signed which step and when. Nothing for an
 * animal with no case, and nothing for a user who may not read cull cases.
 */
export function CullTrailCard({ animal }: { animal: string }) {
  const [trail, setTrail] = useState<CullTrail | null>(null);

  useEffect(() => {
    setTrail(null);
    if (!can.read("Livestock Disposal")) return;
    let live = true;
    void getCullTrail(animal).then((r) => {
      if (live && !isError(r)) setTrail(r);
    });
    return () => {
      live = false;
    };
  }, [animal]);

  if (!can.read("Livestock Disposal") || !trail || !trail.cases?.length) return null;
  return (
    <Card>
      <CardHeaderRow className="pb-0">
        <CardHeading>
          <CardTitle className="text-[14px]">Culling trail</CardTitle>
          <CardDescription>
            {trail.approved_for_culling ? "Approved for culling by the CEO." : "Who approved and signed, and when."}
          </CardDescription>
        </CardHeading>
      </CardHeaderRow>
      <CardContent className="grid gap-4 pt-3">
        {trail.cases.map((c) => (
          <div key={c.name} className="grid gap-1.5" data-testid="cull-trail-case">
            <p className="text-[12.5px] font-medium">
              {c.flow} · {c.status}
              {c.invoice ? ` · invoice ${c.invoice.paid ? "paid" : (c.invoice.status ?? "draft").toLowerCase()}` : ""}
            </p>
            {c.claim && (
              <p className="text-[12px] text-[var(--sd-muted)]">
                Insurance claim {c.claim.name} ({c.claim.loss_treatment}, {c.claim.status.toLowerCase()}) for{" "}
                {Number(c.claim.amount_claimed ?? 0).toLocaleString()}
                {c.salvage ? ": the sum insured less the salvage sale" : ""}.
              </p>
            )}
            <CaseTrail steps={c.trail} />
            {c.rejected_reason && <p className="text-[12px] text-[var(--sd-sev-critical)]">{c.rejected_reason}</p>}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
