"""Version 1 of the editable presentation contract. Geometry is in inches; fonts are in points."""

from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(max_length=6000)]
Short = Annotated[str, StringConstraints(max_length=250)]
Number = Annotated[float, Field(allow_inf_nan=False, ge=-1e15, le=1e15)]
Positive = Annotated[float, Field(gt=0, le=40, allow_inf_nan=False)]
Layout = Literal["title", "section", "content", "columns", "example", "exercise", "summary", "references"]


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Theme(Spec):
    name: Title = "AUB Academic"
    font: Title = "Arial"
    heading_size: float = Field(default=32, ge=16, le=56)
    body_size: float = Field(default=22, ge=12, le=36)
    background: Color = "#F8F8F8"  # The AUB template's light content area; the header band stays white.
    ink: Color = "#242125"
    accent: Color = "#830029"
    slide_numbers: bool = True
    # "band" is the AUB template: a course header and the title on an accent band. "plain" sets the title alone at
    # the top left on white, with prose points, unframed formulas and ruled tables, like a well-made Beamer deck.
    frame: Literal["band", "plain"] = "band"


class Style(Spec):
    font: Title = "Arial"
    size: float = Field(default=22, ge=6, le=144)
    color: Color = "#242125"
    fill: Color | None = None
    stroke: Color | None = None
    bold: bool = False
    italic: bool = False
    underline: bool = False
    align: Literal["left", "center", "right"] = "left"


class ObjectSpec(Spec):
    id: UUID = Field(default_factory=uuid4)
    x: float = Field(ge=-40, le=40, allow_inf_nan=False)
    y: float = Field(ge=-40, le=40, allow_inf_nan=False)
    width: Positive
    height: Positive
    rotation: float = Field(default=0, ge=-360, le=360, allow_inf_nan=False)
    locked: bool = False
    allow_overlap: bool = False
    style: Style = Field(default_factory=Style)


class Text(ObjectSpec):
    type: Literal["text"] = "text"
    text: Body
    bullets: bool = False


class Run(Spec):
    text: Body
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: Color | None = None


class RichText(ObjectSpec):
    type: Literal["rich_text"] = "rich_text"
    runs: list[Run] = Field(min_length=1, max_length=100)


class Code(ObjectSpec):
    type: Literal["code"] = "code"
    text: Body
    language: Short = "python"


class Equation(ObjectSpec):
    type: Literal["equation"] = "equation"
    latex: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class Shape(ObjectSpec):
    type: Literal["shape"] = "shape"
    shape: Literal["rect", "roundRect", "ellipse", "diamond"]
    text: Body = ""


class Line(ObjectSpec):
    type: Literal["line", "connector"] = "line"
    arrow: bool = True
    flip_x: bool = False
    flip_y: bool = False


class Image(ObjectSpec):
    type: Literal["image"] = "image"
    asset_id: UUID
    alt: Short = ""
    fit: Literal["contain", "cover", "stretch"] = "contain"


class Table(ObjectSpec):
    type: Literal["table"] = "table"
    rows: list[Annotated[list[Short], Field(min_length=1, max_length=12)]] = Field(min_length=1, max_length=20)
    # "grid": an accent header row over striped, bordered rows. "lines": three horizontal rules and no fills, with
    # text left and numbers right, as a typeset paper's tables.
    rules: Literal["grid", "lines"] = "grid"

    @model_validator(mode="after")
    def rectangle(self):
        if any(len(row) != len(self.rows[0]) for row in self.rows):
            raise ValueError("Table rows must have the same number of cells.")
        return self


class Series(Spec):
    name: Title
    values: list[Number] = Field(min_length=1, max_length=40)


class Chart(ObjectSpec):
    type: Literal["chart"] = "chart"
    chart: Literal["bar", "line", "pie", "threshold"] = "bar"
    categories: list[Title] = Field(min_length=1, max_length=40)
    series: list[Series] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def series_matches(self):
        if any(len(series.values) != len(self.categories) for series in self.series):
            raise ValueError("Each series must have one value per category.")
        if self.chart == "threshold" and (
            len(self.series) != 2
            or len(set(self.series[1].values)) != 1
            or any(not 0 <= v <= 1 for series in self.series for v in series.values)
        ):
            raise ValueError("Threshold charts need probabilities and a constant cutoff, both between zero and one.")
        if self.chart == "pie" and (len(self.series) != 1 or min(self.series[0].values) < 0 or sum(self.series[0].values) <= 0):
            raise ValueError("Pie charts require one nonnegative series with a positive total.")
        return self


class DiagramNode(Spec):
    id: Title
    label: Title
    column: int = Field(ge=0, le=7)
    row: int = Field(ge=0, le=7)


class DiagramEdge(Spec):
    source: Title
    target: Title
    label: Short = ""


class Diagram(ObjectSpec):
    type: Literal["diagram"] = "diagram"
    nodes: list[DiagramNode] = Field(min_length=1, max_length=24)
    edges: list[DiagramEdge] = Field(default_factory=list, max_length=36)

    @model_validator(mode="after")
    def valid_graph(self):
        ids = {node.id for node in self.nodes}
        positions = {(node.row, node.column) for node in self.nodes}
        if len(ids) != len(self.nodes) or len(positions) != len(self.nodes):
            raise ValueError("Diagram nodes must have unique IDs and grid positions.")
        if any(edge.source == edge.target or not {edge.source, edge.target} <= ids for edge in self.edges):
            raise ValueError("Diagram edges must connect two different existing nodes.")
        return self


Element = Annotated[
    Text | RichText | Code | Equation | Shape | Line | Image | Table | Chart | Diagram,
    Field(discriminator="type"),
]


class Source(Spec):
    id: UUID
    title: Title
    kind: Literal["material", "style", "image"]
    origin: Literal["asset", "course"] = "asset"
    locations: list[Short] = Field(default_factory=list, max_length=300)


class Citation(Spec):
    source_id: UUID
    location: Short


class Slide(Spec):
    id: UUID = Field(default_factory=uuid4)
    layout: Layout = "content"
    title: Short = ""
    background: Color | None = None
    elements: list[Element] = Field(default_factory=list, max_length=80)
    notes: Body = ""
    citations: list[Citation] = Field(default_factory=list, max_length=30)


class DeckSpec(Spec):
    schema_version: Literal[1] = 1
    id: UUID = Field(default_factory=uuid4)
    revision: int = Field(default=0, ge=0)
    title: Title
    course_id: UUID | None = None
    course: Short = ""
    width: Annotated[float, Field(ge=4, le=30, allow_inf_nan=False)] = 13.333333
    height: Annotated[float, Field(ge=3, le=20, allow_inf_nan=False)] = 7.5
    theme: Theme = Field(default_factory=Theme)
    sources: list[Source] = Field(default_factory=list, max_length=40)
    slides: list[Slide] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_ids_and_citations(self):
        ids = [slide.id for slide in self.slides]
        ids.extend(element.id for slide in self.slides for element in slide.elements)
        ids.extend(source.id for source in self.sources)
        if len(ids) != len(set(ids)):
            raise ValueError("Slide, element, and source IDs must be unique within the presentation.")
        sources = {source.id: source for source in self.sources if source.kind != "style"}
        for slide in self.slides:
            for citation in slide.citations:
                source = sources.get(citation.source_id)
                if not source or citation.location not in source.locations:
                    raise ValueError("A citation must use a known source and location.")
        return self

    def images(self) -> set[UUID]:
        return {element.asset_id for slide in self.slides for element in slide.elements if isinstance(element, Image)}


class Preferences(Spec):
    teaching: Body = ""
    theme: Theme = Field(default_factory=Theme)
    density: Literal["concise", "balanced", "detailed"] = "balanced"
    examples: Literal["theory", "balanced", "practical"] = "balanced"
    enabled: bool = True
