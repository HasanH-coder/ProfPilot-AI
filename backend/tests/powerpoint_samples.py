"""Reproducible academic PPTX fixtures using the application's exporter."""

import argparse
import asyncio
import io
import math
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from PIL import Image as PILImage
from PIL import ImageDraw

from app.powerpoint.layouts import DraftCitation, SlideDraft, default_theme, layout_slide
from app.powerpoint.render import render_powerpoint
from app.powerpoint.schema import DeckSpec, Image, Source

OSTEP = "https://pages.cs.wisc.edu/~remzi/OSTEP/cpu-sched.pdf"
NIST = "https://doi.org/10.6028/NIST.SP.800-94"
ODS = "https://opendatastructures.org/ods-python/6_2_BinarySearchTree_Unbala.html"
MLP = "https://www.deeplearningbook.org/contents/mlp.html"


def draft(title, *, layout="content", points=(), notes="", **fields) -> SlideDraft:
    return SlideDraft.model_validate(
        {
            "title": title,
            "layout": layout,
            "points": list(points),
            "secondary": [],
            "code": "",
            "language": "",
            "latex": "",
            "table": [],
            "categories": [],
            "series": [],
            "nodes": [],
            "edges": [],
            "image_asset": "",
            "image_prompt": "",
            "notes": notes,
            "citations": [],
            **fields,
        }
    )


def node(id, label, column, row):
    return {"id": id, "label": label, "column": column, "row": row}


def edge(source, target, label=""):
    return {"source": source, "target": target, "label": label}


def lecture(title, course, source, url, section, slides, *, theme="academic") -> DeckSpec:
    source_id = uuid5(NAMESPACE_URL, url)
    deck = DeckSpec(
        title=title,
        course=course,
        theme=default_theme(theme),
        sources=[Source(id=source_id, title=source, kind="material", locations=[section])],
    )
    cover = draft(title, layout="title", points=[course], notes="Ask students to identify one practical application.")
    refs = draft(
        "References",
        layout="references",
        points=[source, section, url],
        notes="The worked examples and discussion scenarios are original instructional fixtures.",
    )
    for slide in [cover, *slides, refs]:
        if slide.layout not in ("title", "exercise"):
            slide.citations = [DraftCitation(source_id=str(source_id), location=section)]
        deck.slides.append(layout_slide(deck, slide))
    return DeckSpec.model_validate(deck.model_dump())


def cpu_scheduling():
    return lecture(
        "CPU Scheduling",
        "Operating Systems",
        "Arpaci-Dusseau & Arpaci-Dusseau · OSTEP",
        OSTEP,
        "Chapter 7",
        [
            draft(
                "Evaluate a scheduling policy",
                points=[
                    "Turnaround is completion time minus arrival time.",
                    "Response is first execution time minus arrival time.",
                    "Fairness and throughput measure different goals.",
                ],
                notes="Have students identify the timestamps on a one-CPU timeline.",
            ),
            draft(
                "Compare three scheduling policies",
                layout="columns",
                points=["Workload and metric both matter."],
                table=[
                    ["Policy", "Selection rule", "Trade-off"],
                    ["FCFS", "Arrival order", "Convoy effect"],
                    ["SJF", "Shortest job first", "Requires a job-length estimate"],
                    ["Round robin", "Time slice per job", "Switch overhead"],
                ],
                notes="Specify that the SJF example assumes known service times. Discuss staggered arrivals.",
            ),
            draft(
                "Round robin rotates ready tasks",
                points=[
                    "Dispatch from the ready queue.",
                    "A task can block for I/O.",
                    "When a time slice expires, runnable work joins the queue again.",
                ],
                nodes=[node("ready", "Ready queue", 0, 0), node("cpu", "CPU", 1, 0), node("wait", "Waiting for I/O", 1, 1)],
                edges=[edge("ready", "cpu", "Dispatch"), edge("cpu", "wait", "Blocks"), edge("wait", "ready", "I/O completes")],
                notes="Trace both a blocked task and a task that used its whole time slice.",
            ),
            draft(
                "Worked example with three jobs",
                layout="example",
                points=[
                    "The jobs arrive together and require 6, 2, and 4 ms.",
                    "FCFS completion times are 6, 8, and 12 ms.",
                    "SJF completion times are 2, 6, and 12 ms.",
                ],
                table=[["Order", "Mean turnaround"], ["FCFS: A, B, C", "8.67 ms"], ["SJF: B, C, A", "6.67 ms"]],
                notes="Ignore context switch cost. Verify both averages and identify which job waited longest.",
            ),
        ],
    )


def intrusion_detection():
    return lecture(
        "Intrusion Detection Systems",
        "Computer Security",
        "Scarfone & Mell · NIST SP 800-94",
        NIST,
        "Sections 2–3",
        [
            draft(
                "Detection supports security monitoring",
                points=[
                    "An IDS observes events and flags activity that warrants investigation.",
                    "Preventive controls can block suspicious activity.",
                    "Analysts corroborate alerts before escalating them.",
                ],
                notes="Discuss how alerts differ from confirmed incidents.",
            ),
            draft(
                "From telemetry to defensive triage",
                points=[
                    "Sensors collect selected host or network events.",
                    "Detection logic enriches or correlates events.",
                    "Analysts investigate, document, and escalate when warranted.",
                ],
                nodes=[node("sensor", "Sensors", 0, 0), node("analysis", "Detection", 1, 0), node("triage", "Triage", 1, 1)],
                edges=[edge("sensor", "analysis"), edge("analysis", "triage")],
                notes="Ask where an asset inventory can help prioritize an alert.",
            ),
            draft(
                "Compare detection approaches",
                layout="columns",
                points=["Different approaches support complementary signals."],
                table=[
                    ["Approach", "Signal", "Concern"],
                    ["Signature", "Known patterns", "Coverage gaps"],
                    ["Anomaly", "Behavior deviations", "Benign changes"],
                    ["Protocol analysis", "Unexpected states", "Context and cost"],
                ],
                notes="Compare an unusual backup with an expected maintenance window.",
            ),
            draft(
                "Exercise: Triage a noisy alert",
                layout="exercise",
                points=[
                    "A file server reports failed logins during a maintenance window.",
                    "Check approved activity and compare identity logs and asset records.",
                    "Describe the evidence you need before escalating.",
                ],
                notes="Use fictitious logs and score the quality of evidence gathering.",
            ),
        ],
        theme="seminar",
    )


def binary_search_trees():
    return lecture(
        "Binary Search Trees",
        "Data Structures",
        "Pat Morin · Open Data Structures",
        ODS,
        "Section 6.2",
        [
            draft(
                "The search-tree invariant",
                points=[
                    "Keys in a left subtree are less than its root key.",
                    "Keys in a right subtree are greater than its root key.",
                    "Assume distinct keys for these examples.",
                ],
                nodes=[node("r", "8", 1, 0), node("l", "3", 0, 1), node("h", "10", 2, 1), node("m", "6", 1, 2)],
                edges=[edge("r", "l"), edge("r", "h"), edge("l", "m")],
                notes="Ask whether 9 can be in the left subtree of 8.",
            ),
            draft(
                "Search follows one path",
                layout="example",
                points=["Compare the requested key at each visited node."],
                code=(
                    "def contains(node, key):\n"
                    "    while node is not None:\n"
                    "        if key == node.key:\n"
                    "            return True\n"
                    "        if key < node.key:\n"
                    "            node = node.left\n"
                    "        else:\n"
                    "            node = node.right\n"
                    "    return False"
                ),
                language="python",
                notes="Trace a hit and a miss. The loop stops at a match or null child.",
            ),
            draft(
                "Insert 7 into the example tree",
                layout="example",
                points=[
                    "7 is less than 8, so visit 3.",
                    "7 is greater than 3, so visit 6.",
                    "Attach 7 as the right child of 6.",
                ],
                nodes=[node("r", "8", 1, 0), node("l", "3", 0, 1), node("m", "6", 1, 2), node("new", "7", 2, 3)],
                edges=[edge("r", "l"), edge("l", "m"), edge("m", "new")],
                notes="The visual isolates the insertion path. The existing right subtree of 8 stays in place.",
            ),
            draft(
                "Exercise: Compare two tree shapes",
                layout="exercise",
                points=[
                    "Search and insertion take O(h), where h is the tree height.",
                    "Insert 4, 2, 6, 1, 3, 5, 7. Then insert the same keys in increasing order into a fresh tree.",
                    "Compare the search path for 7 in both trees.",
                ],
                notes="Have students sketch the trees and count comparisons.",
            ),
        ],
    )


def neural_networks():
    deck = lecture(
        "Neural Networks",
        "Machine Learning",
        "Goodfellow, Bengio & Courville · Deep Learning",
        MLP,
        "Chapter 6",
        [
            draft(
                "Compute one artificial unit",
                points=["Take a weighted sum of the inputs.", "Add a bias and apply an activation."],
                latex=r"z = \sum_{i=1}^{d} w_i x_i + b,\qquad a = \sigma(z)",
                notes="For x=(1, 2), w=(0.5, −1), and b=0.5, the pre-activation is −1.",
            ),
            draft(
                "Compose units into layers",
                points=[
                    "Inputs carry feature values.",
                    "Hidden units compute representations.",
                    "The output maps the representation to a prediction.",
                ],
                nodes=[
                    node("x1", "x₁", 0, 0),
                    node("x2", "x₂", 0, 1),
                    node("h1", "h₁", 1, 0),
                    node("h2", "h₂", 1, 1),
                    node("y", "ŷ", 2, 0),
                ],
                edges=[edge("x1", "h1"), edge("x1", "h2"), edge("x2", "h1"), edge("x2", "h2"), edge("h1", "y"), edge("h2", "y")],
                notes="Count the weights between the input and hidden layers, excluding the bias terms.",
            ),
            draft(
                "Sigmoid maps scores to (0, 1)",
                layout="example",
                points=["Slope is steepest around zero.", "The tails approach 0 and 1."],
                categories=[str(x) for x in range(-4, 5)],
                series=[{"name": "Logistic sigmoid", "values": [round(1 / (1 + math.exp(-x)), 4) for x in range(-4, 5)]}],
                notes="Chart values come from evaluating the sigmoid at nine integer inputs.",
            ),
            draft(
                "Match the output to the task",
                layout="columns",
                points=["The prediction target determines the output layer."],
                table=[
                    ["Task", "Example output"],
                    ["Binary classification", "Sigmoid"],
                    ["Multiclass classification", "Softmax"],
                    ["Regression", "Linear unit"],
                ],
                notes="Discuss when classification scores can be interpreted as probabilities.",
            ),
            xor := draft(
                "An XOR classification fixture",
                layout="example",
                points=[
                    "Class membership alternates across the corners.",
                    "A single linear boundary cannot separate the classes.",
                ],
                notes="The image represents an original, synthetic data set. Ask students to try to draw a separating line.",
            ),
        ],
        theme="seminar",
    )
    image = PILImage.new("RGB", (720, 480), "#F1F6F8")
    draw = ImageDraw.Draw(image)
    draw.rectangle((180, 62, 580, 384), fill="#FFFFFF", outline="#214B61", width=3)
    for x, y, color in ((268, 137, "#214B61"), (492, 137, "#A83E58"), (268, 309, "#A83E58"), (492, 309, "#214B61")):
        draw.ellipse((x - 27, y - 27, x + 27, y + 27), fill=color)
    draw.text((180, 409), "Blue and rose points represent the two synthetic classes.", fill="#214B61", font_size=15)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    asset_id = uuid5(NAMESPACE_URL, "profpilot-fixture:xor")
    # Lay the slide out again with its picture, keeping its ID. The draft already carries the citation.
    slide = layout_slide(deck, xor, image_id=asset_id, slide_id=deck.slides[-2].id)
    next(obj for obj in slide.elements if isinstance(obj, Image)).alt = "Four synthetic XOR observations."
    deck.slides[-2] = slide
    return deck, {asset_id: ({"mime": "image/png", "width": 720, "height": 480, "origin": {}}, stream.getvalue())}


def long_fixture():
    deck = DeckSpec(title="Long Deck Export Fixture", course="Synthetic engineering fixture")
    for index in range(100):
        slide = draft(
            f"Batch and ordering checkpoint {index + 1:03d}",
            layout="title" if not index else "content",
            points=[
                f"Expected slide index: {index + 1}.",
                f"Illustrative batch number: {index // 5 + 1}.",
                "Checks array order, notes, export size, and rendering.",
            ],
            notes=f"Fixture index {index + 1}.",
        )
        deck.slides.append(layout_slide(deck, slide))
    return deck


async def write_examples(destination):
    destination.mkdir(parents=True, exist_ok=True)
    neural, images = neural_networks()
    examples = [
        ("cpu-scheduling", cpu_scheduling(), {}),
        ("intrusion-detection-systems", intrusion_detection(), {}),
        ("binary-search-trees", binary_search_trees(), {}),
        ("neural-networks", neural, images),
        ("long-export-100-slides", long_fixture(), {}),
    ]
    for name, deck, assets in examples:
        (destination / (name + ".pptx")).write_bytes(await render_powerpoint(deck, assets))
        print(f"{name}: {len(deck.slides)} slides")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    asyncio.run(write_examples(parser.parse_args().output))
