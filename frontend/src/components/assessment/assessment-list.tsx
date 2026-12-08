"use client";

import { cn } from "cn";
import { CircleAlert, ListChecks, Trash2 } from "lucide-react";
import Link from "next/link";
import { unstable_rethrow, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, useTransition } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Spinner } from "@/components/ui/spinner";
import { deleteAssessments } from "@/lib/assessments/actions";
import { assessmentTitle } from "@/lib/assessments/draft";
import type { AssessmentListItem } from "@/lib/assessments/queries";
import { timeAgo } from "@/lib/time";

type Failure = { id: string; title: string; error: string };

/**
 * The professor's assessments, most recently updated first. Each row opens the
 * assessment. When `selectable`, a Select button puts the list in selection
 * mode: each row is a checkbox instead, and the selected assessments can be
 * deleted together.
 */
export function AssessmentList({
  assessments,
  selectable = false,
}: {
  assessments: AssessmentListItem[];
  selectable?: boolean;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const [selecting, setSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [error, setError] = useState<string>();
  const [failures, setFailures] = useState<Failure[]>([]);
  const [isDeleting, startDeleting] = useTransition();

  // Only assessments still in the list count, so deleted ones drop out on their own.
  const selected = assessments.filter((assessment) => selectedIds.has(assessment.id));
  const count = selected.length;
  const allSelected = count > 0 && count === assessments.length;
  const fileCount = selected.reduce((total, assessment) => total + assessment.fileCount, 0);

  function toggle(id: string, checked: boolean) {
    setSelectedIds((current) => {
      const next = new Set(current);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function stopSelecting() {
    setSelecting(false);
    setSelectedIds(new Set());
    setFailures([]);
  }

  function handleDelete() {
    const ids = selected.map((assessment) => assessment.id);
    // Remember the names now: the ones that are deleted leave the list.
    const titles = new Map(selected.map((assessment) => [assessment.id, assessmentTitle(assessment.examName)]));
    setError(undefined);
    startDeleting(async () => {
      try {
        const result = await deleteAssessments(ids);
        if (result.error) {
          setError(result.error);
          return;
        }
        setConfirmOpen(false);
        setFailures(
          result.failed.map((failure) => ({ ...failure, title: titles.get(failure.id) ?? "An assessment" })),
        );
        // Those that couldn't be deleted stay selected, to try again.
        setSelectedIds(new Set(result.failed.map((failure) => failure.id)));
        if (result.failed.length === 0) setSelecting(false);
        if (result.deleted.length > 0) {
          // The page shows the "deleted" banner with this count.
          const params = new URLSearchParams(searchParams.toString());
          params.set("deleted", String(result.deleted.length));
          router.replace(`${pathname}?${params}`, { scroll: false });
        }
      } catch (cause) {
        // Let Next.js carry out a redirect (to the login page, say).
        unstable_rethrow(cause);
        console.error("Delete failed:", cause);
        setError("The assessments couldn't be deleted. Check your connection and try again.");
      }
    });
  }

  const what = count === 1 ? "the assessment and its uploaded files" : `${count} assessments and their uploaded files`;
  const files = fileCount > 0 ? ` (${fileCount} ${fileCount === 1 ? "file" : "files"})` : "";

  return (
    <div className="flex flex-col gap-3">
      {selecting ? (
        <div
          role="toolbar"
          aria-label="Selected assessments"
          className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-muted/40 px-4 py-2.5"
        >
          <label className="flex cursor-pointer items-center gap-3 text-sm font-medium">
            <Checkbox
              checked={allSelected}
              indeterminate={count > 0 && !allSelected}
              onCheckedChange={(checked) =>
                setSelectedIds(checked ? new Set(assessments.map((assessment) => assessment.id)) : new Set())
              }
              disabled={isDeleting}
              aria-label="Select all"
            />
            Select all
          </label>
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {count} selected
          </p>
          <div className="ml-auto flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={stopSelecting} disabled={isDeleting}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              size="sm"
              onClick={() => {
                setError(undefined);
                setConfirmOpen(true);
              }}
              disabled={count === 0 || isDeleting}
            >
              <Trash2 />
              Delete {count}
            </Button>
          </div>
        </div>
      ) : selectable ? (
        <div className="flex justify-end">
          <Button variant="outline" size="sm" onClick={() => setSelecting(true)}>
            <ListChecks />
            Select
          </Button>
        </div>
      ) : null}

      {failures.length > 0 && (
        <Alert variant="destructive">
          <CircleAlert />
          <AlertTitle>
            {failures.length === 1
              ? "1 assessment couldn't be deleted"
              : `${failures.length} assessments couldn't be deleted`}
          </AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4">
              {failures.map((failure) => (
                <li key={failure.id}>
                  <span className="font-medium">{failure.title}</span>: {failure.error}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <ul className="divide-y rounded-xl border">
        {assessments.map((assessment) => (
          <AssessmentRow
            key={assessment.id}
            assessment={assessment}
            selecting={selecting}
            checked={selectedIds.has(assessment.id)}
            disabled={isDeleting}
            onCheckedChange={(checked) => toggle(assessment.id, checked)}
          />
        ))}
      </ul>

      <AlertDialog
        open={confirmOpen}
        onOpenChange={(open) => {
          if (isDeleting) return;
          setConfirmOpen(open);
          setError(undefined);
        }}
      >
        <AlertDialogContent className="workspace-theme">
          <AlertDialogHeader>
            <AlertDialogTitle>
              {count === 1 ? "Delete 1 assessment?" : `Delete ${count} assessments?`}
            </AlertDialogTitle>
            <AlertDialogDescription>
              This permanently deletes {what}
              {files}. This can&apos;t be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isDeleting}>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={handleDelete} disabled={isDeleting}>
              {isDeleting && <Spinner />}
              {count === 1 ? "Delete 1 assessment" : `Delete ${count} assessments`}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function AssessmentRow({
  assessment,
  selecting,
  checked,
  disabled,
  onCheckedChange,
}: {
  assessment: AssessmentListItem;
  selecting: boolean;
  checked: boolean;
  disabled: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  const title = assessmentTitle(assessment.examName);
  const content = (
    <div className="flex min-w-0 flex-1 flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {selecting ? (
            <span className="truncate font-medium">{title}</span>
          ) : (
            // after:inset-0 stretches the link over the whole row, so the row is clickable.
            <Link
              href={`/workspace/assessments/${assessment.id}`}
              className="truncate font-medium outline-none after:absolute after:inset-0"
            >
              {title}
            </Link>
          )}
          <Badge variant="secondary" className="shrink-0">
            {capitalize(assessment.status)}
          </Badge>
        </div>
        <p className="truncate text-sm text-muted-foreground">{describe(assessment)}</p>
      </div>
      <p className="shrink-0 text-sm text-muted-foreground">
        Updated <time dateTime={assessment.updatedAt}>{timeAgo(assessment.updatedAt)}</time>
      </p>
    </div>
  );

  return (
    <li
      className={cn(
        "relative transition-colors first:rounded-t-xl last:rounded-b-xl hover:bg-muted/50 has-[a:focus-visible]:ring-3 has-[a:focus-visible]:ring-ring/50 has-[a:focus-visible]:ring-inset",
        selecting && checked && "bg-accent/60 hover:bg-accent/60",
      )}
    >
      {selecting ? (
        // The whole row is the checkbox's label, so clicking anywhere on it toggles it.
        <label className="flex cursor-pointer items-center gap-3 px-4 py-3.5">
          <Checkbox
            checked={checked}
            onCheckedChange={(value) => onCheckedChange(value === true)}
            disabled={disabled}
            aria-label={`Select ${title}`}
          />
          {content}
        </label>
      ) : (
        <div className="flex items-center px-4 py-3.5">{content}</div>
      )}
    </li>
  );
}

/** For example: "CMPS 297U · 60 min · 2 versions · 3 files". */
function describe(assessment: AssessmentListItem) {
  const { courseCode, durationMinutes, numberOfVersions, fileCount } = assessment;
  return [
    courseCode ?? "No course",
    durationMinutes && `${durationMinutes} min`,
    `${numberOfVersions} ${numberOfVersions === 1 ? "version" : "versions"}`,
    fileCount > 0 && `${fileCount} ${fileCount === 1 ? "file" : "files"}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

function capitalize(text: string) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
