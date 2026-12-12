# ProfPilot lecture generation review

12 December 2026, baseline 5686e03 (PR #30 merged)

## Local test

The test used an instructor PDF on logistic regression, a request limited to pages 8–12 and eight planned slides. A scripted provider supplied the same teaching content to both versions. The cover included an unnecessary table to exercise the layout guard. The test used a local in-memory database. The PDF parser, layout engine, Node exporter, LibreOffice conversion and PDF rasterizer ran locally. The original material and generated files stay outside Git.

| Check | Baseline | Updated |
| --- | --- | --- |
| Readable excerpts available to generation | 53 | 5, all on pages 8–12 |
| Academic review with visual review off | Slides 1, 5 and 9 | All seven cited teaching slides, 2–8 |
| Visual review enabled | PDF sampling raised a TypeError | Three JPEG samples and two batches of academic checks |
| Generated AUB cover | Table competed with the title | Typographic cover |
| Quiz | One valid reveal | One valid reveal with option b marked on slide 7. Ambiguous answers and exhausted slide budgets also have regression tests. |
| Local elapsed time with visual checks off | 3.66 s | 3.67 s |
| Local elapsed time with visual checks on | Failed | 4.19 s |

Times are single local runs from extraction through generation and review with scripted model responses. They exclude preparation of the separate PDF handout. They cannot predict provider latency or cost. Manual inspection covered all nine rendered pages. The example applies 0.50 and 0.80 thresholds to an illustrative 0.70 probability. Equality at 0.50 maps to class 1. Slide notes carry page references. The PPTX contains two native tables and one native chart. Desktop PowerPoint compatibility remains unverified.

## Configuration and live evaluation

The account limits page lists both models. Standard rates came from the [pricing table](https://developers.openai.com/api/docs/pricing/) and [Sol model page](https://developers.openai.com/api/docs/models/gpt-6.1-sol). The configured estimate assumes standard processing and 30-minute cache writes. Override rates in PPT_PRICING_JSON for other tiers. Real per-deck cost requires actual provider usage. Group presentation_usage records by metrics.job_id and sum metrics.estimated_usd, reporting missing prices separately. Measure wall time independently because writing and review calls overlap.

Creation defaults to gpt-6.3-astra. Selection and academic checking use REASONING_MODEL, normally gpt-6.1-sol. Existing environment overrides take priority. For sampled vision set PPT_VISION_MODEL=gpt-6.1-sol and PPT_SOFFICE to the installed LibreOffice executable. PPT_OPERATION_MODELS is an optional JSON object keyed by operation. Gamma stays opt-in and its excerpts never go through the OpenAI selector.

## Teaching and limitations

Four AUB decks guided the burgundy treatment. The other three examples informed the use of annotated examples and progressive explanations. The duration suggestion of one planned slide per two minutes is a starting point. A typed count takes precedence, and quiz reveals add slides. The paired mode uses even counts. The agent requests staged examples, with no animation requirement. Use an instructor name only when supplied. A closing Thank you is optional. No university mark was added.

PDF page limits use one-based file positions and apply to every selected PDF. Use one document for a file-specific range. Chapter and topic matching uses model judgment on previews, so verify the reported citations. Long contexts still have a 46,000-character selection budget. A scanned file requires OCR before use. Academic checks compare structured content with available text, flag discrepancies for review and do not establish visual accuracy of scanned diagrams. The sample did not test live generation, semantic accuracy, real billing or Gamma.
