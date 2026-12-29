"""Имена, ID и города из файла — чужой текст. Здесь они готовятся к показу буквально: в Markdown (IN-X04) и на графе (IN-X05).

Вызывать эти функции должен экран. Экран редакции 9 (app_v9.py) их пока не вызывает: он закрыт для изменений.
"""
from __future__ import annotations

import re

import networkx as nx

from trace_v9 import network

JOIN = "\u2060"                                      # невидимый разделитель слова: адреса, почту и :коды: Streamlit находит уже после снятия экранирования
_PUNCTUATION = re.compile(r"([!-/:-@\[-`{-~])")      # все знаки препинания ASCII: Markdown разрешает экранировать любой из них


def markdown(value) -> str:
    """Для st.markdown, подписей и кнопок. При копировании с экрана разделитель остаётся в тексте."""
    s = _PUNCTUATION.sub(r"\\\1", str(value))
    s = re.sub(r"(\\[:@])(?=.)", rf"\1{JOIN}", s)
    return re.sub(r"(?i)(www)(?=\\\.)", rf"\1{JOIN}", s)


def tags(value) -> str:
    """Для подписей Plotly: там действуют теги и формулы между знаками $."""
    s = str(value)
    for a, b in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ("$", "&#36;")): s = s.replace(a, b)
    return s


def figure(graph, pos, cut="retro", selected=None):
    """Рисунок trace_v9.network, на котором имена показаны буквально. Выбор узла возвращает настоящее имя счёта."""
    names = {a: tags(a) for a in graph}; back = {v: k for k, v in names.items()}
    safe = nx.MultiDiGraph(); safe.add_nodes_from((names[a], d) for a, d in graph.nodes(data=True))
    safe.add_edges_from((names[u], names[v], tags(k), e) for u, v, k, e in graph.edges(keys=True, data=True))
    fig = network.figure(safe, {names[a]: xy for a, xy in pos.items() if a in names}, cut, names.get(selected))
    for trace in fig.data:
        if trace.customdata is not None: trace.customdata = [[back[c[0]]] for c in trace.customdata]
    return fig
