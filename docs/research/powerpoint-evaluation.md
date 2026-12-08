# FYP PowerPoint evaluation protocol

Measure whether a specialized academic PowerPoint Agent helps professors create teaching presentations. The experimental unit is one course brief and its source packet. Run every condition on the same brief, audience, slide-count target, attachments and provider configuration where possible. Save outputs and model metadata before looking at scores.

| Condition | Configuration |
| --- | --- |
| A | General-purpose AI with the same materials and task wording. Record how its PowerPoint file is produced |
| B | PowerPoint Agent, `personalize=false`, `quality_check=false` |
| C | PowerPoint Agent, `personalize=true`, `quality_check=false` |
| D | PowerPoint Agent, `personalize=true`, `quality_check=true`. Record whether rendered visual QA ran |

Use at least one brief each for operating systems, security, data structures and machine learning. Keep provider versions, prompt templates, date, randomness settings where supported, profile version, source packet version and pricing basis alongside each run. Repeat each condition across the same briefs and anonymize outputs before scoring technical and visual quality. Counterbalance review order. For personalization, give assessors a professor-approved style rubric and held-out example. Preserve the same permissions for image generation across AI conditions.

## Measurements

| Measure | What to record |
| --- | --- |
| Academic accuracy | Number of incorrect material claims over the number of claims checked. Include worked answers, equations, and diagram relationships |
| Grounding | Fraction of claims requiring support that can be traced to a supplied source |
| Citations | Fraction of checked citations that resolve to the named material and support the claim at the stated location |
| Pedagogy and consistency | Scores from 1 to 5 for objective alignment, instructional sequence and consistent terminology |
| Personalization | Scores from 1 to 5 for the professor's declared presentation and teaching preferences. Keep global preferences and course-specific criteria attributable |
| Visual quality | Scores from 1 to 5 for legibility, hierarchy and consistency. Count clipped objects and unintended overlaps |
| Editability | Count the supported native objects that can be edited in PowerPoint. Verify a designated text, image, table or chart edit and re-export |
| Time | Wall-clock time from submission to a valid downloadable file and then to a professor-approved deck |
| Usage and cost | Provider requests, input, cached and output tokens, image count, price basis and estimated or billed amount |
| Manual correction | Count changes from the generated baseline, tagged as factual, citation, formatting or instructional |
| Reliability | Completion rate, first failure reason, retries, recovery and invalid exports |
| Satisfaction | Private 1–5 professor rating and a short free-text response. Ask which steps saved or consumed time |

Use 1 for unusable, 3 for usable after ordinary corrections, and 5 for ready for the intended lecture. Ask a second reviewer to independently check a fixed subset of claims and decisions. Preserve disagreements and record how they were resolved.

## Reproducible run log

Keep a CSV with one row per run and a second file with one row per checked claim or object. Use anonymized professor and source packet IDs. Keep uploaded files, model prompts that contain private materials, and reviewer identities out of the public repository.

```csv
run_id,brief_id,condition,source_packet_id,profile_id,provider,text_model,vision_model,image_model,qa_rendered,slides_requested,slides_exported,elapsed_sec,completion_status,fail_reason,requests,input_tokens,cached_tokens,output_tokens,images,pricing_date,cost_usd,manual_corrections,approval_sec,satisfaction
```

Compare paired results for the same briefs and report the number of eligible runs and missing measurements. Keep unavailable costs blank. If a baseline produces no editable PowerPoint, record the failed export or manual conversion time explicitly. The sample PowerPoints are engineering fixtures and provide no evidence that one condition outperforms another.
