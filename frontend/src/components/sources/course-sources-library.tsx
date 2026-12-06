"use client";

import { Clock, ExternalLink, FileCheck2, LoaderCircle, RotateCcw, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { FileDropzone } from "@/components/assessment/file-dropzone";
import { FileTypeIcon } from "@/components/assessment/file-type-icon";
import { LectureKnowledgePanel } from "@/components/sources/lecture-knowledge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiRequest, errorMessage } from "@/lib/api/client";
import { ASSESSMENT_FILES_BUCKET, checkFile, fileTypeLabel, formatFileSize, safeFileName } from "@/lib/documents/files";
import {
  findCourseSource,
  getCourseSourceUrl,
  recordCourseSource,
  removeCourseSource,
  tidyCourseSources,
} from "@/lib/sources/actions";
import type { CourseSource, CourseWithSources, SourceStatus } from "@/lib/sources/types";
import { createClient } from "@/lib/supabase/client";

type StatusReply = { status: SourceStatus; error: string | null; pageCount: number | null; title: string | null };

export function CourseSourcesLibrary({ initialCourses, professorId }: { initialCourses: CourseWithSources[]; professorId: string }) {
  const [courses, setCourses] = useState(initialCourses);
  const [activity, setActivity] = useState<Record<string, string>>({});
  // The sources being brought up to date for AI work (null while Sources is still asking).
  const [preparing, setPreparing] = useState<Set<string> | null>(null);
  // Aborted when the page is left, so no status check goes on (or is sent) after it.
  const page = useRef<AbortController | null>(null);
  // Sources whose reading is being followed: each is checked by one loop only.
  const following = useRef(new Set<string>());
  useEffect(() => {
    const controller = new AbortController();
    page.current = controller;
    return () => controller.abort();
  }, []);

  function updateSource(courseId: string, source: CourseSource) {
    setCourses((current) =>
      current.map((course) =>
        course.id !== courseId
          ? course
          : { ...course, sources: [source, ...course.sources.filter((item) => item.id !== source.id)] },
      ),
    );
  }

  async function addFiles(courseId: string, files: File[]) {
    for (const file of files) {
      const checked = checkFile(file);
      if (checked.error) {
        setActivity((current) => ({ ...current, [courseId]: checked.error }));
        continue;
      }
      setActivity((current) => ({ ...current, [courseId]: `Preparing ${file.name}…` }));
      try {
        const sha256 = await digestFile(file);
        const duplicate = await findCourseSource(courseId, sha256);
        if (duplicate.source) {
          updateSource(courseId, duplicate.source);
          if (duplicate.source.status === "ready") {
            setActivity((current) => ({ ...current, [courseId]: `${file.name} is already in this course.` }));
          } else {
            void startProcessing(courseId, duplicate.source);
          }
          continue;
        }
        const storagePath = `${professorId}/${courseId}/sources/${crypto.randomUUID()}-${safeFileName(file.name)}`;
        const typedFile = new File([file], file.name, { type: checked.contentType });
        setActivity((current) => ({ ...current, [courseId]: `Uploading ${file.name}…` }));
        const storage = createClient().storage.from(ASSESSMENT_FILES_BUCKET);
        const { error: uploadError } = await storage.upload(storagePath, typedFile);
        if (uploadError) throw uploadError;
        let saved;
        try {
          saved = await recordCourseSource({ courseId, storagePath, originalName: file.name, sha256 });
        } catch (error) {
          await storage.remove([storagePath]);
          throw error;
        }
        if (!saved.source) {
          await storage.remove([storagePath]);
          throw new Error(saved.error);
        }
        updateSource(courseId, saved.source);
        setActivity((current) => ({
          ...current,
          [courseId]: saved.duplicate ? `${file.name} is already in this course.` : `Reading ${file.name}…`,
        }));
        if (!saved.duplicate) {
          void startProcessing(courseId, saved.source);
        }
      } catch (error) {
        console.error("Course source upload failed:", error);
        setActivity((current) => ({ ...current, [courseId]: errorMessage(error, `Couldn't add ${file.name}. Try again.`) }));
      }
    }
  }

  async function startProcessing(courseId: string, source: CourseSource) {
    setActivity((current) => ({ ...current, [courseId]: `Reading ${source.name}…` }));
    try {
      // Reading (a scanned lecture's transcription, a PowerPoint's pictures) can take minutes: a fresh session keeps it signed in.
      await apiRequest(`/api/documents/${source.id}/processing`, { method: "POST", freshSession: true });
      void pollSource(courseId, source);
    } catch (error) {
      // The file itself is saved; only reading it couldn't start (e.g. the AI service is down).
      setActivity((current) => ({
        ...current,
        [courseId]: `${source.name} is uploaded, but reading couldn't start. ${errorMessage(error)} Use Retry when it's back.`,
      }));
    }
  }

  async function pollSource(courseId: string, source: CourseSource) {
    const signal = page.current?.signal;
    if (!signal || signal.aborted || following.current.has(source.id)) return; // already followed (or the page left)
    following.current.add(source.id);
    try {
      // Every 1.5 seconds after the last check, for up to 10 minutes (a scanned lecture takes a while to transcribe).
      for (let attempt = 0; attempt < 400; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        if (signal.aborted) return;
        const status = await apiRequest<StatusReply>(`/api/documents/${source.id}/status`, { signal });
        updateSource(courseId, { ...source, ...status });
        if (status.status === "ready" || status.status === "failed") {
          setActivity((current) => ({ ...current, [courseId]: status.status === "ready" ? `${source.name} is ready.` : status.error || `Couldn't read ${source.name}.` }));
          return;
        }
      }
    } catch {
      // The page was left, or the service can't be reached: the source's state shows on the next visit.
    } finally {
      following.current.delete(source.id);
    }
  }

  // Resume reading that was interrupted (the tab closed, or the server restarted).
  // The backend ignores a source it is still reading, so this never doubles work.
  useEffect(() => {
    for (const course of initialCourses) {
      for (const source of course.sources) {
        if (source.status === "pending" || source.status === "processing") void startProcessing(course.id, source);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for the sources the page opened with
  }, []);

  // Bring older sources up to date for AI work, with no one asking: a lecture PDF's slides' words kept
  // (a PowerPoint's pictures read), then their lecture knowledge built. Sources already prepared cost
  // nothing to check.
  useEffect(() => {
    void (async () => {
      try {
        const reply = await apiRequest<{ preparing: string[] }>("/api/sources/preparation", { method: "POST", freshSession: true });
        setPreparing(new Set(reply?.preparing ?? []));
      } catch {
        setPreparing(new Set()); // the files still work; they're prepared on the next visit
      }
    })();
  }, []);

  // Finish what an interrupted upload or removal left behind; a source whose removal it completes leaves the list.
  useEffect(() => {
    void tidyCourseSources()
      .then(({ removed }) => {
        if (removed.length === 0) return;
        setCourses((current) =>
          current.map((course) => ({ ...course, sources: course.sources.filter((source) => !removed.includes(source.id)) })),
        );
      })
      .catch(() => undefined); // tried again next time
  }, []);

  async function openSource(source: CourseSource) {
    const result = await getCourseSourceUrl(source.id);
    if (result.url) window.open(result.url, "_blank", "noopener,noreferrer");
  }

  async function remove(courseId: string, source: CourseSource) {
    if (!window.confirm(`Remove “${source.name}” from this course?`)) return;
    const result = await removeCourseSource(source.id);
    if (result.error) {
      setActivity((current) => ({ ...current, [courseId]: result.error! }));
      return;
    }
    setCourses((current) => current.map((course) => course.id === courseId ? { ...course, sources: course.sources.filter((item) => item.id !== source.id) } : course));
  }

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {courses.map((course) => {
        const titleId = `course-sources-${course.id}`;
        const descriptionId = `${titleId}-description`;
        return (
          // A course whose lecture knowledge is open takes the full row, so the details have room.
          <section key={course.id} className="overflow-hidden rounded-2xl border bg-card shadow-sm lg:has-[[data-knowledge-open]]:col-span-2">
            <div className="border-b bg-gradient-to-br from-primary/[0.08] via-card to-card px-5 py-4">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <h2 id={titleId} className="font-heading text-lg font-semibold">{course.code}</h2>
                  <p id={descriptionId} className="text-xs text-muted-foreground">{course.name || "Course materials"}</p>
                </div>
                <Badge variant="secondary">{course.sources.length} {course.sources.length === 1 ? "source" : "sources"}</Badge>
              </div>
            </div>
            <div className="space-y-4 p-5">
              <FileDropzone labelledBy={titleId} describedBy={descriptionId} onFiles={(files) => void addFiles(course.id, files)} />
              {activity[course.id] && <p className="text-xs text-muted-foreground" role="status">{activity[course.id]}</p>}
              {course.sources.length ? (
                <ul className="divide-y rounded-xl border">
                  {course.sources.map((source) => (
                    <li key={source.id} className="flex flex-wrap items-center gap-x-3 p-3">
                      <FileTypeIcon name={source.name} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium" title={source.name}>{source.title || source.name}</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {source.title ? `${source.name} · ` : ""}{fileTypeLabel(source.name)}
                          {source.size !== null ? ` · ${formatFileSize(source.size)}` : ""}
                          {source.pageCount ? ` · ${source.pageCount} pages` : ""}
                        </p>
                        <SourceState source={source} />
                      </div>
                      <Button variant="ghost" size="icon-sm" aria-label={`Open ${source.name}`} onClick={() => void openSource(source)}>
                        <ExternalLink />
                      </Button>
                      {/* Pending: uploaded, but reading never started (or was refused), so it can be started again. */}
                      {(source.status === "failed" || source.status === "pending") && (
                        <Button variant="ghost" size="icon-sm" aria-label={`Retry ${source.name}`} onClick={() => void startProcessing(course.id, source)}>
                          <RotateCcw />
                        </Button>
                      )}
                      <Button variant="ghost" size="icon-sm" aria-label={`Remove ${source.name}`} onClick={() => void remove(course.id, source)}>
                        <Trash2 />
                      </Button>
                      {/* Its own full-width line, under the file name (aligned with it from small screens up). */}
                      <div className="min-w-0 basis-full sm:pl-12">
                        <LectureKnowledgePanel
                          // Starts afresh when Sources starts preparing it, so it checks back until that's done.
                          key={preparing?.has(source.id) ? `${source.id}:preparing` : source.id}
                          source={source}
                          preparing={preparing?.has(source.id) ?? false}
                          checking={preparing === null}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              ) : <p className="py-2 text-center text-xs text-muted-foreground">No materials saved for this course yet.</p>}
            </div>
          </section>
        );
      })}
    </div>
  );
}

function SourceState({ source }: { source: CourseSource }) {
  if (source.status === "ready") return <span className="mt-1 inline-flex items-center gap-1 text-[11px] text-emerald-700 dark:text-emerald-400"><FileCheck2 className="size-3" /> Ready for AI</span>;
  if (source.status === "failed") return <span className="mt-1 inline-flex items-center gap-1 text-[11px] text-destructive"><TriangleAlert className="size-3" /> {source.error || "Could not read this file"}</span>;
  if (source.status === "pending") return <span className="mt-1 inline-flex items-center gap-1 text-[11px] text-muted-foreground"><Clock className="size-3" /> Uploaded · not read yet</span>;
  return <span className="mt-1 inline-flex items-center gap-1 text-[11px] text-muted-foreground"><LoaderCircle className="size-3 animate-spin" /> Reading and indexing</span>;
}

async function digestFile(file: File) {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
