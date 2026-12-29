"""Выборки из общего графа. Новых связей модуль не создаёт."""
import networkx as nx


def neighbours(result, account, depth=1):
    """Счёт -> расстояние в шагах без учёта направления (1 или 2)."""
    if depth not in (1, 2):
        raise ValueError("Глубина должна быть 1 или 2")
    if account not in result.graph:
        raise KeyError(account)
    return dict(nx.single_source_shortest_path_length(result.graph.to_undirected(as_view=True), account, cutoff=depth))


def ego(result, account, depth=1, risky_only=False):
    """Окрестность счёта. risky_only оставляет на 2-м шаге только средний и высокий риск."""
    dist = neighbours(result, account, depth)
    if risky_only:
        dist = {a: k for a, k in dist.items() if k < 2 or result.graph.nodes[a]["risk_level"] != "низкий"}
    return result.graph.subgraph(dist), dist


def scheme_graph(result, scheme_id):
    """Только операции выбранной схемы."""
    s = result.schemes.set_index("scheme_id").loc[scheme_id]
    ids = set(s.transaction_ids)
    return result.graph.edge_subgraph([(u, v, k) for u, v, k in result.graph.edges(keys=True) if k in ids])


def route(result, transaction_ids):
    """Счета маршрута по порядку."""
    t = result.transactions.set_index("transaction_id").loc[list(transaction_ids)]
    return [t.sender_account.iloc[0], *t.receiver_account]
