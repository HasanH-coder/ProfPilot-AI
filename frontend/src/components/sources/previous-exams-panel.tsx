"use client";

import { ChevronDown, ChevronUp, ListChecks, LoaderCircle, Sparkles, Trash2, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { FileDropzone } from "@/components/assessment/file-dropzone";
import { FileTypeIcon } from "@/components/assessment/file-type-icon";
import { LevelDefinitionsBox } from "@/components/sources/level-definitions-box";
import { PredictionAccuracyTable } from "@/components/sources/prediction-accuracy";
import { RatingEditor } from "@/components/sources/rating-editor";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiRequest, errorMessage } from "@/lib/api/client";
import { ASSESSMENT_FILES_BUCKET, checkFile, formatFileSize, safeFileName } from "@/lib/documents/files";
import type { RatedExam } from "@/lib/rated-exams/types";
import { findCourseSource, recordCourseSource, removeCourseSource } from "@/lib/sources/actions";
import type { CourseSource, SourceStatus } from "@/lib/sources/types";
import { createClient } from "@/lib/supabase/client";
import { cn } from "@/lib/utils";

type StatusReply = { status: SourceStatus; error: string | null; pageCount: number | null; title: string | null };

async function digestFile(file: File) {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

type PanelProps = { courseId: string; courseCode: string; professorId: string; initialFiles: CourseSource[] };

/**
 * A course's previous exams. The professor saves an exam, then says how hard each question was for their
 * students; ProfPilot uses those ratings to know what easy, medium and hard mean for them. Exams ProfPilot
 * writes are listed here too, so the professor can later enter how students really did.
 */
export function PreviousExamsPanel({ courseId, courseCode, professorId, initialFiles }: PanelProps) {
  const [files, setFiles] = useState(initialFiles);
  const [exams, setExams] = useState<RatedExam[] | null>(null);
  const [activity, setActivity] = useState<string | null>(null);
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [openId, setOpenId] = useState<string | null>(null);
  const page = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    page.current = controller;
    apiRequest<RatedExam[]>(`/api/courses/${courseId}/rated-exams`, { signal: controller.signal })
      .then(setExams)
      .catch((error) => {
        if (!controller.signal.aborted) setActivity(errorMessage(error, "The rated exams couldn't be loaded."));
      });
    return () => controller.abort();
  }, [courseId]);

  const setWorking = (id: string, working: boolean) =>
    setBusy((current) => {
      const next = new Set(current);
      if (working) next.add(id);
      else next.delete(id);
      return next;
    });

  const replaceExam = useCallback((exam: RatedExam) => {
    setExams((current) => (current ? [exam, ...current.filter((item) => item.id !== exam.id)].sort(byTitleOrder) : [exam]));
  }, []);

  function updateFile(file: CourseSource) {
    setFiles((current) => [file, ...current.filter((item) => item.id !== file.id)]);
  }

  async function pollUntilRead(file: CourseSource) {
    const signal = page.current?.signal;
    for (let attempt = 0; attempt < 400 && signal && !signal.aborted; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      try {
        const status = await apiRequest<StatusReply>(`/api/documents/${file.id}/status`, { signal });
        updateFile({ ...file, ...status });
        if (status.status === "ready" || status.status === "failed") return;
      } catch {
        return; // the page was left; the state shows on the next visit
      }
    }
  }

  async function startReading(file: CourseSource) {
    try {
      await apiRequest(`/api/documents/${file.id}/processing`, { method: "POST", freshSession: true });
      void pollUntilRead(file);
    } catch (error) {
      setActivity(`${file.name} is uploaded, but reading it couldn't start. ${errorMessage(error)}`);
    }
  }

  // Reading that was interrupted (the tab closed) starts again; the backend ignores a file it is still reading.
  // Started from a callback, not the effect's body: reading updates state once the request answers.
  useEffect(() => {
    const waiting = initialFiles.filter((file) => file.status === "pending" || file.status === "processing");
    if (waiting.length === 0) return;
    void Promise.resolve().then(() => {
      for (const file of waiting) void startReading(file);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for the files the page opened with
  }, []);

  async function addFiles(chosen: File[]) {
    for (const file of chosen) {
      const checked = checkFile(file);
      if (checked.error) {
        setActivity(checked.error);
        continue;
      }
      setActivity(`Uploading ${file.name}…`);
      try {
        const sha256 = await digestFile(file);
        const duplicate = await findCourseSource(courseId, sha256, "previous_exam");
        if (duplicate.source) {
          updateFile(duplicate.source);
          setActivity(`${file.name} is already saved for this course.`);
          continue;
        }
        const storagePath = `${professorId}/${courseId}/sources/${crypto.randomUUID()}-${safeFileName(file.name)}`;
        const storage = createClient().storage.from(ASSESSMENT_FILES_BUCKET);
        const { error: uploadError } = await storage.upload(storagePath, new File([file], file.name, { type: checked.contentType }));
        if (uploadError) throw uploadError;
        let saved;
        try {
          saved = await recordCourseSource({ courseId, storagePath, originalName: file.name, sha256, category: "previous_exam" });
        } catch (error) {
          await storage.remove([storagePath]);
          throw error;
        }
        if (!saved.source) {
          await storage.remove([storagePath]);
          throw new Error(saved.error);
        }
        updateFile(saved.source);
        setActivity(saved.duplicate ? `${file.name} is already saved for this course.` : `Reading ${file.name}…`);
        if (!saved.duplicate) void startReading(saved.source);
      } catch (error) {
        console.error("Previous exam upload failed:", error);
        setActivity(errorMessage(error, `Couldn't add ${file.name}. Try again.`));
      }
    }
  }

  async function listQuestions(file: CourseSource) {
    setWorking(file.id, true);
    setActivity(`Listing the questions of ${file.name}…`);
    try {
      const exam = await apiRequest<RatedExam>("/api/rated-exams", { method: "POST", body: { documentId: file.id }, freshSession: true });
      replaceExam(exam);
      setOpenId(exam.id);
      setActivity(null);
    } catch (error) {
      setActivity(errorMessage(error, "The questions couldn't be listed. Please try again."));
    } finally {
      setWorking(file.id, false);
    }
  }

  async function removeFile(file: CourseSource) {
    if (!window.confirm(`Remove “${file.name}” and its ratings from this course?`)) return;
    const result = await removeCourseSource(file.id);
    if (result.error) {
      setActivity(result.error);
      return;
    }
    setFiles((current) => current.filter((item) => item.id !== file.id));
    setExams((current) => current?.filter((exam) => exam.documentId !== file.id) ?? current);
  }

  async function removeGenerated(exam: RatedExam) {
    if (!window.confirm(`Remove “${exam.title}” from this list?`)) return;
    try {
      await apiRequest(`/api/rated-exams/${exam.id}`, { method: "DELETE" });
      setExams((current) => current?.filter((item) => item.id !== exam.id) ?? current);
    } catch (error) {
      setActivity(errorMessage(error, "It couldn't be removed. Please try again."));
    }
  }

  const examOf = (file: CourseSource) => exams?.find((exam) => exam.documentId === file.id);
  const generated = (exams ?? []).filter((exam) => exam.origin === "generated");
  const titleId = `previous-exams-${courseId}`;
  const hasOpenExam = exams?.some((exam) => exam.id === openId);

  const toggle = (id: string) => setOpenId((current) => (current === id ? null : id));

  return (
    // The Home page links here (#course-<id>).
    <section
      id={`course-${courseId}`}
      className={cn("min-w-0 scroll-mt-24 overflow-hidden rounded-2xl border bg-card shadow-sm", hasOpenExam && "lg:col-span-full")}
    >
      <div className="border-b bg-gradient-to-br from-primary/[0.08] via-card to-card px-5 py-4">
        <h3 id={titleId} className="font-heading text-lg font-semibold">{courseCode}</h3>
        <p className="text-xs text-muted-foreground">
          Save your previous exams and say how hard each question was. Easy, medium and hard then mean what they meant for your students.
        </p>
      </div>
      <div className="space-y-4 p-5">
        <FileDropzone labelledBy={titleId} onFiles={(chosen) => void addFiles(chosen)} />
        {activity && <p className="text-xs text-muted-foreground" role="status">{activity}</p>}
        <LevelDefinitionsBox
          courseId={courseId}
          canRerate={(exams ?? []).some((exam) => exam.origin === "uploaded" && exam.questions.length > 0)}
          onRerated={setExams}
        />

        {files.length === 0 && generated.length === 0 ? (
          <p className="py-2 text-center text-xs text-muted-foreground">No previous exams saved for this course yet.</p>
        ) : (
          <ul className="divide-y rounded-xl border">
            {files.map((file) => {
              const exam = examOf(file);
              const open = exam !== undefined && openId === exam.id;
              return (
                <li key={file.id} className="p-3">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <FileTypeIcon name={file.name} />
                    <div className="min-w-0 flex-1">
                      <p className={cn("truncate font-medium", open ? "text-base font-semibold" : "text-sm")} title={file.name}>{exam?.title ?? file.title ?? file.name}</p>
                      <p className="truncate text-xs text-muted-foreground">
                        {file.name}{file.size !== null ? ` · ${formatFileSize(file.size)}` : ""}
                      </p>
                      <FileState file={file} />
                    </div>
                    {exam && (
                      <Badge variant={exam.unratedCount === 0 ? "default" : "secondary"}>
                        {exam.ratedCount} of {exam.questions.length} rated
                      </Badge>
                    )}
                    {file.status === "ready" && (
                      exam ? (
                        <Button variant="outline" size="sm" aria-expanded={open} onClick={() => toggle(exam.id)}>
                          {open ? <ChevronUp /> : <ChevronDown />} {open ? "Close" : "Rate questions"}
                        </Button>
                      ) : (
                        <Button variant="outline" size="sm" disabled={busy.has(file.id) || exams === null} onClick={() => void listQuestions(file)}>
                          {busy.has(file.id) ? <LoaderCircle className="animate-spin" /> : <ListChecks />} Rate questions
                        </Button>
                      )
                    )}
                    <Button variant="ghost" size="icon-sm" aria-label={`Remove ${file.name}`} onClick={() => void removeFile(file)}>
                      <Trash2 />
                    </Button>
                  </div>
                  {exam && open && (
                    <div className="mt-3"><RatingEditor key={`${exam.id}:${exam.ratedCount}`} exam={exam} onSaved={replaceExam} /></div>
                  )}
                </li>
              );
            })}
            {generated.map((exam) => {
              const open = openId === exam.id;
              return (
                <li key={exam.id} className="p-3">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <Sparkles className="size-5 shrink-0 text-primary" aria-hidden="true" />
                    <div className="min-w-0 flex-1">
                      <p className={cn("truncate font-medium", open ? "text-base font-semibold" : "text-sm")} title={exam.title}>{exam.title}</p>
                      <p className="text-xs text-muted-foreground">
                        {exam.ratedCount > 0
                          ? `${exam.ratedCount} of ${exam.questions.length} questions have your results or your confirmed level.`
                          : "Levels are ProfPilot's expectations, not results. Enter how students did, or confirm the levels you agree with, to make them count."}
                      </p>
                    </div>
                    {exam.ratedCount === 0 && <Badge variant="outline">Predicted</Badge>}
                    <Button variant="outline" size="sm" aria-expanded={open} onClick={() => toggle(exam.id)}>
                      {open ? <ChevronUp /> : <ChevronDown />} {open ? "Close" : "Enter results"}
                    </Button>
                    <Button variant="ghost" size="icon-sm" aria-label={`Remove ${exam.title}`} onClick={() => void removeGenerated(exam)}>
                      <Trash2 />
                    </Button>
                  </div>
                  {open && <div className="mt-3"><RatingEditor key={`${exam.id}:${exam.ratedCount}`} exam={exam} onSaved={replaceExam} /></div>}
                </li>
              );
            })}
          </ul>
        )}
        {generated.length > 0 && <PredictionAccuracyTable exams={generated} />}
      </div>
    </section>
  );
}

const byTitleOrder = (a: RatedExam, b: RatedExam) => a.title.localeCompare(b.title);

function FileState({ file }: { file: CourseSource }) {
  if (file.status === "ready") return null;
  if (file.status === "failed")
    return <span className="mt-1 inline-flex items-center gap-1 text-[11px] text-destructive"><TriangleAlert className="size-3" /> {file.error || "Could not read this file"}</span>;
  return <span className="mt-1 inline-flex items-center gap-1 text-[11px] text-muted-foreground"><LoaderCircle className="size-3 animate-spin" /> Reading…</span>;
}
