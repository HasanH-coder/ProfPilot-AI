"use client";

import { Eye, FileText } from "lucide-react";

import { marks, TYPE_LABELS } from "@/components/exam/labels";
import { QuestionText } from "@/components/exam/question-text";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import type { RatedQuestion } from "@/lib/rated-exams/types";

function questionParts(prompt: string) {
  // New questions preserve line breaks; older records and some imports put the choices inline.
  const formats = [/^[ \t]*(?:\(([a-h])\)|([a-h])[.)])[ \t]+/gim, /(?<!\S)(?:\(([a-h])\)|([a-h])[.)])\s+/gi];
  for (const format of formats) {
    const markers = Array.from(prompt.matchAll(format));
    const stem = prompt.slice(0, markers[0]?.index ?? prompt.length).trim();
    if (!stem || markers.length < 2) continue;
    const choices = markers.map((marker, index) => ({
      label: (marker[1] ?? marker[2]).toUpperCase(),
      text: prompt.slice(marker.index + marker[0].length, markers[index + 1]?.index).trim(),
    }));
    if (choices.every(({ label, text }, index) => label === "ABCDEFGH"[index] && text)) return { stem, choices };
  }
  // Keep all of the original text when the option labels cannot be identified reliably.
  return { stem: prompt, choices: [] };
}

function PreviewText({ stem, choices }: ReturnType<typeof questionParts>) {
  return (
    <div className="min-h-0 overflow-y-auto overscroll-contain px-5 py-5 sm:px-7 sm:py-6">
      <QuestionText text={stem} className="text-base font-medium sm:text-lg" />
      {choices.length > 0 && (
        <ol aria-label="Answer choices" className="mt-4 space-y-2">
          {choices.map(({ label, text }) => (
            <li key={label} className="flex items-center gap-3 rounded-lg border px-3 py-2.5">
              <span className="grid size-6 shrink-0 place-items-center rounded bg-muted text-xs font-semibold">{label}</span>
              <QuestionText text={text} className="flex-1" inlineMath />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function RatedQuestionPreview({ question }: { question: RatedQuestion }) {
  const title = `Question ${question.label.replace(/^q(?=\d)/i, "")}`;
  const type = question.questionType;
  const { stem, choices } = type === "mcq" ? questionParts(question.prompt) : { stem: question.prompt, choices: [] };
  const metadata = [
    type && (TYPE_LABELS[type as keyof typeof TYPE_LABELS] ?? type.replaceAll("_", " ")),
    question.marks !== null && marks(question.marks),
    question.topic,
  ].filter(Boolean).join(" · ");

  return (
    <Dialog>
      <DialogTrigger
        aria-label={`Preview ${title.toLowerCase()}`}
        className="group grid min-w-0 cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-2 rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
      >
        <span className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 pt-1">
          <span className="text-sm font-semibold sm:text-base">{title}</span>
          {metadata && <span className="text-xs break-words text-muted-foreground">{metadata}</span>}
        </span>
        <span className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-primary/30 px-2.5 text-xs font-medium text-primary transition-colors group-hover:bg-primary/5">
          <Eye aria-hidden="true" className="size-3.5" /> Preview
        </span>
        <span className="col-span-full line-clamp-3 text-sm leading-relaxed font-medium break-words whitespace-pre-line sm:text-base">{stem}</span>
      </DialogTrigger>
      <DialogContent
        className="workspace-theme max-h-[85svh] grid-rows-[auto_minmax(0,1fr)_auto] gap-0 overflow-hidden p-0 shadow-xl sm:max-w-2xl"
        overlayClassName="bg-black/25 supports-backdrop-filter:backdrop-blur-none"
      >
        <div className="flex items-start gap-3 border-b py-4 pr-12 pl-5 sm:py-5 sm:pl-7">
          <FileText aria-hidden="true" className="mt-0.5 size-6 shrink-0 text-primary" />
          <div className="min-w-0 space-y-1">
            <DialogTitle className="text-xl leading-tight font-semibold">{title}</DialogTitle>
            {metadata && <DialogDescription className="break-words">{metadata}</DialogDescription>}
          </div>
        </div>
        <PreviewText stem={stem} choices={choices} />
        <div className="flex justify-end border-t px-5 py-3 sm:px-7">
          <DialogClose render={<Button variant="outline" />}>Done</DialogClose>
        </div>
      </DialogContent>
    </Dialog>
  );
}
