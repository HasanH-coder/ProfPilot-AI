import "server-only";

import { ASSESSMENT_FILES_BUCKET } from "@/lib/documents/files";
import type { createClient } from "@/lib/supabase/server";

type Client = Awaited<ReturnType<typeof createClient>>;

/**
 * An unrecorded file younger than this may be an upload whose record is still being written, so it's
 * left alone. Recording follows the upload within seconds; an hour is ample.
 */
export const ORPHAN_AGE_MS = 60 * 60 * 1000;
const PAGE = 1000;
// Paths checked against the documents table per query (they go in the request's address).
const CHUNK = 50;

/** Every file directly in a folder (not its subfolders), with when it was made. */
export async function listFolder(client: Client, folder: string): Promise<{ path: string; createdAt: string | null }[]> {
  const storage = client.storage.from(ASSESSMENT_FILES_BUCKET);
  const files: { path: string; createdAt: string | null }[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const { data, error } = await storage.list(folder, { limit: PAGE, offset });
    if (error) throw error;
    // A subfolder is listed with no id.
    for (const file of data) if (file.id) files.push({ path: `${folder}/${file.name}`, createdAt: file.created_at ?? null });
    if (data.length < PAGE) return files;
  }
}

/**
 * Deletes the files in these folders that no document records: what an interrupted upload, or a
 * clean-up that failed after a record couldn't be saved, left behind. A recorded file is never
 * touched, and nor is one younger than ORPHAN_AGE_MS. Returns how many were deleted.
 */
export async function removeUnrecordedFiles(client: Client, folders: string[], now = Date.now()): Promise<number> {
  const old: string[] = [];
  for (const folder of folders) {
    for (const file of await listFolder(client, folder)) {
      const made = file.createdAt ? Date.parse(file.createdAt) : NaN;
      if (now - made > ORPHAN_AGE_MS) old.push(file.path);
    }
  }

  const unrecorded: string[] = [];
  for (let start = 0; start < old.length; start += CHUNK) {
    const chunk = old.slice(start, start + CHUNK);
    // Row Level Security shows only the professor's own documents: the only ones that can record a file
    // in the professor's own folders.
    const { data, error } = await client.from("documents").select("storage_path").in("storage_path", chunk);
    if (error) throw error;
    const recorded = new Set(data.map((row) => row.storage_path));
    unrecorded.push(...chunk.filter((path) => !recorded.has(path)));
  }

  if (unrecorded.length > 0) {
    const { error } = await client.storage.from(ASSESSMENT_FILES_BUCKET).remove(unrecorded);
    if (error) throw error;
  }
  return unrecorded.length;
}
