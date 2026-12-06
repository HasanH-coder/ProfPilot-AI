# Course Sources, ingestion, retrieval and export

**Verified:** Uploaded bytes reside in private Supabase bucket `assessment-files`. Metadata, extracted chunks, PDF page words and derived lecture knowledge live in Postgres. There is no separate vector database; embeddings use pgvector(1536) in the existing database.

## Ingestion lifecycle

```mermaid
flowchart TD
  U["Browser validates and uploads immutable file"] --> A["Server checks owned path and Storage metadata"]
  A --> D["documents row: pending"]
  D --> I["Download as professor, recompute SHA-256"]
  I --> C{"Identical owned ready copy?"}
  C -->|"Yes"| T["Copy chunks, vectors, page words and current profile"]
  C -->|"No"| P["Parse text, transcribe scans or read pictures"]
  P --> E["Trim, chunk and embed"]
  E --> S["Persist chunks/pages and ready metadata"]
  T --> K["Prepare reusable lecture knowledge if needed"]
  S --> K
  P -->|"Unreadable/error"| F["Failed document, retry available"]
```

Evidence: [frontend/src/lib/documents/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/documents/actions.ts#L1-L131), [frontend/src/lib/sources/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/sources/actions.ts#L1-L195), [backend/app/services/document_ingestion.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/document_ingestion.py#L1-L509), [backend/app/services/document_parsers.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/document_parsers.py#L1-L640).

## Formats and representations

| Format | Extraction | Important limits / gaps |
|---|---|---|
| PDF | pypdf text per page; page image rendering by PDFium for question writing | <25 chars treated textless; OCR only if at least roughly half pages are textless, first max_ocr_pages=30; minority scanned pages can be omitted |
| PPTX | python-pptx titles/shapes/grouped text, tables, speaker notes, chart series | Informative embedded pictures read by light model; EMF/WMF/SVG may remain unread; native diagrams/connectors not fully reconstructed |
| DOCX | python-docx paragraphs, headings and table text | No Word image understanding pipeline; equal text from distinct table cells is deduplicated (confirmed F05) |
| TXT | UTF-8 BOM, BOM-gated UTF-16, cp1252, latin-1 | Plain normalized text; no page semantics |
| PNG/JPEG/WebP | Light model image reading | Description/transcription are model interpretation, not guaranteed OCR truth |

Browser and server metadata checks allow PDF, PPTX, DOCX, TXT, PNG, JPG/JPEG and WebP up to 25 MiB. Bucket MIME/size checks match that list. File validation checks extension/content-type/size, not complete byte sniffing/malware analysis. Backend parser rejects unknown MIME. No arbitrary URL fetch/upload endpoint exists.

`ParsedDocument` contains TextUnit list, page_count, pages_without_text, FigureSpots and page_texts. Normalization removes NUL/repeated whitespace and keeps paragraph breaks. Chunking targets 2,400 chars with 300-char overlap for long units; page/slide markers preserve location, and chunks do not bridge known page gaps or Word headings. `_trim_units` caps extracted text at 2 million chars. Approximate tokens are chars//4. Content hashes are recomputed after download, not trusted from browser dedup hints.

## Ownership, associations and cleanup

Direct assessment upload path: `{professor_id}/{exam_project_id}/{category}/{uuid}-{safe_name}`. Reusable source path: `{professor_id}/{course_id}/sources/{uuid}-{safe_name}`. Original filenames are metadata, not filesystem names. No upsert/Storage overwrite policy is used.

Reusable documents have `exam_project_id=NULL`, a course_id and course_material category. `assessment_documents` explicitly selects them; selecting another course's or another user's source is rejected. Atomic `set_assessment_source_documents` locks the project; per-insert trigger locks document/project and rejects deletion_pending. A unique partial digest index prevents canonical duplicate course sources. Course changes clear links and invalidate specs. Direct uploads continue using their original relationship.

Deletion reserves a reusable source with deletion_pending=true; a trigger rejects while referenced. Restrictive Storage delete policy stops removing canonical unreserved files. Then Storage bytes are removed before metadata. Failure of Storage restores reservation best-effort; failure after bytes are removed leaves a pending record for retry. This is cross-service compensation, not a shared transaction. Assessment deletion collects recorded files plus up to 1,000 listed objects per category, removes bytes, then cascades project records. Selected course sources survive. Course deletion refuses if reusable source rows remain.

Potential integrity gaps include interrupted upload before row creation, metadata deletion failure after Storage succeeds, listing limits, in-flight processing during deletion and database cascades with no Storage callback. No scheduled orphan reconciliation is implemented. Source rows still pending deletion are visible in library management query so removal can be retried, but cannot be selected by ordinary selectors. Live policy enforcement was not exercised.

## Hash reuse, re-read and preparation

Ingestion copies only the same professor's ready documents, preferring a current profile. It reuses vector/chunk/page/profile data. First course ingestion builds knowledge; Sources opening can auto-prepare older ready sources, two at once with a 40-minute start deadline. `_prepared` suppresses repeated automatic retries within one server process, including failed attempts, while explicit Retry can act sooner.

Refresh extraction checks SHA against stored bytes, refuses if it would repeat paid scan transcription, keeps image readings, embeds new chunks and inserts them at higher indices before deleting old chunks. On insertion failure it removes newly added rows. Interruption can leave old+new sets; extraction_state detects backwards/mixed page markers and blocks profile building. Page-word replacement itself deletes before reinserting and is not atomic. Re-read is not free of all provider cost: no language-model call, but embeddings are paid calls.

Lecture profiles split all chunks into ~24k-char segments, light-model analyze each, validate cited locations, merge normalized topic names, synthesize relations/title/objectives and save coverage+usage. Current means status ready, version=1 and matching content hash. Rebuild keeps old ready profile until success; failed rebuild is recorded alongside. Coverage classifies text/text-with-figures/figure-dominated/divider/empty and uncertain math; it is not proof that every original visual was read.

## Retrieval and PDF slide grounding

`DocumentRetrievalService.search` embeds queries (each trimmed to 4k chars), calls `match_document_chunks` and `search_document_pages` concurrently, merges via reciprocal-rank fusion K=60, deduplicates page results contained in selected chunks and assigns request-local excerpt ids. SQL scopes direct files + explicitly selected course sources by owner/project/course/deletion state. Page search fallback catches AppError and uses vectors alone; fallback scope remains unchanged. `_fit` may exceed character budget for the first oversized excerpt. `spread` reads chunk ids then evenly samples full chunks; no range pagination is present.

For lecture PDFs, current `slides.py` stores each page's text as `document_pages` (`analysed` means text stored, not verified vision analysis). The planner receives words under F-file/page refs. Question/answer-key calls attach at most 12 selected page JPEGs; reviewer max 16. PDF rendering is on demand, bounded per image side=2048, scale=2.0, serialized by a threading lock; original file bytes are cached per GenerationContext. Failed render/download silently degrades to slide words. Full slide text has a 320k-char target but no token-exact budget.

PPTX picture readings are embedded in chunk text, with explicit read/unread markers. Parser heuristics suppress small/template/repeated/title/closing imagery; this can miss meaningful repeated content. Uncertain formulas retain extracted evidence and separate proposed normalized form; code prevents obvious garbled glyph copying. No validated mathematical equivalence engine exists.

## Export architecture

ReportLab creates A4 pages, bundled Computer Modern fonts, optional system Unicode fallback, tables, code, images and equations. Matplotlib mathtext handles display/vector math and inline PNGs, with locks/caches and original text fallback. Student export excludes key/solution/rubric/explanation/source branches. Multiple version/kind PDFs are zipped in memory. Formatting exists twice (browser and PDF); shared fixtures are safer than assuming full renderer parity. See [generation](07_ASSESSMENT_GENERATION.md), [database](10_DATABASE_AND_STORAGE.md), [reliability](15_PERFORMANCE_AND_RELIABILITY.md).
