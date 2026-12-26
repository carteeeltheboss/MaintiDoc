"""Export the LangGraph compiled by MaintiDoc, without a rendering service."""

from pathlib import Path
import re
from unittest.mock import patch

from langgraph.graph import END, START, StateGraph
from PIL import Image, ImageDraw, ImageFont

from maintidoc.langgraph_adapter import run_langgraph
from maintidoc.retrieval import RetrievalResult
from maintidoc.workflow import Workflow
from maintidoc.workflow_fixture import FixtureLanguageProvider


OUTPUT = Path(__file__).resolve().parents[1] / "follow up" / "assets" / "ticket3"


class RetryProbe(FixtureLanguageProvider):
    def reformulate(self, query, subqueries, verdict):
        return (f"{query} reformulated",)


def capture_graph():
    """Observe the application's own compile call while exercising a local retry."""
    original_compile = StateGraph.compile
    compiled_graphs = []

    def capture(builder, *args, **kwargs):
        compiled = original_compile(builder, *args, **kwargs)
        compiled_graphs.append(compiled)
        return compiled

    def empty_search(_query, _strategy):
        return RetrievalResult("insufficient_evidence", "no_candidates", {}, [], "none", {}, None)

    with patch.object(StateGraph, "compile", capture):
        state = run_langgraph(Workflow(empty_search, RetryProbe(), max_retries=1), "Diagram probe")

    (compiled,) = compiled_graphs
    graph = compiled.get_graph()
    route = (START, *state.trace, END)
    observed = set(zip(route, route[1:]))
    declared = {(edge.source, edge.target) for edge in graph.edges}
    if state.retries != 1 or state.status != "insufficient_evidence" or not observed <= declared:
        raise RuntimeError("The application's retry trace does not match the compiled graph")
    return graph, route


def draw_png(graph, route, output):
    """Use an adjacency matrix so all declared branches and loops stay legible."""
    names = list(graph.nodes)
    edges = {(edge.source, edge.target): edge for edge in graph.edges}
    observed = set(zip(route, route[1:]))
    left, top, cell_w, cell_h = 265, 365, 158, 98
    width = left + len(names) * cell_w + 95
    grid_end = top + len(names) * cell_h
    height = grid_end + 320
    image = Image.new("RGB", (width, height), "#f7f9fa")
    draw = ImageDraw.Draw(image)
    ink, muted, accent = "#182e36", "#51666d", "#08776e"
    title = ImageFont.load_default(size=66)
    body = ImageFont.load_default(size=29)
    small = ImageFont.load_default(size=23)
    side = ImageFont.load_default(size=25)

    draw.text((88, 65), "MaintiDoc  /  LangGraph", fill=ink, font=title)
    draw.text(
        (90, 157), f"Compiled graph · {len(names)} nodes · {len(graph.edges)} edges",
        fill=muted, font=body,
    )
    draw.text((90, 209), "Each cell connects its source row to its destination column.", fill=muted, font=body)
    draw.text((left, 275), "DESTINATION", fill=accent, font=small)
    draw.text((90, 331), "SOURCE", fill=accent, font=small)

    for index, name in enumerate(names):
        x = left + index * cell_w + cell_w / 2
        y = top + index * cell_h + cell_h / 2
        color = accent if name in (START, END) else ink
        draw.text((x, top - 24), name, anchor="mm", fill=color, font=small)
        draw.text((left - 18, y), name, anchor="rm", fill=color, font=side)

    for row, source in enumerate(names):
        for col, target in enumerate(names):
            x, y = left + col * cell_w, top + row * cell_h
            edge = edges.get((source, target))
            active = (source, target) in observed
            fill = "#e1f1eb" if active else "#e9edf6" if edge else "#ffffff"
            draw.rectangle((x, y, x + cell_w, y + cell_h), fill=fill, outline="#c6d3d8", width=2)
            if edge:
                symbol = str(edge.data or ("C" if edge.conditional else "D"))
                draw.text(
                    (x + cell_w / 2, y + cell_h / 2), symbol, anchor="mm",
                    fill=accent if active else "#405387", font=body,
                )

    draw.text(
        (90, grid_end + 35), "D  Direct edge      C  Conditional edge      end  Conditional exit",
        fill=muted, font=body,
    )
    draw.text((90, grid_end + 95), "Green cells show an executed retry trace with one retry enabled.",
              fill=accent, font=body)
    x, y = 90, grid_end + 155
    for index, name in enumerate(route):
        box_width = int(draw.textlength(name, font=small)) + 38
        draw.rounded_rectangle((x, y, x + box_width, y + 49), radius=10, fill="#e1f1eb")
        draw.text((x + box_width / 2, y + 24), name, anchor="mm", fill=ink, font=small)
        x += box_width
        if index < len(route) - 1:
            draw.line((x + 5, y + 24, x + 29, y + 24), fill=accent, width=3)
            draw.polygon([(x + 23, y + 18), (x + 31, y + 24), (x + 23, y + 30)], fill=accent)
            x += 36
    image.save(output, dpi=(200, 200))
    with Image.open(output) as saved:
        saved.load()
        if saved.format != "PNG" or saved.size != (width, height):
            raise RuntimeError("The exported PNG could not be verified")
    return width, height


def main():
    graph, route = capture_graph()
    mermaid = graph.draw_mermaid()
    rendered_edges = re.findall(r"^\t(\w+) (?:-->|-\.(?:.*?\.)?->) (\w+);$", mermaid, re.MULTILINE)
    if sorted(rendered_edges) != sorted((edge.source, edge.target) for edge in graph.edges):
        raise RuntimeError("Mermaid does not contain every compiled edge")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "langgraph.mmd").write_text(mermaid + "\n", encoding="utf-8")
    png = OUTPUT / "langgraph.png"
    width, height = draw_png(graph, route, png)
    print(f"{png} ({width} × {height}, verified)")


if __name__ == "__main__":
    main()
