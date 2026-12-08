"use client";

import {
  ArrowRight,
  BookOpenCheck,
  CircleAlert,
  CircleCheck,
  Save,
} from "lucide-react";
import { unstable_rethrow, useRouter, useSearchParams } from "next/navigation";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  useTransition,
  type FormEvent,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";

import { AdditionalNotes } from "@/components/assessment/additional-notes";
import { AssessmentBasics } from "@/components/assessment/assessment-basics";
import { AssessmentPrompt } from "@/components/assessment/assessment-prompt";
import { AssessmentSummary } from "@/components/assessment/assessment-summary";
import {
  DIFFICULTY_NOT_SPECIFIED,
  DifficultyDistribution,
  difficultyDistributionValue,
  difficultyPercentages,
  type DifficultyDistributionValue,
} from "@/components/assessment/difficulty-distribution";
import { DocumentUploadSection } from "@/components/assessment/document-upload-section";
import {
  durationInMinutes,
  durationValue,
  ExamDuration,
  type DurationValue,
} from "@/components/assessment/exam-duration";
import { FormSection, type SectionState } from "@/components/assessment/form-section";
import { ImproveWithAi } from "@/components/assessment/improve-with-ai";
import {
  LEARNING_FOCUS_DEFAULT,
  LearningFocus,
  learningFocusDraft,
  learningFocusValue,
  type LearningFocusValue,
} from "@/components/assessment/learning-focus";
import {
  QuestionDistribution,
  type DistributionValue,
} from "@/components/assessment/question-distribution";
import { SetupAssistant, SetupAssistantPrompt } from "@/components/assessment/setup-assistant";
import { useAssessmentDraft } from "@/components/assessment/use-assessment-draft";
import { useDocumentAnalysis } from "@/components/assessment/use-document-analysis";
import { uploadedCount, useDocumentUploads } from "@/components/assessment/use-document-uploads";
import {
  versionCount,
  VersionSelector,
  versionValue,
  type VersionValue,
} from "@/components/assessment/version-selector";
import { CourseSourceSelector } from "@/components/sources/course-source-selector";
import { Checkbox } from "@/components/ui/checkbox";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError, apiRequest, errorMessage } from "@/lib/api/client";
import type { AiStatus } from "@/lib/api/types";
import {
  saveAssessmentDraft,
  type DraftLocation,
  type SaveDraftResult,
} from "@/lib/assessments/actions";
import {
  describeSettings,
  validateAssessmentDraft,
  type AssessmentDraft,
  type AssessmentDraftErrors,
  type BloomDistribution,
} from "@/lib/assessments/draft";
import type { Course } from "@/lib/courses/queries";
import { tidyAssessmentFiles } from "@/lib/documents/actions";
import type { DocumentCategory, DocumentFile } from "@/lib/documents/files";
import type { RatedSummary } from "@/lib/rated-exams/types";
import { setAssessmentSourceDocuments, setAssessmentUseRatedExams } from "@/lib/sources/actions";
import type { CourseSource } from "@/lib/sources/types";
import { cn } from "@/lib/utils";

/** Everything the professor has entered, including UI choices such as "Custom". */
type FormValues = {
  /** Course sources chosen for this assessment; saved apart from the draft. */
  sourceIds: string[];
  /** Write from the course's rated exams (saved in Sources) instead of previous exams uploaded here. */
  useRatedExams: boolean;
  courseId: string | null;
  examName: string;
  duration: DurationValue;
  distribution: DistributionValue;
  versions: VersionValue;
  difficulty: DifficultyDistributionValue;
  learningFocus: LearningFocusValue;
  additionalNotes: string;
  professorPrompt: string;
};

const EMPTY_FORM: FormValues = {
  sourceIds: [],
  useRatedExams: true,
  courseId: null,
  examName: "",
  duration: { choice: "none", customMinutes: "" },
  distribution: { enabled: false, mcqPercentage: 50 },
  versions: { choice: "1", customCount: "" },
  difficulty: DIFFICULTY_NOT_SPECIFIED,
  learningFocus: LEARNING_FOCUS_DEFAULT,
  additionalNotes: "",
  professorPrompt: "",
};

/** Turns the form into the draft that is validated and saved. */
function toDraft(values: FormValues): AssessmentDraft {
  const { distribution } = values;
  return {
    courseId: values.courseId,
    examName: values.examName,
    durationMinutes: durationInMinutes(values.duration),
    mcqPercentage: distribution.enabled ? distribution.mcqPercentage : null,
    subjectivePercentage: distribution.enabled
      ? 100 - distribution.mcqPercentage
      : null,
    numberOfVersions: versionCount(values.versions),
    ...difficultyPercentages(values.difficulty),
    ...learningFocusDraft(values.learningFocus),
    additionalNotes: values.additionalNotes,
    professorPrompt: values.professorPrompt,
  };
}

/** The reverse of toDraft, to reopen a saved draft. */
function toFormValues(draft: AssessmentDraft, sourceIds: string[] = [], useRatedExams = true): FormValues {
  return {
    sourceIds,
    useRatedExams,
    courseId: draft.courseId,
    examName: draft.examName,
    duration: durationValue(draft.durationMinutes),
    // Without a saved split, the slider starts at 50/50 when it's switched on.
    distribution:
      draft.mcqPercentage === null
        ? { enabled: false, mcqPercentage: 50 }
        : { enabled: true, mcqPercentage: draft.mcqPercentage },
    versions: versionValue(draft.numberOfVersions),
    difficulty: difficultyDistributionValue(draft),
    learningFocus: learningFocusValue(draft),
    additionalNotes: draft.additionalNotes,
    professorPrompt: draft.professorPrompt,
  };
}

/** Which part of the form each draft field belongs to (for highlighting changes). */
const FIELD_GROUPS: Record<string, string> = {
  courseId: "basics",
  examName: "basics",
  durationMinutes: "duration",
  mcqPercentage: "distribution",
  subjectivePercentage: "distribution",
  numberOfVersions: "versions",
  easyPercentage: "difficulty",
  mediumPercentage: "difficulty",
  hardPercentage: "difficulty",
  learningFocus: "learningFocus",
  bloomDistribution: "learningFocus",
  additionalNotes: "notes",
  professorPrompt: "prompt",
};

/** The form's cards, which the professor can close and open independently. */
type SectionId =
  | "basics"
  | "courseMaterial"
  | "previousExams"
  | "examDesign"
  | "notes"
  | "attachments"
  | "prompt";

/** Open at first: what most assessments need. The optional extras start closed. */
const INITIALLY_OPEN: readonly SectionId[] = ["basics", "courseMaterial", "examDesign", "prompt"];

/** The card each field error is shown in, so a closed card can be opened to reveal it. */
const ERROR_SECTIONS: Record<keyof AssessmentDraftErrors, SectionId> = {
  courseId: "basics",
  examName: "basics",
  durationMinutes: "examDesign",
  distribution: "examDesign",
  numberOfVersions: "examDesign",
  difficultyDistribution: "examDesign",
  bloomDistribution: "examDesign",
  additionalNotes: "notes",
  professorPrompt: "prompt",
};

const sectionsWithErrors = (errors: AssessmentDraftErrors) =>
  (Object.keys(errors) as (keyof AssessmentDraftErrors)[]).map((field) => ERROR_SECTIONS[field]);

const filesSummary = (count: number, none: string) =>
  count === 0 ? none : `${count} ${count === 1 ? "file" : "files"} uploaded`;

/**
 * Puts changes from the AI assistant into the form, one part at a time, so
 * anything else the professor is editing at that moment is left alone.
 */
function applyChanges(
  current: FormValues,
  setup: AssessmentDraft,
  fields: Set<string>,
  sourceIds: string[],
): FormValues {
  const next = { ...current };
  if (fields.has("courseId") && setup.courseId !== current.courseId) {
    next.courseId = setup.courseId;
    // Sources belong to one course, so another course starts with none.
    next.sourceIds = [];
  }
  // After the course, so sources chosen for a new course in the same turn are kept.
  if (fields.has("sourceIds")) next.sourceIds = sourceIds;
  if (fields.has("examName")) next.examName = setup.examName;
  if (fields.has("durationMinutes"))
    next.duration = durationValue(setup.durationMinutes);
  if (fields.has("mcqPercentage") || fields.has("subjectivePercentage")) {
    next.distribution =
      setup.mcqPercentage === null
        ? { ...current.distribution, enabled: false }
        : { enabled: true, mcqPercentage: setup.mcqPercentage };
  }
  if (fields.has("numberOfVersions"))
    next.versions = versionValue(setup.numberOfVersions);
  if (
    fields.has("easyPercentage") ||
    fields.has("mediumPercentage") ||
    fields.has("hardPercentage")
  ) {
    next.difficulty =
      setup.easyPercentage === null
        ? { ...current.difficulty, enabled: false }
        : difficultyDistributionValue(setup);
  }
  if (fields.has("learningFocus") || fields.has("bloomDistribution"))
    next.learningFocus = learningFocusValue(setup);
  if (fields.has("additionalNotes"))
    next.additionalNotes = setup.additionalNotes;
  if (fields.has("professorPrompt"))
    next.professorPrompt = setup.professorPrompt;
  return next;
}

/** A saved draft, reopened for editing. */
export type SavedAssessment = DraftLocation & {
  draft: AssessmentDraft;
  files: DocumentFile[];
  /** The course sources the draft uses. */
  sourceIds?: string[];
  /** Whether it is written from the course's rated exams (on unless the professor unticked it). */
  useRatedExams?: boolean;
  /** ProfPilot's Bloom's split from the latest plan, shown while the focus is Automatic. */
  bloomRecommendation?: BloomDistribution | null;
};

/** What is saved, to tell whether anything changed since. */
const snapshotOf = (values: FormValues) => JSON.stringify({ ...toDraft(values), sourceIds: values.sourceIds, useRatedExams: values.useRatedExams });

// A new, untouched form has nothing to save.
const EMPTY_SNAPSHOT = snapshotOf(EMPTY_FORM);

const assessmentPath = (id: string) => `/workspace/assessments/${id}`;

// The first save of a new assessment reopens the form at the draft's own
// address. This flag lets the reopened form give keyboard focus back to Save draft.
let refocusSaveButton = false;

const subscribeNever = () => () => {};

/**
 * False in the server-rendered page until React has hydrated it, then true (and
 * true at once when the form opens by client-side navigation). Before hydration
 * the fields are plain HTML: what is typed there, or put back by the browser,
 * shows on screen but never reaches the form's state, and React clears it at the
 * next change, so it was silently not saved.
 */
const useHydrated = () => useSyncExternalStore(subscribeNever, () => true, () => false);

type AssessmentFormProps = {
  courses: Course[];
  /** The professor's course sources, from every course. */
  sources?: CourseSource[];
  /** Per course: how many questions carry the professor's own difficulty evidence (see Sources). */
  ratedSummaries?: Record<string, RatedSummary>;
  /** The draft to edit. Left out when creating a new assessment. */
  saved?: SavedAssessment;
};

export function AssessmentForm({ courses, sources = [], ratedSummaries = {}, saved }: AssessmentFormProps) {
  const router = useRouter();
  const hydrated = useHydrated();
  const formRef = useRef<HTMLFormElement>(null);
  const saveButtonRef = useRef<HTMLButtonElement>(null);
  const openAssistantRef = useRef<HTMLButtonElement>(null);
  // Set when the professor opens or closes Set up with AI, to move focus after.
  const focusAfterToggle = useRef(false);
  const [values, setValues] = useState(() =>
    saved ? toFormValues(saved.draft, saved.sourceIds, saved.useRatedExams) : EMPTY_FORM,
  );
  // The draft as it was last saved (or opened), to tell whether anything changed since.
  const [savedSnapshot, setSavedSnapshot] = useState(() =>
    saved ? snapshotOf(toFormValues(saved.draft, saved.sourceIds, saved.useRatedExams)) : null,
  );
  // Field errors appear after the first attempt to save, then update while editing.
  const [showErrors, setShowErrors] = useState(false);
  const [saveResult, setSaveResult] = useState<SaveDraftResult>({});
  const [isSaving, startSaving] = useTransition();
  const [savingFor, setSavingFor] = useState<"stay" | "continue">("stay");
  // Stops a quick second click from saving twice.
  const saveInProgress = useRef(false);
  // The sidebar's AI Assistant link opens Set up with AI (?assistant=setup),
  // including when this page is already open.
  const assistantRequested = useSearchParams().get("assistant") === "setup";
  const [assistantOpen, setAssistantOpen] = useState(assistantRequested);
  const [assistantRequestSeen, setAssistantRequestSeen] = useState(assistantRequested);
  if (assistantRequested !== assistantRequestSeen) {
    setAssistantRequestSeen(assistantRequested);
    if (assistantRequested) setAssistantOpen(true);
  }
  // Which cards are open: presentation only. The assessment itself lives in
  // `values` and `uploads`, and a closed card's content stays mounted.
  const [openSections, setOpenSections] = useState<ReadonlySet<SectionId>>(() => new Set(INITIALLY_OPEN));
  // While a voice call runs, saving must never reload the page (that would end the call).
  const callActive = useRef(false);
  const [highlighted, setHighlighted] = useState<Set<string>>(() => new Set());
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const autosaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // The latest values, for callbacks that run later (voice tools, autosave).
  const latestValues = useRef(values);
  useEffect(() => {
    latestValues.current = values;
  });
  // The draft's id, once it exists (a new assessment gets one on its first upload or save).
  const [draftId, setDraftId] = useState<string | null>(
    saved?.examProjectId ?? null,
  );

  const getDraftLocation = useAssessmentDraft(saved ?? null, {
    courseId: values.courseId,
    examName: values.examName,
  });
  const getDraft = useCallback(async () => {
    const result = await getDraftLocation();
    if (result.draft) setDraftId(result.draft.examProjectId);
    return result;
  }, [getDraftLocation]);
  const uploads = useDocumentUploads(saved?.files ?? [], getDraft);
  // Remove any file an interrupted upload left in the draft's folders.
  const savedId = saved?.examProjectId;
  useEffect(() => {
    if (savedId) void tidyAssessmentFiles(savedId).catch(() => undefined);
  }, [savedId]);
  const uploadedIds = uploads.items.flatMap((item) =>
    item.documentId ? [item.documentId] : [],
  );
  const analysis = useDocumentAnalysis(draftId, uploadedIds);

  const draft = toDraft(values);
  const clientErrors = validateAssessmentDraft(draft);
  const errors = showErrors
    ? { ...clientErrors, ...saveResult.fieldErrors }
    : {};
  const course = courses.find((candidate) => candidate.id === values.courseId);
  const hasUnsavedChanges = snapshotOf(values) !== (savedSnapshot ?? EMPTY_SNAPSHOT);
  const courseSources = sources.filter((source) => source.courseId === values.courseId);
  // Shown and counted: the selected sources this page knows. Saving sends the whole selection and
  // the server keeps what is valid, so a source added after the page loaded (for example chosen by
  // Set up with AI) is saved, and appears with the refresh that follows the save.
  const selectedSourceIds = values.sourceIds.filter((id) => courseSources.some((source) => source.id === id));
  const saveFailed = Boolean(saveResult.error || saveResult.fieldErrors);
  // What closed cards show, derived from the form (never stored separately).
  const settings = describeSettings(draft);
  const fileCount = (category: DocumentCategory) => uploadedCount(uploads.items, category);
  const attachments = fileCount("additional_attachment");
  // The course's rated exams (Sources): when there are some, they can stand in for uploaded previous exams.
  const rated = values.courseId ? ratedSummaries[values.courseId] : undefined;
  // Only previous exams saved in Sources replace the ones uploaded here (as the backend does); rated exams
  // ProfPilot wrote calibrate difficulty but aren't style examples, so with only those, uploads still count.
  const usingRated = Boolean(rated && rated.sourceExams > 0 && values.useRatedExams);
  const setAside = usingRated ? fileCount("previous_exam") : 0;
  const materialFiles = fileCount("course_material");
  const materialSummary =
    [
      selectedSourceIds.length > 0 &&
        `${selectedSourceIds.length} ${selectedSourceIds.length === 1 ? "source" : "sources"} selected`,
      materialFiles > 0 && filesSummary(materialFiles, ""),
    ]
      .filter(Boolean)
      .join(" · ") || "No files uploaded";

  useEffect(() => {
    if (!refocusSaveButton) return;
    refocusSaveButton = false;
    if (document.activeElement === document.body)
      saveButtonRef.current?.focus();
  }, []);

  // Ask before the page is reloaded or closed while changes or uploads would be lost.
  const shouldWarnBeforeLeaving = hasUnsavedChanges || uploads.isBusy;
  useEffect(() => {
    if (!shouldWarnBeforeLeaving) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [shouldWarnBeforeLeaving]);

  function update(changes: Partial<FormValues>) {
    setValues((current) => ({ ...current, ...changes }));
    // A problem reported by the last save no longer applies once something changes.
    setSaveResult({});
  }

  function setSectionOpen(id: SectionId, open: boolean) {
    setOpenSections((current) => {
      const next = new Set(current);
      if (open) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  /** Opens every card that holds one of these errors, leaving the others as they are. */
  function openSectionsWithErrors(found: AssessmentDraftErrors) {
    const ids = sectionsWithErrors(found);
    if (ids.length > 0) setOpenSections((current) => new Set([...current, ...ids]));
  }

  /** Shows the errors (opening the cards they are in), then focuses the first field to fix. */
  function revealErrors(found: AssessmentDraftErrors) {
    flushSync(() => {
      setShowErrors(true);
      openSectionsWithErrors(found);
    });
    formRef.current
      ?.querySelector<HTMLElement>("[aria-invalid='true']:not(:disabled)")
      ?.focus();
  }

  function section(id: SectionId, summary: string): SectionState {
    return {
      open: openSections.has(id),
      onOpenChange: (open) => setSectionOpen(id, open),
      summary,
      hasError: sectionsWithErrors(errors).includes(id),
    };
  }

  /** Saves the form, creating the draft first if this is a new assessment. */
  async function saveDraft(
    target: FormValues = values,
  ): Promise<SaveDraftResult & { examProjectId?: string }> {
    try {
      const { draft: location, error } = await getDraft();
      if (!location)
        return {
          error: error ?? "Your draft couldn't be saved. Please try again.",
        };
      const result = await saveAssessmentDraft(location.examProjectId, toDraft(target));
      if (result.error || result.fieldErrors) return result;
      // After the draft, so the selection is checked against its saved course.
      const sourcesResult = await setAssessmentSourceDocuments(location.examProjectId, target.sourceIds);
      if (sourcesResult.error) return sourcesResult;
      const ratedResult = await setAssessmentUseRatedExams(location.examProjectId, target.useRatedExams);
      if (ratedResult.error) return ratedResult;
      return { examProjectId: location.examProjectId };
    } catch (error) {
      // For example, the session ended: Next.js then opens the login page.
      unstable_rethrow(error);
      console.error("Save failed:", error);
      return {
        error:
          "Your draft couldn't be saved. Check your connection and try again.",
      };
    }
  }

  function save() {
    if (saveInProgress.current || uploads.isBusy) return;

    if (Object.keys(clientErrors).length > 0) {
      revealErrors(clientErrors);
      return;
    }
    setShowErrors(true);

    saveInProgress.current = true;
    setSavingFor("stay");
    const snapshot = snapshotOf(values);
    startSaving(async () => {
      const result = await saveDraft();
      saveInProgress.current = false;
      startSaving(() => {
        const { examProjectId } = result;
        if (!examProjectId) {
          setSaveResult(result);
          if (result.fieldErrors) openSectionsWithErrors(result.fieldErrors);
          return;
        }
        setSaveResult({});
        setSavedSnapshot(snapshot);
        // A new assessment moves to its own edit address, so reloading the page
        // reopens it. Not during a voice call: moving reloads the form, which
        // would end the call (a later save moves instead). See persist().
        if (!saved && !callActive.current) {
          refocusSaveButton = true;
          router.replace(`${assessmentPath(examProjectId)}/edit`, {
            scroll: false,
          });
        }
      });
    });
  }

  /**
   * Saves without leaving the page (for the AI assistant and Improve with AI).
   * Returns the assessment's id, or null when the form has errors or saving failed.
   */
  async function persist(): Promise<string | null> {
    const current = latestValues.current;
    const currentErrors = validateAssessmentDraft(toDraft(current));
    if (Object.keys(currentErrors).length > 0) {
      revealErrors(currentErrors);
      return null;
    }
    const result = await saveDraft(current);
    if (!result.examProjectId) {
      setShowErrors(true);
      setSaveResult(result);
      if (result.fieldErrors) openSectionsWithErrors(result.fieldErrors);
      return null;
    }
    setSaveResult({});
    setSavedSnapshot(snapshotOf(current));
    // The address is left as it is. Rewriting it to the draft's edit address
    // without navigating (history.replaceState) made the next Server Action's
    // refresh() open the edit page instead: that remounted this form, which
    // closed Set up with AI and ended its voice call (right after the second
    // answer, at the duration question).
    return result.examProjectId;
  }

  /** Continue into plan review, starting interpretation when the setup needs it. */
  function continueToPlan() {
    if (saveInProgress.current || uploads.isBusy) return;
    saveInProgress.current = true;
    setSavingFor("continue");
    startSaving(async () => {
      try {
        const id = await persist();
        if (!id) return;
        const status = await apiRequest<AiStatus>(`/api/assessments/${id}/ai-status`);
        const interpreting = status.runs.some(
          (run) => run.kind === "interpretation" && run.status === "running",
        );
        if (!interpreting && (status.spec.status === "none" || status.spec.status === "stale")) {
          try {
            await apiRequest(`/api/assessments/${id}/interpretation`, {
              method: "POST",
              freshSession: true,
            });
          } catch (cause) {
            // A concurrent tab may have started the same job; the plan follows it.
            if (!(cause instanceof ApiError && cause.code === "job_running")) throw cause;
          }
        }
        router.push(`${assessmentPath(id)}/plan`);
      } catch (cause) {
        unstable_rethrow(cause);
        setSaveResult({ error: errorMessage(cause) });
      } finally {
        saveInProgress.current = false;
      }
    });
  }

  /** Puts the assistant's changes into the form, shows them, and saves them shortly after. */
  function applyAssistantChanges(
    setup: AssessmentDraft,
    changedFields: string[],
    sourceIds: string[],
  ) {
    const fields = new Set(changedFields);
    // Current right away: the next tool call in the same reply reads the form
    // before React has re-rendered it.
    latestValues.current = applyChanges(latestValues.current, setup, fields, sourceIds);
    setValues((current) => applyChanges(current, setup, fields, sourceIds));
    setSaveResult({});
    setHighlighted(
      new Set(
        changedFields.map((field) => FIELD_GROUPS[field]).filter(Boolean),
      ),
    );
    if (highlightTimer.current) clearTimeout(highlightTimer.current);
    highlightTimer.current = setTimeout(() => setHighlighted(new Set()), 2500);
    if (autosaveTimer.current) clearTimeout(autosaveTimer.current);
    autosaveTimer.current = setTimeout(() => void persist(), 800);
  }

  // A highlight around the parts of the form the assistant just changed.
  const changedBy = (group: string) =>
    cn(
      "rounded-xl transition-shadow duration-700",
      highlighted.has(group) &&
        "ring-2 ring-primary/35 ring-offset-4 ring-offset-background",
    );

  function openAssistant() {
    focusAfterToggle.current = true;
    setAssistantOpen(true);
  }

  function closeAssistant() {
    focusAfterToggle.current = true;
    setAssistantOpen(false);
    // Forget the sidebar's request in the address, so its link opens the panel again.
    const url = new URL(window.location.href);
    if (url.searchParams.get("assistant") === "setup") {
      url.searchParams.delete("assistant");
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    }
  }

  // The panel and its card take each other's place: keyboard focus follows.
  useEffect(() => {
    if (!focusAfterToggle.current) return;
    focusAfterToggle.current = false;
    const target = assistantOpen
      ? formRef.current?.querySelector<HTMLInputElement>("[data-setup-assistant] input")
      : openAssistantRef.current;
    target?.focus({ preventScroll: true });
  }, [assistantOpen]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    // React also delivers the New course dialog's submit here, because events
    // bubble through portals. That form handles itself.
    if (event.target !== event.currentTarget) return;
    event.preventDefault();
    // Pressing Enter in a field saves the draft without leaving the page.
    save();
  }

  return (
    <form
      ref={formRef}
      onSubmit={handleSubmit}
      noValidate
      // The form's state is the only copy of what was entered, so the browser
      // mustn't restore old values into the fields when the page is reloaded.
      autoComplete="off"
      // Nothing can be entered until React controls the fields (see useHydrated).
      inert={!hydrated}
      aria-busy={!hydrated || undefined}
      className="assessment-form"
    >
      <div className="assessment-fields">
        {assistantOpen ? (
          <SetupAssistant
            getSetup={() => toDraft(latestValues.current)}
            getSourceIds={() => latestValues.current.sourceIds}
            onApply={applyAssistantChanges}
            ensureDraft={async () =>
              (await getDraft()).draft?.examProjectId ?? null
            }
            onCallActiveChange={(active) => {
              callActive.current = active;
            }}
            onClose={closeAssistant}
          />
        ) : (
          <SetupAssistantPrompt
            onOpen={openAssistant}
            buttonRef={openAssistantRef}
          />
        )}

        <div className={changedBy("basics")}>
          <FormSection
            title="Course & Assessment Details"
            {...section(
              "basics",
              [course?.code, values.examName.trim()].filter(Boolean).join(" · ") || "No course or name yet",
            )}
          >
            <AssessmentBasics
              courses={courses}
              courseId={values.courseId}
              // Sources belong to one course, so another course starts with none.
              onCourseChange={(courseId) => update({ courseId, sourceIds: [] })}
              examName={values.examName}
              onExamNameChange={(examName) => update({ examName })}
              errors={errors}
            />
          </FormSection>
        </div>

        <DocumentUploadSection
          title="Course material"
          description="Upload lectures, notes, readings, assignments, or any material the assessment should be based on."
          category="course_material"
          uploads={uploads}
          analysis={analysis.documents}
          onRetryAnalysis={analysis.retry}
          section={section("courseMaterial", materialSummary)}
          footer={
            courseSources.length > 0 && (
              <div className="flex flex-col gap-2 border-t pt-3">
                <p className="text-sm font-medium">Or use material saved in Sources</p>
                <CourseSourceSelector
                  sources={courseSources}
                  selectedIds={selectedSourceIds}
                  // Keeps selected sources this page doesn't list yet (see selectedSourceIds).
                  onChange={(sourceIds) =>
                    update({ sourceIds: [...sourceIds, ...values.sourceIds.filter((id) => !selectedSourceIds.includes(id))] })
                  }
                />
              </div>
            )
          }
        />
        <DocumentUploadSection
          title="Previous assessments"
          section={section(
            "previousExams",
            usingRated && rated
              ? `Using ${rated.sourceExams} rated ${rated.sourceExams === 1 ? "exam" : "exams"} from Sources` +
                  (setAside > 0 ? ` · ${setAside} uploaded here set aside` : "")
              : filesSummary(fileCount("previous_exam"), "No previous assessments"),
          )}
          uploadsHidden={usingRated}
          header={
            rated &&
            rated.questions > 0 && (
              <label className="flex cursor-pointer items-start gap-3 rounded-xl border bg-accent/40 p-3">
                <Checkbox
                  checked={values.useRatedExams}
                  onCheckedChange={(checked) => update({ useRatedExams: checked === true })}
                  aria-label="Use my rated exams from Sources as the basis for easy, medium and hard"
                  className="mt-0.5"
                />
                <span className="text-sm">
                  <span className="block font-medium">Use my rated exams as the basis for easy, medium and hard</span>
                  <span className="block text-xs text-muted-foreground">
                    {rated.questions} rated {rated.questions === 1 ? "question" : "questions"} from {rated.exams}{" "}
                    {rated.exams === 1 ? "exam" : "exams"} in Sources ({rated.easy} easy, {rated.medium} medium, {rated.hard} hard).{" "}
                    {rated.sourceExams === 0
                      ? "They guide difficulty; previous exams uploaded below still guide the style."
                      : values.useRatedExams
                        ? "Untick to upload previous exams for this assessment only."
                        : "Ticked, they replace the files uploaded below."}
                  </span>
                  {setAside > 0 && (
                    <span className="mt-1 block text-xs font-medium text-amber-700 dark:text-amber-400" role="status">
                      {setAside} previous {setAside === 1 ? "exam" : "exams"} uploaded on this assessment{" "}
                      {setAside === 1 ? "is" : "are"} set aside while this is ticked. {setAside === 1 ? "It is" : "They are"}{" "}
                      kept, not deleted, and used again if you untick it.
                    </span>
                  )}
                </span>
              </label>
            )
          }
          description="Optional. Upload previous exams, quizzes, or answer keys so ProfPilot can learn your assessment style and difficulty. They guide the style; they aren't copied."
          category="previous_exam"
          uploads={uploads}
          analysis={analysis.documents}
          onRetryAnalysis={analysis.retry}
          footer={
            analysis.styleProfile && (
              <StyleNote>
                ProfPilot analysed {analysis.styleProfile.examsAnalyzed}{" "}
                previous{" "}
                {analysis.styleProfile.examsAnalyzed === 1 ? "exam" : "exams"}:{" "}
                {analysis.styleProfile.summary}
              </StyleNote>
            )
          }
        />
        <FormSection
          title="Exam design"
          description="Optional. Set only what you already know."
          {...section(
            "examDesign",
            [
              settings.duration,
              settings.versions && `${settings.versions} ${settings.versions === "1" ? "version" : "versions"}`,
              `${settings.learningFocus} learning focus`,
            ]
              .filter(Boolean)
              .join(" · "),
          )}
        >
          <div className={changedBy("duration")}>
            <ExamDuration
              value={values.duration}
              onChange={(duration) => update({ duration })}
              error={errors.durationMinutes}
            />
          </div>
          <div className={changedBy("distribution")}>
            <QuestionDistribution
              value={values.distribution}
              onChange={(distribution) => update({ distribution })}
              error={errors.distribution}
            />
          </div>
          <div className={changedBy("versions")}>
            <VersionSelector
              value={values.versions}
              onChange={(versions) => update({ versions })}
              error={errors.numberOfVersions}
            />
          </div>
          <div className={changedBy("difficulty")}>
            <DifficultyDistribution
              value={values.difficulty}
              onChange={(difficulty) => update({ difficulty })}
              error={errors.difficultyDistribution}
            />
          </div>
          <div id="learning-focus" className={changedBy("learningFocus")}>
            <LearningFocus
              value={values.learningFocus}
              onChange={(learningFocus) => update({ learningFocus })}
              recommendation={saved?.bloomRecommendation}
              error={errors.bloomDistribution}
            />
          </div>
        </FormSection>

        <div className={changedBy("notes")}>
          <AdditionalNotes
            value={values.additionalNotes}
            onChange={(additionalNotes) => update({ additionalNotes })}
            error={errors.additionalNotes}
            // Only that notes exist: their text can be long or private.
            section={section("notes", values.additionalNotes.trim() ? "Notes added" : "No additional notes")}
          />
        </div>

        <DocumentUploadSection
          title="Additional images or attachments"
          description="Optional. Add screenshots, diagrams, graphs, tables, or other images you may want the assessment to reference."
          category="additional_attachment"
          uploads={uploads}
          analysis={analysis.documents}
          onRetryAnalysis={analysis.retry}
          section={section(
            "attachments",
            attachments === 0 ? "No attachments" : `${attachments} ${attachments === 1 ? "attachment" : "attachments"}`,
          )}
        />

        <div
          id="assessment-instructions"
          data-assessment-prompt
          className={cn("flex flex-col gap-4", changedBy("prompt"))}
        >
          <AssessmentPrompt
            value={values.professorPrompt}
            onChange={(professorPrompt) => update({ professorPrompt })}
            error={errors.professorPrompt}
            section={section("prompt", values.professorPrompt.trim() ? "Instructions written" : "No instructions yet")}
          />
          <ImproveWithAi
            ensureSaved={persist}
            disabled={uploads.isBusy || isSaving}
          />
        </div>
      </div>
      <div className="assessment-aside">
        <AssessmentSummary
          draft={draft}
          course={course}
          files={uploads.items}
          sourceCount={selectedSourceIds.length}
        />
        {saveResult.error && (
          <Alert variant="destructive">
            <AlertDescription>{saveResult.error}</AlertDescription>
          </Alert>
        )}
      </div>
      <div className="assessment-action-bar">
        <div className="assessment-action-state">
          <Button
            type="button"
            variant="outline"
            disabled={isSaving || uploads.isBusy}
            onClick={() => {
              if (
                !hasUnsavedChanges ||
                window.confirm(
                  "Leave this assessment? Unsaved form changes will be lost. Uploaded files remain saved.",
                )
              )
                router.push("/workspace/assessments");
            }}
          >
            Cancel
          </Button>
          <p role="status" className="flex items-center gap-1.5 text-sm">
            {isSaving ? (
              <span className="text-muted-foreground">Saving…</span>
            ) : saveFailed ? (
              <span className="inline-flex items-center gap-1.5 font-medium text-destructive">
                <CircleAlert className="size-4" />
                Save failed
              </span>
            ) : savedSnapshot !== null && !hasUnsavedChanges ? (
              <span className="inline-flex items-center gap-1.5 text-muted-foreground">
                <CircleCheck className="size-4 text-emerald-600 dark:text-emerald-400" />
                Saved
              </span>
            ) : (
              <span className="text-muted-foreground">
                {savedSnapshot !== null ? "Unsaved changes" : "Not saved yet"}
              </span>
            )}
          </p>
        </div>
        <div className="assessment-action-buttons">
          {/* Keep submit semantics: Enter in a field saves without leaving. */}
          <Button
            ref={saveButtonRef}
            type="submit"
            variant="outline"
            size="lg"
            disabled={isSaving || uploads.isBusy}
          >
            {isSaving && savingFor === "stay" ? <Spinner /> : <Save />}
            {isSaving && savingFor === "stay" ? "Saving…" : "Save draft"}
          </Button>
          <Button
            type="button"
            size="lg"
            disabled={isSaving || uploads.isBusy}
            title={
              uploads.isBusy
                ? "Wait for files to finish uploading"
                : "Prepare your exam plan and choose how to generate it"
            }
            onClick={continueToPlan}
          >
            Continue
            {isSaving && savingFor === "continue" ? (
              <Spinner data-icon="inline-end" />
            ) : (
              <ArrowRight data-icon="inline-end" />
            )}
          </Button>
        </div>
      </div>
    </form>
  );
}

/** A short note under a section, e.g. that previous exams were analysed. */
function StyleNote({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-start gap-2 rounded-lg bg-muted/50 px-3 py-2 text-sm text-muted-foreground">
      <BookOpenCheck className="mt-0.5 size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
      <span>{children}</span>
    </p>
  );
}
