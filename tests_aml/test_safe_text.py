"""SEC-17, IN-X04, IN-X05: имена из файла показываются буквально в Markdown и на графе."""
import html
import re

import pytest

from rulekit import rows, to_bytes
from trace_aml.safe_text import JOIN, figure, markdown, tags
from trace_aml.v9_fast import analyze
from trace_v9.io import load_bytes
from trace_v9.network import rings_layout

EVIL = ["**A**", "[текст](http://x)", ":red[стоп]", "$x^2$", "<script>alert(1)</script>", "<b>x</b>", "# A", "- A", "1. A", "`x`", "a|b", "~~A~~", "https://x.kz", "www.x.kz", "a@b.kz", ":smile:", "&lt;", "\\"]


@pytest.mark.parametrize("name", EVIL)
def test_markdown_marks_are_escaped_and_text_is_kept(name):
    out = markdown(name)
    assert re.sub(r"\\(.)", r"\1", out.replace(JOIN, "")) == name
    assert not re.search(r"(?<!\\)(?:\\\\)*[*_`~\[\]()<>#$&|:!+\-.@]", out.replace("\\\\", "")), out


@pytest.mark.parametrize("name", EVIL)
def test_tags_are_replaced(name):
    out = tags(name); assert "<" not in out and ">" not in out and "$" not in out and html.unescape(out) == name


def test_graph_shows_names_literally():
    r = analyze(load_bytes(to_bytes(rows([(0, "<b>A</b>", "$M$", 200_000, "<i>a</i>"), (20, "$M$", "C&D", 190_000, "c")]))))
    fig = figure(r.graph, rings_layout({"$M$": 0, "<b>A</b>": 1, "C&D": 1}), selected="$M$")
    shown = " ".join(str(x) for tr in fig.data for part in (tr.text, tr.hovertext) if part is not None for x in part)
    assert "<b>A" not in shown and "<i>" not in shown and "&lt;b&gt;A" in shown and "&#36;M&#36;" in shown
    assert {c[0] for tr in fig.data if tr.customdata is not None for c in tr.customdata} == {"<b>A</b>", "$M$", "C&D"}, "выбор узла должен вернуть настоящее имя"
