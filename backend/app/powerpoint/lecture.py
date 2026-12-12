"""Layouts for compact quantitative lectures. All marks live in the shared, editable slide model."""

from app.powerpoint.schema import Chart, Citation, Equation, Image, Slide, Style, Text


def compose(deck, draft, quiz, reveal, slide_id, image_id):
    # Retain the general layout for dense material, imported dimensions and mixed media.
    if abs(deck.width - 13.333333) > 0.001 or deck.height != 7.5:
        return None
    if draft.nodes or draft.secondary or draft.code or draft.table:
        return None
    focus = draft.focus.strip()
    title = draft.title.strip()
    body = "\n".join(p.strip() for p in draft.points if p.strip())
    if (
        not title
        or len(title) > 56
        or len(focus) > 12
        or len(body) > 205
        or not (focus or draft.series or draft.latex or image_id)
    ):
        return None
    if image_id and (
        draft.layout not in ("title", "example", "summary")
        or draft.series
        or draft.latex
        or len(body) > 138
        or len(title) > 34
        or (draft.layout == "example" and not focus)
    ):
        return None
    if draft.layout == "exercise" and not quiz:
        return None
    if draft.layout in ("title", "summary") and (draft.series or draft.latex or len(body) > 112):
        return None
    if not draft.series and not body:
        return None
    if quiz and (not draft.series or draft.latex or focus or len(quiz[1]) > 4 or max(map(len, quiz[1])) > 26):
        return None
    if draft.series and draft.latex and focus:
        return None
    from app.powerpoint.layouts import fit_size
    from app.powerpoint.validation import inspect_deck

    burgundy = deck.theme.accent
    ink = "#0C192B"
    paper = "#F8FAFD"
    rust = "#AB3B24"
    coral = "#FF785F"
    dark = draft.layout in ("title", "summary")
    worked = draft.layout == "example" and draft.latex and not (draft.series or focus) and len(body) < 116
    heading = paper if dark or worked else ink
    label = "#A8DFCF" if worked else coral if dark else burgundy
    face = "Arial"
    items = []

    def text(value, x, y, w, h, size, *, font="Arial", color=ink, italic=False, bold=False, align="left", locked=False):
        if not value:
            return
        pts = fit_size(value, w, h, size, 14)
        items.append(
            Text(
                x=x,
                y=y,
                width=w,
                height=h,
                text=value,
                locked=locked,
                style=Style(font=font, size=pts, italic=italic, bold=bold, color=color, align=align),
            )
        )

    def formula(x, y, w, h):
        items.append(
            Equation(x=x, y=y, width=w, height=h, latex=draft.latex, style=Style(color="#B5ECFF" if worked else burgundy))
        )

    def graph(x, y, w, h):
        items.append(
            Chart(
                x=x,
                y=y,
                width=w,
                height=h,
                chart="line" if draft.plot == "sigmoid" else draft.plot,
                categories=draft.categories,
                series=draft.series,
                style=Style(size=14, stroke=burgundy),
            )
        )

    if worked:
        text(title, 0.72, 1.06, 11.88, 0.93, 41, font=face, color=heading, align="center", bold=True)
        formula(1.72, 2.43, 9.89, 2.24)
        text(body, 1.1, 5.38, 11.13, 1.39, 22, color=paper, align="center")
    elif image_id:
        # Alternate the portrait and text columns. An example photo shows the source input.
        opening = draft.layout == "title"
        left = 0.70 if opening else 6.68
        if focus:
            text(title, left, 1.14, 6.04, 1.68, 46, color=heading, bold=True)
            text(focus, left - 0.06, 3.02, 6.07, 1.73, 99, color=coral if dark else burgundy, bold=True)
            text(body, left, 5.04, 5.99, 1.81, 22, color=heading)
        else:
            text(title, left - 0.04, 1.74, 6.25, 2.79, 64, color=heading, bold=True)
            text(body, left, 4.84, 5.73, 1.73, 26, color="#B7D9EC" if dark else ink)
        items.append(
            Image(
                x=7.333333 if opening else 0,
                y=0,
                width=6,
                height=7.5,
                asset_id=image_id,
                alt=draft.image_prompt[:240] or title,
                fit="cover",
            )
        )
    elif dark:
        text(title, 0.69, 1.12, 11.93, 1.09, 46, color=heading, bold=True)
        if draft.layout == "summary" and len(draft.points) == 2 and all(p.strip() for p in draft.points):
            text(focus, 0.62, 2.94, 5.81, 2.20, 120, color=coral, bold=True)
            for i, outcome in enumerate(draft.points):
                text(outcome, 6.83, 2.67 + i * 1.89, 5.84, 1.42, 28, color=paper if i == 0 else "#B7D9EC", bold=True)
        else:
            text(focus, 0.64, 2.49, 11.96, 2.60, 136, color=coral, bold=True)
            text(body, 0.76, 5.62, 11.76, 1.18, 26, color=paper)
    else:
        text(title, 0.66, 0.97, 12.02, 0.98, 39, font=face, color=heading, bold=True)
        if quiz:
            question, options, correct = quiz
            graph(0.46, 2.18, 7.23, 4.32)
            text(question, 8.09, 2.10, 4.63, 1.42, 22, bold=True)
            for i, choice in enumerate(options):
                marked = reveal and i == correct
                text(
                    f"{chr(65 + i)}.   {choice}" + ("   ✓" if marked else ""),
                    8.09,
                    3.84 + i * 0.76,
                    4.65,
                    0.65,
                    23,
                    color=burgundy if marked else "#676064" if reveal else ink,
                    bold=marked,
                )
            if reveal and draft.explanation and len(options) <= 3:
                text(draft.explanation, 8.09, 6.04, 4.65, 0.93, 17, color=burgundy)
        elif draft.plot == "threshold" and draft.series and not draft.latex and focus:
            graph(4.87, 2.07, 7.98, 4.57)
            text(focus, 0.65, 2.12, 4.09, 1.64, 86, font=face, bold=True, color="#006861")
            text(body, 0.72, 4.02, 3.95, 2.76, 21)
        elif draft.series:
            graph(0.42, 2.1, 7.64, 4.56)
            if draft.latex:
                formula(8.40, 2.25, 4.06, 1.33)
            elif focus:
                text(focus, 8.34, 2.07, 4.38, 1.48, 86, font=face, italic=True, color=burgundy)
            text(body, 8.39, 3.98 if focus or draft.latex else 2.42, 4.28, 2.78 if focus or draft.latex else 4.12, 21)
        elif draft.latex:
            formula(0.80, 2.48, 5.83, 3.15)
            if focus:
                text(focus, 7.40, 2.35, 5.18, 1.22, 65, font=face, italic=True, color=burgundy)
            text(body, 7.45, 3.82 if focus else 2.64, 5.18, 2.79 if focus else 3.76, 23)
        else:
            text(focus, 0.64, 2.47, 6.02, 2.78, 123, font=face, italic=True, color=rust)
            text(body, 6.97, 2.55, 5.63, 3.6, 26)
    top = "Answer" if reveal else "Quick check" if quiz else deck.title if not dark else ""
    if image_id and draft.layout != "title":
        top = ""
        text(deck.course[:40], 6.68, 0.39, 5.82, 0.32, 14, bold=True, color=label, locked=True)
    else:
        text(deck.course[:40], 0.72, 0.39, 5.82, 0.32, 14, bold=True, color=label, locked=True)
    text(top[:48], 6.72, 0.39, 5.88, 0.32, 14, color=label, align="right", locked=True)
    result = Slide(
        **({"id": slide_id} if slide_id else {}),
        title=title,
        layout=draft.layout,
        background=ink if worked or dark else paper,
        notes=draft.notes[:6000],
        elements=items,
        citations=[Citation(source_id=c.source_id, location=c.location) for c in draft.citations],
    )
    if inspect_deck(deck.model_copy(update={"slides": [result]})):
        return None
    return result
