import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ImagePlus, Star, Trash2 } from "lucide-react";
import { useToast } from "@/components/Toast";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { can } from "@/lib/can";
import { isError } from "@/lib/frappe";
import { addPhotos, deletePhoto, getGallery, setProfilePhoto, type AnimalPhoto } from "@/lib/photos";

/**
 * Her gallery: a grid of thumbnails (newest first), "Add photos" for several at
 * once, and a lightbox with next/previous (buttons, arrow keys, swipe). A photo
 * can be made her profile picture; the manager can delete one. Adding never
 * touches her profile picture.
 */
export function PhotoGallery({
  animal,
  profileUrl,
  onProfileChanged,
}: {
  animal: string;
  /** Her current profile picture, to mark it in the grid. */
  profileUrl?: string | null;
  onProfileChanged?: () => void;
}) {
  const [photos, setPhotos] = useState<AnimalPhoto[] | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [caption, setCaption] = useState("");
  const [profile, setProfile] = useState<string | null | undefined>(profileUrl);
  const input = useRef<HTMLInputElement>(null);
  const touch = useRef<number | null>(null);
  const toast = useToast();
  const manager = can.flag("manage_sires");

  useEffect(() => setProfile(profileUrl), [profileUrl]);

  // One gallery stays mounted while animals are switched (the page does not key
  // it per animal), so everything of hers is reset here, and an answer for the
  // animal she was is dropped when she has changed.
  const current = useRef(animal);
  current.current = animal;
  const load = useCallback(async () => {
    const asked = animal;
    const r = await getGallery(asked);
    if (current.current !== asked) return;
    setPhotos(isError(r) ? [] : (r.photos ?? []));
  }, [animal]);

  useEffect(() => {
    setPhotos(null);
    setViewing(null);
    setCaption("");
    void load();
  }, [load]);

  async function chosen(list: FileList | null) {
    const files = Array.from(list ?? []);
    if (!files.length) return;
    setBusy(true);
    const r = await addPhotos({ animal, files, caption: caption.trim() || undefined });
    setBusy(false);
    if (input.current) input.current.value = "";
    if (r.added) {
      setCaption("");
      toast(r.added === 1 ? "Photo added." : `${r.added} photos added.`);
      void load();
    }
    if (r.error) toast(r.error, "error");
  }

  const shown = photos ?? [];
  const p = viewing !== null ? shown[viewing] : null;
  const step = useCallback(
    (d: number) => setViewing((i) => (i === null || !shown.length ? i : (i + d + shown.length) % shown.length)),
    [shown.length],
  );

  useEffect(() => {
    if (viewing === null) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "ArrowLeft") step(-1);
      if (e.key === "ArrowRight") step(1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [viewing, step]);

  async function makeProfile(ph: AnimalPhoto) {
    setBusy(true);
    const r = await setProfilePhoto(animal, ph);
    setBusy(false);
    if (isError(r)) return toast(r.error, "error");
    setProfile(ph.url);
    toast("Profile photo changed.");
    onProfileChanged?.();
    void load();
  }

  async function remove(ph: AnimalPhoto) {
    if (!ph.name || !window.confirm("Delete this photo? This cannot be undone.")) return;
    setBusy(true);
    const r = await deletePhoto(animal, ph);
    setBusy(false);
    if (isError(r)) return toast(r.error, "error");
    toast("Photo deleted.");
    setViewing(null);
    void load();
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-3">
        <p className="text-[10.5px] font-medium uppercase tracking-[0.13em] text-[var(--sd-quiet)]">
          Photos{shown.length ? ` · ${shown.length}` : ""}
        </p>
        <input
          ref={input}
          type="file"
          accept="image/*"
          multiple
          className="hidden"
          aria-label="Choose photos"
          onChange={(e) => void chosen(e.target.files)}
        />
        <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => input.current?.click()}>
          <ImagePlus className="mr-1.5 h-3.5 w-3.5" strokeWidth={1.75} />
          {busy ? "Working…" : "Add photos"}
        </Button>
      </div>
      <input
        value={caption}
        onChange={(e) => setCaption(e.target.value)}
        maxLength={140}
        placeholder="Caption for the photos you add (optional)"
        aria-label="Caption for new photos"
        className="h-8 rounded-[var(--sd-radius-lg)] border border-[var(--sd-line)] bg-transparent px-2.5 text-[12px]"
      />

      {photos && !shown.length && <p className="text-[12px] text-[var(--sd-quiet)]">No photos yet.</p>}

      {!!shown.length && (
        <ul className="grid grid-cols-3 gap-2" aria-label="Photo gallery">
          {shown.map((ph, i) => (
            <li key={`${ph.url}-${i}`}>
              <button
                type="button"
                onClick={() => setViewing(i)}
                aria-label={`${ph.source} photo, ${ph.date.slice(0, 10)}`}
                className="relative block aspect-square w-full overflow-hidden rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)]"
              >
                <img src={ph.thumb || ph.url} alt="" loading="lazy" className="h-full w-full object-cover" />
                {profile === ph.url && (
                  <span className="absolute left-1 top-1 rounded bg-black/60 px-1.5 text-[10px] font-medium text-white">
                    Profile
                  </span>
                )}
              </button>
              <p className="mt-0.5 truncate text-[10.5px] tabular-nums text-[var(--sd-quiet)]">
                {ph.date.slice(0, 10)}
                {ph.caption ? ` · ${ph.caption}` : ""}
              </p>
            </li>
          ))}
        </ul>
      )}

      <Dialog open={p !== null} onOpenChange={(o) => !o && setViewing(null)}>
        <DialogContent className="max-w-3xl">
          {p && (
            <div
              className="flex flex-col gap-3"
              onTouchStart={(e) => (touch.current = e.touches[0].clientX)}
              onTouchEnd={(e) => {
                if (touch.current === null) return;
                const dx = e.changedTouches[0].clientX - touch.current;
                touch.current = null;
                if (Math.abs(dx) > 50) step(dx > 0 ? -1 : 1);
              }}
            >
              <DialogTitle>{p.caption || `${p.source} photo`}</DialogTitle>
              <DialogDescription>
                {viewing! + 1} / {shown.length} · {p.source} · {p.date.slice(0, 10)}
                {p.uploaded_by ? ` · ${p.uploaded_by}` : ""}
              </DialogDescription>
              <img src={p.url} alt={p.caption || p.source} className="max-h-[65vh] w-full object-contain" />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex gap-2">
                  <Button type="button" variant="outline" size="sm" disabled={shown.length < 2} onClick={() => step(-1)}>
                    <ChevronLeft className="h-4 w-4" /> Newer
                  </Button>
                  <Button type="button" variant="outline" size="sm" disabled={shown.length < 2} onClick={() => step(1)}>
                    Older <ChevronRight className="h-4 w-4" />
                  </Button>
                </div>
                <div className="flex gap-2">
                  {profile !== p.url && (
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void makeProfile(p)}>
                      <Star className="mr-1.5 h-3.5 w-3.5" /> Set as profile photo
                    </Button>
                  )}
                  {manager && p.name && profile !== p.url && (
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => void remove(p)}>
                      <Trash2 className="mr-1.5 h-3.5 w-3.5" /> Delete
                    </Button>
                  )}
                </div>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
