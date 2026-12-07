"use client";

import { useId, type ReactNode } from "react";

import { FileDropzone } from "@/components/assessment/file-dropzone";
import { FormSection, type SectionState } from "@/components/assessment/form-section";
import { UploadList } from "@/components/assessment/upload-list";
import type { DocumentAnalysis } from "@/components/assessment/use-document-analysis";
import type { DocumentUploads } from "@/components/assessment/use-document-uploads";
import type { DocumentCategory } from "@/lib/documents/files";

type DocumentUploadSectionProps = {
  title: string;
  description: string;
  /** Which kind of files this section holds. Each section keeps its own category. */
  category: DocumentCategory;
  uploads: DocumentUploads;
  /** Whether ProfPilot has read each uploaded file, when known. */
  analysis?: DocumentAnalysis;
  onRetryAnalysis?: (documentId: string) => void;
  /** Shown under the files, e.g. a note about analysed previous exams. */
  footer?: ReactNode;
  /** Shown above the upload area, e.g. a choice to use saved files instead. */
  header?: ReactNode;
  /** Hides the upload area and the files listed (they are kept, just not used while this is set). */
  uploadsHidden?: boolean;
  section: SectionState;
};

/** A section of the Create assessment form where the professor adds one kind of file. */
export function DocumentUploadSection({
  title,
  description,
  category,
  uploads,
  analysis,
  onRetryAnalysis,
  footer,
  header,
  uploadsHidden = false,
  section,
}: DocumentUploadSectionProps) {
  const titleId = useId();
  const descriptionId = useId();
  const items = uploads.items.filter((item) => item.category === category);

  return (
    <FormSection
      {...section}
      title={title}
      titleId={titleId}
      description={description}
      descriptionId={descriptionId}
    >
      <div className="flex flex-col gap-3">
        {header}
        {!uploadsHidden && (
          <FileDropzone
            labelledBy={titleId}
            describedBy={descriptionId}
            onFiles={(files) => uploads.addFiles(category, files)}
          />
        )}
        {!uploadsHidden && items.length > 0 && (
          <UploadList
            items={items}
            onRetry={uploads.retry}
            onRemove={uploads.remove}
            analysis={analysis}
            onRetryAnalysis={onRetryAnalysis}
          />
        )}
        {footer}
      </div>
    </FormSection>
  );
}
