import { expect, test } from "vitest";

import { ORPHAN_AGE_MS, removeUnrecordedFiles } from "@/lib/documents/storage-tidy";

const NOW = Date.parse("2026-12-06T12:00:00Z");
const old = new Date(NOW - ORPHAN_AGE_MS - 60_000).toISOString();
const young = new Date(NOW - 60_000).toISOString();

/** Storage holding `files` (by folder), and a documents table recording `recorded`. */
function fakeClient(files: Record<string, { id: string | null; name: string; created_at: string }[]>, recorded: string[]) {
  const removed: string[][] = [];
  const client = {
    storage: {
      from: () => ({
        list: async (folder: string) => ({ data: files[folder] ?? [], error: null }),
        remove: async (paths: string[]) => {
          removed.push(paths);
          return { data: [], error: null };
        },
      }),
    },
    from: () => ({
      select: () => ({
        in: async (_column: string, paths: string[]) => ({
          data: paths.filter((path) => recorded.includes(path)).map((storage_path) => ({ storage_path })),
          error: null,
        }),
      }),
    }),
  };
  return { client: client as never, removed };
}

test("only files no document records, and old enough not to be an upload in progress, are removed", async () => {
  const folder = "prof/course-1/sources";
  const { client, removed } = fakeClient(
    {
      [folder]: [
        { id: "1", name: "recorded.pdf", created_at: old },
        { id: "2", name: "left-behind.pdf", created_at: old },
        { id: "3", name: "still-uploading.pdf", created_at: young },
        { id: null, name: "a-subfolder", created_at: old },
      ],
    },
    [`${folder}/recorded.pdf`],
  );
  const count = await removeUnrecordedFiles(client, [folder], NOW);
  expect(count).toBe(1);
  expect(removed).toEqual([[`${folder}/left-behind.pdf`]]);
});

test("when every file is recorded, nothing is removed", async () => {
  const folder = "prof/draft-1/previous_exam";
  const { client, removed } = fakeClient({ [folder]: [{ id: "1", name: "exam.pdf", created_at: old }] }, [`${folder}/exam.pdf`]);
  expect(await removeUnrecordedFiles(client, [folder, "prof/draft-1/course_material"], NOW)).toBe(0);
  expect(removed).toEqual([]);
});
