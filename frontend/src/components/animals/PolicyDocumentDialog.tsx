import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { PolicyDocument } from "@/lib/insurance";

/** The policy document in a modal: a PDF inline, an image as it is. Private files load with the session. */
export function PolicyDocumentDialog({
  doc,
  title,
  onClose,
}: {
  doc: PolicyDocument | null;
  title?: string;
  onClose: () => void;
}) {
  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>{title ?? "Policy document"}</DialogTitle>
          <DialogDescription>
            {doc?.name}
            {doc && (
              <>
                {" · "}
                <a className="underline" href={doc.url} target="_blank" rel="noreferrer">
                  Open in a new tab
                </a>
              </>
            )}
          </DialogDescription>
        </DialogHeader>
        {doc &&
          (doc.kind === "pdf" ? (
            <iframe title="Policy document" data-testid="policy-pdf" src={doc.url} className="h-[70vh] w-full rounded-md border border-[var(--sd-line)]" />
          ) : (
            <img alt="Policy document" data-testid="policy-image" src={doc.url} className="max-h-[70vh] w-full rounded-md object-contain" />
          ))}
      </DialogContent>
    </Dialog>
  );
}
