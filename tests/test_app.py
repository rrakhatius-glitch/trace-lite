"""Сценарии пользователя: экран сверяется с тем же движком."""
import pytest
from streamlit.testing.v1 import AppTest

from conftest import OFFICIAL, ROOT, background, to_bytes
from trace_lite.explain import money


@pytest.fixture
def app():
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception
    return at


def open_page(at, name):
    at.sidebar.radio(key="page").set_value(name).run()
    assert not at.exception
    return at


def test_overview_numbers(app, official):
    m = {x.label: x.value for x in app.metric}
    assert m["Операций"] == "1000" and m["Счетов"] == "205" and m["Общая сумма"] == money(52_570_190)
    assert m["Высокий риск (70–100)"] == "91" and m["Средний риск (40–69)"] == "9"


def test_table_equals_engine(app, official):
    open_page(app, "Операции")
    app.radio(key="f_order").set_value("Как в файле").run()
    shown = app.dataframe[0].value
    assert shown.transaction_id.tolist() == official.transactions.transaction_id.tolist()
    assert shown.risk_score.tolist() == official.transactions.risk_score.tolist()
    app.multiselect(key="f_level").set_value(["высокий"]).run()
    assert len(app.dataframe[0].value) == 91


def test_transaction_card_and_navigation(app, official):
    app.session_state["tx"] = "T000381"
    open_page(app, "Операции")
    text = " ".join(x.value for x in [*app.markdown, *app.info, *app.subheader])
    assert "замыкает кольцо" in text and "Вклад признака" in text and "94.6" in text
    app.button(key="to_scheme").click().run()
    assert app.session_state["page"] == "Сеть" and any("ACC0071 → ACC0144 → ACC0066 → ACC0071" in x.value for x in app.markdown)
    app.session_state["tx"] = "T000274"
    open_page(app, "Операции")
    assert any("пострадавшим" in x.value for x in app.info)
    app.button(key="to_receiver").click().run()
    assert app.session_state["page"] == "Счета" and "ACC0126" in app.subheader[0].value


def test_network_depth(app):
    app.session_state["acc"] = "ACC0188"
    open_page(app, "Сеть")
    assert any("18 из 18" in x.value for x in app.caption)
    app.radio(key="depth").set_value(2).run()
    app.checkbox(key="show_all").check().run()
    assert not app.exception and any("126 из 126" in x.value for x in app.caption)


def test_every_scheme_opens(app, official):
    s = official.schemes
    for sid in s[~s.rule.isin(["amount", "rare"])].scheme_id:
        app.session_state["scheme"] = sid
        open_page(app, "Сеть")


def test_upload_replaces_and_bad_file_shows_no_result(app):
    app.file_uploader(key="upload").set_value(("other.csv", to_bytes(background()), "text/csv")).run()
    assert not app.exception and {x.label: x.value for x in app.metric}["Операций"] == "400"
    app.file_uploader(key="upload").set_value(("bad.csv", b"a,b\n1,2\n", "text/csv")).run()
    assert not app.exception and "не принят" in app.error[0].value and not app.metric


def test_largest_graph_draws_fast(official):
    import time
    from trace_lite import network, view
    acc = max(official.graph, key=lambda x: len(network.neighbours(official, x, 2)))
    g, dist = network.ego(official, acc, 2)
    t = time.perf_counter()
    fig = view.figure(g, view.rings_layout(dist), acc)
    assert time.perf_counter() - t < 3
    assert len(fig.layout.annotations) == len({(u, v) for u, v in g.edges()})


def test_queue_lists_each_scheme_once(app, official):
    s = official.schemes
    ids = [tuple(sorted(s.set_index("scheme_id").transaction_ids[b.key[5:]])) for b in app.button if (b.key or "").startswith("open_S")]
    assert len(ids) == len(set(ids)) == 16
