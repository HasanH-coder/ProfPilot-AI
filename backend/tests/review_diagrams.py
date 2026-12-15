"""Slides 8 and 19 of the generated product review deck, rebuilt from its text: a branching research pipeline and two
long chains, both set under the points. Shared by the tests and by a script that renders them for a look."""

from app.powerpoint.schema import DeckSpec, DiagramEdge, DiagramNode
from tests.powerpoint_samples import draft

RESEARCH = draft(
    "A research agent could trace claims to evidence",
    points=[
        "Professors would approve the plan and the finished manuscript.",
        "The writer would cite only verified papers and trace each number to an experiment log.",
    ],
    secondary=["PaperOrchestra, Google Cloud AI Research, arXiv 2604.05018"],
    nodes=[
        DiagramNode(id="plan", label="Plan: professor approves", row=1, column=0),
        DiagramNode(id="lit", label="Literature: verify papers", row=0, column=1),
        DiagramNode(id="fig", label="Figures: plot and critique", row=2, column=1),
        DiagramNode(id="write", label="Write from verified evidence", row=1, column=2),
        DiagramNode(id="review", label="Review: keep improvements", row=1, column=3),
        DiagramNode(id="build", label="Build: professor approves", row=1, column=4),
    ],
    edges=[
        DiagramEdge(source="plan", target="lit", label="Queries"),
        DiagramEdge(source="plan", target="fig", label="Data"),
        DiagramEdge(source="lit", target="write", label="Papers"),
        DiagramEdge(source="fig", target="write", label="Plots"),
        DiagramEdge(source="write", target="review", label="Draft"),
        DiagramEdge(source="review", target="build", label="Revision"),
    ],
)

INGEST = ["Ingest once", "Read pages and transcribe scans", "Create overlapping, page-labelled chunks"]
INGEST += ["Embed each chunk: 1,536 numbers", "pgvector HNSW and full-text storage"]
RETRIEVE = ["Retrieve per request", "Professor’s prompt or planned topic", "Vector and full-text search"]
RETRIEVE += ["Reciprocal rank fusion", "Select top 12 excerpts", "S1, S2 and source slides"]
RETRIEVAL = draft(
    "Retrieval gives writers the relevant course pages",
    points=[
        "Each text chunk contains about 2,400 characters, with 300 characters of overlap.",
        "Writers receive the top 12 excerpts within a 24k-character limit.",
    ],
    nodes=[DiagramNode(id=f"a{i}", label=label, row=i, column=0) for i, label in enumerate(INGEST)]
    + [DiagramNode(id=f"b{i}", label=label, row=i, column=1) for i, label in enumerate(RETRIEVE)],
    edges=[DiagramEdge(source=f"a{i}", target=f"a{i + 1}", label="") for i in range(len(INGEST) - 1)]
    + [DiagramEdge(source=f"b{i}", target=f"b{i + 1}", label="") for i in range(len(RETRIEVE) - 1)],
)


def review_deck() -> DeckSpec:
    return DeckSpec(title="ProfPilot AI: Product and Engineering Review", course="ProfPilot AI · Product review")
