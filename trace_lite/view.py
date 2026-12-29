"""Рисунок графа из готового подграфа движка. Баллы здесь не считаются."""
import math

import plotly.graph_objects as go

from .explain import money

COLORS = {"низкий": "#8A97A6", "средний": "#C98A1B", "высокий": "#B3342D"}


def rings_layout(dist):
    """Выбранный счёт в центре, соседи 1-го и 2-го шага на окружностях."""
    pos = {}
    for step in sorted(set(dist.values())):
        names = sorted(a for a, k in dist.items() if k == step)
        for i, a in enumerate(names):
            ang = 2 * math.pi * i / len(names) + step * .4 + math.pi / 2
            pos[a] = (step * math.cos(ang), step * math.sin(ang))
    return pos


def flow_layout(graph):
    """Слева направо по времени первого появления счёта; кольцо рисуется по окружности."""
    edges = sorted(graph.edges(data=True), key=lambda e: e[2]["timestamp"])
    first = edges[0][0]
    if any(v == first for _, v, _ in edges):
        order = list(dict.fromkeys(u for u, _, _ in edges))
        return {a: (math.cos(math.pi / 2 - 2 * math.pi * i / len(order)),
                    math.sin(math.pi / 2 - 2 * math.pi * i / len(order))) for i, a in enumerate(order)}
    layer = {}
    for u, v, _ in edges:
        layer.setdefault(u, 0)
        layer[v] = max(layer.get(v, 0), layer[u] + 1)
    cols = {}
    for a, k in layer.items():
        cols.setdefault(k, []).append(a)
    return {a: (k, (len(c) - 1) / 2 - i) for k, c in cols.items() for i, a in enumerate(c)}


def figure(graph, pos, selected=None):
    fig = go.Figure()
    pairs = {}
    for u, v, k, e in graph.edges(keys=True, data=True):
        pairs.setdefault((u, v), []).append((k, e))
    arrows, hx, hy, ht = [], [], [], []
    for (u, v), items in pairs.items():
        worst = max((e for _, e in items), key=lambda e: e["risk_score"])
        (x0, y0), (x1, y1) = pos[u], pos[v]
        arrows.append(dict(x=x1, y=y1, ax=x0, ay=y0, xref="x", yref="y", axref="x", ayref="y", text="", showarrow=True,
                           arrowhead=2, arrowsize=1, arrowwidth=2.2 if worst["risk_level"] == "высокий" else 1,
                           arrowcolor=COLORS[worst["risk_level"]], standoff=11, startstandoff=9,
                           opacity=1 if worst["risk_level"] != "низкий" else .45))
        hx.append(x0 * .4 + x1 * .6)
        hy.append(y0 * .4 + y1 * .6)
        lines = [f"{k}: {money(e['amount'])}, {e['timestamp']:%d.%m %H:%M}, риск {e['risk_score']:g}" for k, e in items]
        ht.append(f"<b>{u} → {v}</b><br>" + "<br>".join(lines[:8]) + (f"<br>и ещё {len(lines) - 8}" if len(lines) > 8 else ""))
    fig.add_scatter(x=hx, y=hy, mode="markers", marker=dict(size=12, opacity=0), hovertext=ht, hoverinfo="text",
                    showlegend=False, name="переводы")
    for lv in ("низкий", "средний", "высокий"):
        nodes = [a for a, d in graph.nodes(data=True) if d["risk_level"] == lv]
        fig.add_scatter(
            x=[pos[a][0] for a in nodes], y=[pos[a][1] for a in nodes], mode="markers+text", name=f"{lv} риск",
            text=[a if lv != "низкий" or a == selected or len(graph) <= 40 else "" for a in nodes],
            textposition="top center", customdata=[[a] for a in nodes],
            hovertext=[f"<b>{a}</b><br>Риск счёта {graph.nodes[a]['risk_score']:g} ({lv})<br>"
                       f"На рисунке: входящих {graph.in_degree(a)}, исходящих {graph.out_degree(a)}" for a in nodes],
            hoverinfo="text", marker=dict(size=[24 if a == selected else 15 for a in nodes], color=COLORS[lv],
                                          line=dict(width=[3 if a == selected else 1 for a in nodes], color="#1B2733")))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    fig.update_layout(annotations=arrows, height=560, margin=dict(l=20, r=20, t=10, b=10),
                      legend=dict(orientation="h", y=0))
    return fig
