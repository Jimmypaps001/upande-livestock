/**
 * An animal's portfolio, off the server. The page uploads the picture and
 * names what it is for; whether a case is hers and still open is the server's.
 */
import { call, uploadFile, type Envelope } from "@/lib/frappe";

const NS = "upande_livestock.serverscripts.animals.animal_photos";
const NS_ONE = "upande_livestock.serverscripts.animals";

export type PhotoSource = "Profile" | "Birth" | "Health case" | "Event";

export interface AnimalPhoto {
  name: string | null;
  url: string;
  thumb: string | null;
  date: string;
  source: PhotoSource;
  ref_doctype: string;
  ref_name: string;
  caption: string;
  uploaded_by: string;
}

export type PhotoContext = "health_case" | "birth" | "profile" | "gallery";

export const getGallery = (animal: string) =>
  call<{ photos: AnimalPhoto[] }>(`${NS}.animal_gallery`, { animal });

export async function addPhoto(input: {
  animal: string;
  file: File;
  context: PhotoContext;
  ref?: string;
  caption?: string;
}): Promise<Envelope<{ url: string }>> {
  const up = await uploadFile(input.file);
  if ("error" in up) return up;
  return call<{ url: string }>(`${NS}.add_animal_photo`, {
    animal: input.animal,
    file_url: up.file_url,
    context: input.context,
    ref: input.ref,
    caption: input.caption,
  });
}

/** Several pictures at once, one after another so a failure names the one that failed. */
export async function addPhotos(input: {
  animal: string;
  files: File[];
  caption?: string;
}): Promise<{ added: number; error?: string }> {
  let added = 0;
  for (const file of input.files) {
    const r = await addPhoto({ animal: input.animal, file, context: "gallery", caption: input.caption });
    if ("error" in r) return { added, error: `${file.name}: ${r.error}` };
    added += 1;
  }
  return { added };
}

/** One of her pictures becomes her profile photo (the old one stays in the gallery). */
export function setProfilePhoto(animal: string, p: AnimalPhoto): Promise<Envelope<{ url: string }>> {
  return p.name
    ? call<{ url: string }>(`${NS_ONE}.set_animal_profile_photo.set_animal_profile_photo`, { animal, file: p.name })
    : call<{ url: string }>(`${NS}.add_animal_photo`, { animal, file_url: p.url, context: "profile" });
}

/** The manager takes a picture out of her gallery. */
export const deletePhoto = (animal: string, p: AnimalPhoto) =>
  call<{ file: string }>(`${NS_ONE}.delete_animal_photo.delete_animal_photo`, { animal, file: p.name });
