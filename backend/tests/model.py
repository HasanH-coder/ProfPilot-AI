"""A scripted, well-behaved "model" for tests.

Each handler reads what the request actually asked for (the professor's
settings, the planned questions, the questions to vary…) and returns a valid
structured answer, so the services can be exercised end to end without OpenAI.
Tests that need a misbehaving model register their own handlers.
"""

import json
import re
from typing import Any

from app.schemas.ai import (
    COGNITIVE_LEVELS,
    AnswerKeyBatch,
    BloomOpportunity,
    BloomSpec,
    ChoiceError,
    ChoiceOut,
    CoverageTopic,
    DifficultySpec,
    DocumentSummary,
    DocumentTopic,
    DraftBatch,
    DraftSubpart,
    ExamPlan,
    ExamSpec,
    FormatSpec,
    GeneratedDraft,
    GeneratedQuestion,
    InterpretationOutput,
    KnowledgeConcept,
    KnowledgeFormula,
    KnowledgeMisconception,
    KnowledgeRelation,
    KnowledgeTopic,
    LectureSynthesis,
    PlannedQuestion,
    PlannedSection,
    QuestionBatch,
    QuestionContent,
    QuestionDraft,
    QuestionKey,
    ReviewOutput,
    RevisedDraft,
    RubricItem,
    SegmentKnowledge,
    SpecItem,
    StyleProfile,
    SubpartKey,
    SubpartOut,
    VariantDraft,
    VariantDraftBatch,
)
from app.services.figure_reading import PagePictures, PictureContent, PictureReading
from tests.fakes import FakeAI

STEMS = [
    "A logistics company records delivery times across {topic}; explain which measure best summarizes them",
    "Derive the update rule used in {topic} and state the condition under which it converges",
    "Given a small dataset about hospital admissions, apply {topic} and interpret the result",
    "Compare two competing approaches to {topic} and justify which one a startup should adopt",
    "Identify the flaw in a student's argument about {topic} and correct it",
    "Design an experiment that tests a claim related to {topic}, naming the variables you control",
    "A sensor network produces noisy readings; use {topic} to decide whether the anomaly is real",
    "Explain to a first-year student why {topic} matters, using one concrete numerical example",
    "Critique this proposed policy for applying {topic} to loan approvals",
    "Estimate the computational cost of {topic} for a million records and suggest one optimization",
    "Reconstruct the missing step in the proof sketch for {topic}",
    "Classify the following five cases according to {topic} and explain the borderline one",
]


# Deliberately unlike STEMS, so a revised question never looks like a duplicate.
REVISION_STEMS = [
    "Revised: a regional airline must reschedule {topic} after a storm; propose and defend a plan",
    "Revised: two clinics report conflicting statistics on {topic}; reconcile them quantitatively",
    "Revised: a robotics team's controller misbehaves because of {topic}; diagnose the cause step by step",
    "Revised: an archive of handwritten letters is digitized using {topic}; evaluate the error trade-offs",
]


# What the scripted interpreter recommends when the learning focus is automatic.
AUTOMATIC_BLOOM = [10, 20, 30, 20, 10, 10]


def _setting(text: str, label: str) -> str | None:
    match = re.search(rf"- {re.escape(label)}: (.+)", text)
    value = match.group(1).strip() if match else None
    return None if value in (None, "not specified") else value


def well_behaved_interpretation(call: dict[str, Any]) -> InterpretationOutput:
    text = call["input"]
    versions = int(_setting(text, "Number of versions") or 1)
    duration = _setting(text, "Duration")
    fmt = _setting(text, "Question format (share of marks)")
    difficulty = _setting(text, "Difficulty (share of marks)")
    question_format = None
    if fmt:
        mcq, subjective = (int(n) for n in re.findall(r"(\d+)%", fmt)[:2])
        question_format = FormatSpec(mcq_percent=mcq, subjective_percent=subjective, source="professor")
    difficulty_spec = None
    if difficulty:
        easy, medium, hard = (int(n) for n in re.findall(r"(\d+)%", difficulty)[:3])
        difficulty_spec = DifficultySpec(easy_percent=easy, medium_percent=medium, hard_percent=hard, source="professor")
    # A split given in the settings is copied; for automatic, a recommendation.
    focus = _setting(text, "Learning focus (Bloom's levels, share of marks)") or ""
    given = [int(n) for n in re.findall(r"(\d+)% (?:remember|understand|apply|analyze|evaluate|create)", focus)]
    shares = given if len(given) == 6 else AUTOMATIC_BLOOM
    bloom = BloomSpec(
        focus="custom" if given else "automatic",
        **{f"{level}_percent": share for level, share in zip(COGNITIVE_LEVELS, shares, strict=True)},
        source="professor" if given else "ai_inferred",
    )
    files = re.findall(r'\d+\. "([^"]+)"', text)
    return InterpretationOutput(
        enhanced_prompt=(
            "Write an exam grounded in the uploaded course material that favours application over memorization. "
            "Respect the professor's settings exactly and cover the listed topics in proportion to their emphasis."
        ),
        exam_spec=ExamSpec(
            assessment_title=None,
            course=None,
            assessment_type="Midterm exam" if "midterm" in text.lower() else None,
            duration_minutes=int(duration.split()[0]) if duration else None,
            duration_source="professor" if duration else None,
            versions=versions,
            total_points=100,
            total_points_source="ai_assumption",
            question_count_min=8,
            question_count_max=12,
            question_count_source="ai_assumption",
            question_format=question_format,
            difficulty=difficulty_spec,
            bloom=bloom,
            sections=[],
            coverage=[CoverageTopic(topic="gradient descent", emphasis="high", source_documents=files[:1], source="ai_inferred")],
            learning_emphasis=[SpecItem(text="Application over memorization", source="professor")],
            question_style=[],
            professor_notes=[],
            professor_preferences_applied=[],
            source_material_guidance="Use the uploaded lectures.",
            previous_exam_style_guidance=None,
            constraints=[],
            assumptions=["A total of 100 points."],
            warnings=[],
            generation_instructions=["Each hard question combines two concepts."],
        ),
    )


def _spec_from(text: str) -> dict[str, Any]:
    match = re.search(r"APPROVED EXAM SPEC \(approved by the professor; binding\)\n(\{.*?\n\})\n", text, re.S)
    return json.loads(match.group(1)) if match else {}


def slide_ids(text: str) -> list[str]:
    """The slide ids of ALL SLIDES in a planner's input ("F1:p2"…), in order."""
    if "ALL SLIDES (" not in text:
        return []
    return re.findall(r"^(F\d+:p\d+)(?: \[[^\]\n]*\])?: ", text.split("ALL SLIDES (", 1)[1], re.M)


def cite_pages(plan: ExamPlan, text: str) -> ExamPlan:
    """The plan with each question that cites no slide citing one of ALL SLIDES (spread over them)."""
    pages = slide_ids(text)
    if not pages:
        return plan
    questions = [
        q if q.source_pages else q.model_copy(update={"source_pages": [pages[index * len(pages) // len(plan.questions)]]})
        for index, q in enumerate(plan.questions)
    ]
    return plan.model_copy(update={"questions": questions})


def well_behaved_plan(call: dict[str, Any]) -> ExamPlan:
    """Ten 10-point questions that hit the spec's splits exactly (for splits in tens)."""
    spec = _spec_from(call["input"])
    fmt = spec.get("question_format") or {"mcq_percent": 40}
    difficulty = spec.get("difficulty") or {"easy_percent": 30, "medium_percent": 40, "hard_percent": 30}
    mcq_count = fmt["mcq_percent"] // 10
    levels = (
        ["easy"] * (difficulty["easy_percent"] // 10)
        + ["medium"] * (difficulty["medium_percent"] // 10)
        + ["hard"] * (difficulty["hard_percent"] // 10)
    )
    minutes = (spec.get("duration_minutes") or 100) * 0.8 / 10
    # Bloom's levels in order, lowest first, so the MCQs (numbered first) never get Create.
    bloom = spec.get("bloom") or {}
    cognitive = [level for level in COGNITIVE_LEVELS for _ in range(bloom.get(f"{level}_percent", 0) // 10)]
    if len(cognitive) != 10:
        cognitive = ["apply"] * 10
    pages = slide_ids(call["input"])
    questions = []
    for number in range(1, 11):
        is_mcq = number <= mcq_count
        questions.append(
            PlannedQuestion(
                number=number,
                section_index=0 if is_mcq else 1,
                type="mcq" if is_mcq else "problem",
                difficulty=levels[number - 1],
                points=10,
                topic=f"topic {number}",
                learning_objective=f"apply concept {number}",
                cognitive_level="analyze" if is_mcq and cognitive[number - 1] == "create" else cognitive[number - 1],
                source_hint="Lecture 1",
                estimated_minutes=minutes,
                figure_document_id=None,
                source_pages=[pages[(number - 1) * len(pages) // 10]] if pages else [],
            )
        )
    sections = [
        PlannedSection(title="Section A: Multiple choice", instructions=None),
        PlannedSection(title="Section B: Problems", instructions="Show your work."),
    ]
    if mcq_count == 0:
        questions = [q.model_copy(update={"section_index": 0}) for q in questions]
        sections = sections[1:]
    elif mcq_count == 10:
        sections = sections[:1]
    return ExamPlan(sections=sections, questions=questions, rationale="Balanced plan.", coverage_notes="", warnings=[])


def make_content(
    number: int,
    question_type: str,
    difficulty: str,
    points: float,
    *,
    stem_offset: int = 0,
    label: str = "",
    refs: list[str] | None = None,
    stems: list[str] = STEMS,
    cognitive_level: str = "apply",
    choices: int = 4,
) -> QuestionContent:
    stem = stems[(number - 1 + stem_offset) % len(stems)].format(topic=f"concept {number}")
    prompt = f"{label}{stem}."
    if question_type == "mcq":
        letters = "ABCDEF"[:choices]
        correct = letters[(number + stem_offset) % choices]
        return QuestionContent(
            type="mcq",
            difficulty=difficulty,
            cognitive_level=cognitive_level,
            points=points,
            prompt=prompt,
            choices=[ChoiceOut(id=letter, text=f"Option {letter} for item {number}{label}") for letter in letters],
            correct_choice=correct,
            subparts=None,
            answer=f"{correct} is correct.",
            solution=f"Because {correct}.",
            rubric=None,
            explanation="The other options misapply the concept.",
            concepts=[f"concept {number}"],
            learning_objectives=[f"apply concept {number}"],
            source_excerpt_ids=refs or [],
            estimated_minutes=2,
            figure_document_id=None,
        )
    half = points / 2
    return QuestionContent(
        type=question_type,
        difficulty=difficulty,
        cognitive_level=cognitive_level,
        points=points,
        prompt=prompt,
        choices=None,
        correct_choice=None,
        subparts=None,
        answer=f"Model answer {number}{label}.",
        solution=f"Worked solution {number}{label}.",
        rubric=[RubricItem(criterion="Method", points=half), RubricItem(criterion="Result", points=points - half)],
        explanation=None,
        concepts=[f"concept {number}"],
        learning_objectives=[f"apply concept {number}"],
        source_excerpt_ids=refs or [],
        estimated_minutes=8,
        figure_document_id=None,
    )


def make_draft(content: QuestionContent) -> QuestionDraft:
    """A question as the plan's writer returns it: without its answer key, with the student error behind each
    choice (and without the choice it meant as correct, which tests that need one set)."""
    return QuestionDraft(
        type=content.type,
        difficulty=content.difficulty,
        cognitive_level=content.cognitive_level,
        points=content.points,
        prompt=content.prompt,
        choices=content.choices,
        subparts=[DraftSubpart(label=p.label, prompt=p.prompt, points=p.points) for p in content.subparts or []] or None,
        concepts=content.concepts,
        learning_objectives=content.learning_objectives,
        source_excerpt_ids=content.source_excerpt_ids,
        estimated_minutes=content.estimated_minutes,
        figure_document_id=content.figure_document_id,
        intended_choice=None,
        choice_errors=[ChoiceError(choice=c.id, error=f"Misreads the idea behind {c.id}") for c in content.choices or []] or None,
    )


_PLAN_LINE = re.compile(r"^(\d+)\. \[[^\]]*\] (\w+), (\w+), ([\d.]+) pts.*Bloom's level: (\w+)", re.M)


def well_behaved_batch(call: dict[str, Any]) -> DraftBatch | QuestionBatch:
    """The planned questions, without their answer keys when told so (QUESTIONS ONLY), like the real writer."""
    text = call["input"]
    targets = text.split("WRITE THESE QUESTIONS NOW (exactly as planned)\n", 1)[1]
    refs = re.findall(r"id (S\d+)", text)[:2]
    # As many choices as the instructions ask for, like the real writer.
    choices = int(re.search(r"exactly (\d) choices with ids", call["instructions"]).group(1))
    questions = []
    for number, question_type, difficulty, points, level in _PLAN_LINE.findall(targets):
        content = make_content(
            int(number), question_type, difficulty, float(points), refs=refs, cognitive_level=level, choices=choices
        )
        questions.append(GeneratedQuestion(number=int(number), **content.model_dump()))
    if "QUESTIONS ONLY" in call["instructions"]:
        drafts = [GeneratedDraft(number=q.number, **make_draft(q).model_dump()) for q in questions]
        return DraftBatch(questions=drafts, warnings=[])
    return QuestionBatch(questions=questions, warnings=[])


def well_behaved_single(call: dict[str, Any]) -> QuestionBatch:
    text = call["input"]
    match = re.search(r"Write question (\d+): type (\w+), difficulty (\w+), Bloom's level (\w+), ([\d.]+) points", text)
    number, question_type, difficulty = int(match.group(1)), match.group(2), match.group(3)
    level, points = match.group(4), float(match.group(5))
    offset = 5 if "practical" in text.lower() else 0
    content = make_content(number, question_type, difficulty, points, stem_offset=offset, cognitive_level=level)
    return QuestionBatch(questions=[GeneratedQuestion(number=number, **content.model_dump())], warnings=[])


_QUESTION_HEADER = re.compile(r"^Q(\d+) \[(\w+), (\w+)(?:, Bloom's level: (\w+))?, ([\d.]+) pts\]", re.M)


def well_behaved_variants(call: dict[str, Any]) -> VariantDraftBatch:
    label = re.search(r"Write the Version (\w) equivalent", call["input"]).group(1)
    # Each original's number of choices, which its variant keeps.
    blocks = re.split(r"(?m)^(?=Q\d+ \[)", call["input"])
    choices = {
        int(match.group(1)): len(re.findall(r"(?m)^  [A-F]\. ", block))
        for block in blocks
        if (match := re.match(r"Q(\d+) \[", block))
    }
    variants = []
    for number, question_type, difficulty, level, points in _QUESTION_HEADER.findall(call["input"]):
        content = make_content(
            int(number),
            question_type,
            difficulty,
            float(points),
            stem_offset=7,
            label=f"[{label}] ",
            cognitive_level=level or "apply",
            choices=choices.get(int(number)) or 4,
        )
        variants.append(VariantDraft(source_number=int(number), question=make_draft(content), variation="new scenario"))
    return VariantDraftBatch(variants=variants)


def well_behaved_revision(call: dict[str, Any]) -> RevisedDraft:
    text = call["input"]
    number, question_type, difficulty, level, points = _QUESTION_HEADER.search(text).groups()
    target = re.search(r"Its difficulty becomes (\w+)", text)
    new_difficulty = target.group(1) if target else difficulty
    content = make_content(
        int(number), question_type, new_difficulty, float(points), stems=REVISION_STEMS, cognitive_level=level or "apply"
    )
    return RevisedDraft(question=make_draft(content), change_summary="Raised the cognitive demand.")


def well_behaved_keys(call: dict[str, Any]) -> AnswerKeyBatch:
    """An answer key for each question listed (as saved), fitting it: the second choice of a multiple-choice
    question, and rubrics adding up to the marks of each question and part."""
    listing = call["input"].split("THE QUESTIONS, AS THE PROFESSOR SAVED THEM", 1)[1]
    headers = list(_QUESTION_HEADER.finditer(listing))
    keys = []
    for index, match in enumerate(headers):
        number, question_type, points = int(match.group(1)), match.group(2), float(match.group(5))
        block = listing[match.start() : headers[index + 1].start() if index + 1 < len(headers) else len(listing)]
        if question_type == "mcq":
            letters = re.findall(r"(?m)^  ([A-H])\. ", block)
            correct = letters[1] if len(letters) > 1 else letters[0]
            keys.append(
                QuestionKey(
                    number=number,
                    correct_choice=correct,
                    answer=f"{correct} is correct.",
                    solution=f"Because {correct}.",
                    rubric=None,
                    explanation="The other options misapply the concept.",
                    subparts=None,
                    notes=None,
                )
            )
            continue
        parts = re.findall(r"(?m)^  \(([^)]+)\) \[([\d.]+) pts\]", block)
        half = points / 2
        keys.append(
            QuestionKey(
                number=number,
                correct_choice=None,
                answer=f"Model answer {number}.",
                solution=f"Worked solution {number}.",
                rubric=None
                if parts
                else [RubricItem(criterion="Method", points=half), RubricItem(criterion="Result", points=half)],
                explanation=None,
                subparts=[
                    SubpartKey(
                        label=label, answer=f"answer ({label})", rubric=[RubricItem(criterion="Correct", points=float(marks))]
                    )
                    for label, marks in parts
                ]
                or None,
                notes=None,
            )
        )
    return AnswerKeyBatch(keys=keys)


def clean_review(_call: dict[str, Any]) -> ReviewOutput:
    return ReviewOutput(summary="The exam is consistent with the spec.", issues=[], estimated_total_minutes=80)


def summary_handler(call: dict[str, Any]) -> DocumentSummary:
    return DocumentSummary(
        title="Lecture notes",
        summary="Covers gradient descent and regression.",
        topics=[DocumentTopic(name="Gradient descent", location="Page 1")],
        low_content=False,
    )


_SEGMENT_BLOCK = re.compile(r"<<<DATA \w+ \| excerpt \| ([^>]+)>>>\n(.*?)\n<<<END DATA", re.S)


def segment_handler(call: dict[str, Any]) -> SegmentKnowledge:
    """One topic per excerpt of the section, citing only that excerpt's own location label."""
    topics = []
    for label, content in _SEGMENT_BLOCK.findall(call["input"]):
        words = re.findall(r"[A-Za-z]{4,}", content)
        name = " ".join(words[:3]).lower() or f"topic at {label}"
        location = [label] if re.match(r"(Slide|Page|Section)", label) else []
        topics.append(
            KnowledgeTopic(
                name=name,
                section=None,
                summary=content[:120],
                locations=location,
                concepts=[KnowledgeConcept(name=name, kind="definition", description=content[:200], locations=location)],
                formulas=(
                    [
                        KnowledgeFormula(
                            name="update rule",
                            expression="w = w - \\eta \\nabla L",
                            variables=["η: learning rate"],
                            conditions=None,
                            locations=location,
                            uncertain=False,
                        )
                    ]
                    if "rate" in content.lower()
                    else []
                ),
                examples=[],
                visuals=[],
                misconceptions=[KnowledgeMisconception(description=f"confusing {name}", origin="ai_suggestion", locations=[])],
                bloom_opportunities=[
                    BloomOpportunity(level="remember", idea=f"define {name}"),
                    BloomOpportunity(level="apply", idea=f"use {name} on a small example"),
                    BloomOpportunity(level="analyze", idea=f"diagnose a failure of {name}"),
                ],
            )
        )
    return SegmentKnowledge(topics=topics, warnings=[])


def synthesis_handler(call: dict[str, Any]) -> LectureSynthesis:
    names = re.findall(r"^- (.+?)(?: \[.*?\])? \(", call["input"], re.M)
    relations = (
        [KnowledgeRelation(source_topic=names[0], target_topic=names[1], kind="prerequisite", note="comes first")]
        if len(names) > 1
        else []
    )
    return LectureSynthesis(
        title="Lecture notes",
        overview="Covers gradient descent and regression.",
        sections=["Introduction"],
        learning_objectives=["Apply gradient descent"],
        relations=relations,
    )


def style_handler(_call: dict[str, Any]) -> StyleProfile:
    return StyleProfile(
        exams_analyzed=1,
        common_question_types=["problem"],
        typical_question_length="short",
        difficulty_characteristics="mostly medium",
        conceptual_vs_computational="balanced",
        recall_vs_application="application-heavy",
        wording_style="direct",
        use_of_scenarios="frequent",
        use_of_subquestions="common",
        section_structure="two sections",
        grading_patterns="10 points per problem",
        recurring_preferences=[],
        limitations=[],
        summary="Applied, scenario-based problems.",
    )


def figures_handler(call: dict[str, Any]) -> PictureReading:
    """Reads one diagram on each page or slide it's shown (their numbers are in the request)."""
    numbers = re.search(r"These are (?:page|slide)s? ([\d, ]+) of", call["input"]).group(1).split(", ")
    return PictureReading(
        pages=[
            PagePictures(
                page_number=position,
                pictures=[PictureContent(kind="diagram", informative=True, content=f"Diagram {number}: Created → Running")],
            )
            for position, number in enumerate(numbers, start=1)
        ]
    )


def well_behaved_plan_change(call: dict[str, Any]) -> ExamPlan:
    """The plan it was shown, with question 2 moved to the subject the professor's request names."""
    text = call["input"]
    start = text.index('{"sections":')
    current, _ = json.JSONDecoder().raw_decode(text[start:])
    plan = ExamPlan.model_validate(current)
    request = text.split("(their own words):\n", 1)[1].split("\n\nReturn the complete revised plan", 1)[0]
    plan.questions[1].topic = request.strip()
    return plan


def well_behaved_spec_update(call: dict[str, Any]) -> ExamSpec:
    """The spec it was shown, with the question count an edited brief states ('exactly 7 questions')."""
    text = call["input"]
    shown = text.split("(application data)\n", 1)[1].split("\n\nTHE EDITED BRIEF", 1)[0]
    brief = text.split("replaces the previous brief)\n", 1)[1].split("\n\nReturn the updated ExamSpec now.", 1)[0]
    spec = ExamSpec.model_validate(json.loads(shown))
    count = re.search(r"exactly (\d+) questions", brief)
    if count:
        spec.question_count_min = spec.question_count_max = int(count.group(1))
        spec.question_count_source = "professor"
    return spec


def install_well_behaved(ai: FakeAI) -> FakeAI:
    ai.on("interpret_assessment", well_behaved_interpretation)
    ai.on("update_spec_to_brief", well_behaved_spec_update)
    ai.on("plan_exam", well_behaved_plan)
    ai.on("replan_exam", well_behaved_plan)
    ai.on("change_plan", well_behaved_plan_change)
    ai.on("generate_questions", well_behaved_batch)
    ai.on("generate_question", well_behaved_single)
    ai.on("write_variants", well_behaved_variants)
    ai.on("review_exam", clean_review)
    ai.on("revise_question", well_behaved_revision)
    ai.on("write_answer_keys", well_behaved_keys)
    ai.on("summarize_document", summary_handler)
    ai.on("analyze_lecture_segment", segment_handler)
    ai.on("synthesize_lecture", synthesis_handler)
    ai.on("analyze_previous_exams", style_handler)
    ai.on("read_figures", figures_handler)
    return ai


def subpart(label: str, points: float) -> SubpartOut:
    return SubpartOut(
        label=label,
        prompt=f"Part {label}",
        points=points,
        answer=f"Answer {label}",
        rubric=[RubricItem(criterion="Correct", points=points)],
    )
