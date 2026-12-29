"""Командная строка: python -m trace_aml файл.csv [--out папка] [--compare] [--trace ID] [--operation ID] [--account ID [--before ID]] [--network ID [--before ID]] [--scenarios] [--scenario ID] [--set M03.duplicate_seconds=30]

Доказательства: python -m trace_aml файл.csv --evidence [папка] [--verify] [--evidence-id ID] [--make-current [run_…] --reason "…" [--replaces ds_…]]
Баллы ред. 9:   python -m trace_aml score файл.csv [--out папка] [--card ID [--slice moment]] [--check папка/run_…]
Дела:           python -m trace_aml case --help
                python -m trace_aml --evidence [папка] --evidence-id evd_… | --make-current run_… --reason "…" | --verify

Код выхода: 0 — файл принят, 1 — отклонён, 2 — ошибка запуска.
"""
from __future__ import annotations

import argparse
import json
import sys

from . import analyze_file
from .contracts import CONTRACTS, describe
from .flow_text import explain
from .m01_validation import summary
from .m09_flow import TITLES
from .profile_text import account, habit, operation
from .scenario_catalog import VERDICTS
from . import m10_scenarios, network_text, scenario_text, typology

MARK = {"ok": "хорошо", "attention": "есть замечания", "problem": "плохо", "allowed": "можно", "limited": "ограниченно", "impossible": "нельзя",
        "accepted": "принят", "accepted_with_warnings": "принят с предупреждениями", "rejected": "отклонён"}


def report(run) -> str:
    p = run.passport
    out = [f"Файл: {p['file']['name']}, строк {p['file']['rows']} — {MARK[p['status']]}", f"SHA-256: {p['file']['sha256']}", f"dataset_id: {p['file']['dataset_id']}   run_id: {run.run_id}"]
    issues = run.validation.issues + (run.quality.issues if run.quality else ())
    if issues: out += ["", "Замечания:"] + ["  " + s for s in summary(issues)]
    if run.accepted:
        r = p["results"]
        out += [f"Операций {r['transactions']}, счетов {r['accounts']}, период {r['period'][0]} — {r['period'][1]}", "", "Качество данных (на риск не влияет):"]
        out += [f"  {d.title}: {MARK[d.status]}. {d.explanation}" for d in run.quality.dimensions]
        out += ["", "Какие расчёты возможны:"] + [f"  {f.title}: {MARK[f.status]}" + (f" — {'; '.join(f.reasons)}" if f.reasons else "") + (f" [открыто: {', '.join(f.open_questions)}]" if f.open_questions else "") for f in run.quality.fitness]
    if run.accepted:
        s, v = run.operations.summary(), run.accounts.summary(); n = lambda d: f"нет — {d.get('none', 0)}, мало — {d.get('short', 0)}, достаточно — {d.get('usable', 0)}"
        out += ["", "Сравнение с собственной историей (описание, баллов не даёт):", f"  история у операций в момент совершения: {n(s['history'])}", f"  история расходов у счетов за весь файл: {n(v['history_out'])}", f"  сумму есть с чем сравнить у {s['available']['amount_z']} из {s['operations']} операций"]
        s = run.flow.summary()
        out += ["", f"Возможное движение денег: связей {s['links']}, из них вероятных {s['probable_links']}"] + [f"  {TITLES[k]}: {n}" for k, n in s["paths"].items()]
        if s["undetermined_pairs"]: out.append(f"  вход и выход в одно время, связь не определена: {s['undetermined_pairs']}")
        if s["truncated"]: out.append(f"  достигнут предел поиска, найдены не все пути: {s['truncated']}")
    if run.accepted: out += ["", network_text.listing(run.network)]
    if run.accepted:
        s = run.scenarios.summary()
        out += ["", f"Сценарии (гипотезы, баллов не дают): историй {s['stories']}, находок {s['findings']}"] + [f"  {VERDICTS[v][0]}: {n}" for v, n in s["by_verdict"].items()]
    for i in p["checks_outside_run"]: out += ["", f"Замечание дня запуска {i['code']}: {i['message']}"]
    return "\n".join(out)


def compared(c: dict) -> str:
    say = lambda v: "принимает" if v else "отклоняет"
    out = ["", "Сравнение с редакцией 9:", f"  прежний загрузчик {say(c['old_accepts'])} файл, новый {say(c['new_accepts'])}"]
    if c["scores_compared"]:
        out += [f"  сравнено баллов {c['scores_compared']}, различий {len(c['score_differences'])}", f"  сравнено счётчиков по счетам {c['facts_compared']}, различий {len(c['facts_differences'])}"]
        names = dict(not_needed="не нужна, связанных одновременных операций нет", complete="полная", partial="частичная")
        out.append(f"  проверка порядка одновременных операций: {names[c['order_check']]}; порядков проверено {c['orders_tried']}; баллов, зависящих от порядка: {len(c['undecided_by_order'])}")
        out += [f"    {u['transaction_id']} ({u['slice']}): от {u['lower']:.2f} до {u['upper']:.2f}, редакция 9 дала {u['old']:.2f}" for u in c["undecided_by_order"][:10]]
    return "\n".join(out)


def scenario(run, i: str) -> str:
    s = run.scenarios; card = lambda x: scenario_text.finding(x, tuple(s.by_id[k] for k in x.first_seen)) + "\n\n" + typology.balance_text(x)
    if i in s.by_id: return card(s.by_id[i])
    if story := next((x for x in s.stories.items if x.story_id == i), None): return ("\n\n" + "=" * 80 + "\n\n").join([scenario_text.story(story, s.by_id)] + [card(s.by_id[k]) for k in story.finding_ids])
    if i not in run.dataset.by_id: raise ValueError(f"«{i}» — не операция, не находка и не история этого файла")
    found = s.of(i); conf = {m["module_id"]: m["params"] for m in run.passport["modules"]}
    why = m10_scenarios.scan(run.dataset, run.run_id, run.operations, run.accounts, run.flow, conf["M10"], conf["M09"]).absence(i)
    return scenario_text.operation(i, found, {c: text for c, text in why.items() if c not in {x.code for x in found}})


def evidence(run, a) -> str:
    """Собрать, проверить и, если названа папка, сохранить доказательства запуска. Без файла работает только с готовой базой."""
    from pathlib import Path
    from .evidence_checks import REPLAY_LIMIT, Checker
    from .evidence_store import Store
    from .evidence_text import card, head, saved, steps, summary
    from . import journal
    from .identity import hash_json
    from .m12_evidence import VERSION as m12_version, Builder, rule_of
    content_hash_of = lambda s: hash_json(sorted(s.records))
    from dataclasses import replace
    out, folder = [], a.evidence
    if run:
        builder = Builder(run).main(); asked = [] if not a.evidence_id or a.evidence_id.startswith("evd_") else builder.request(a.evidence_id)
        raw = Path(a.file).read_bytes(); again = len(run.dataset.transactions) <= REPLAY_LIMIT or a.verify
        replay = Builder(analyze_file(a.file, settings(a.set))) if again else None; known = {}
        store = Store(folder) if folder else None
        try:
            if store: known = {r for r, in store.all("select run_id from run")}
            checker = Checker(builder, replay, raw, known); s = builder.set(); verdicts = {i: checker.verify(e) for i, e in s.records.items()}
            out.append(summary(s, verdicts))
            if not again: out.append(f"  операций больше {REPLAY_LIMIT}: повтор запуска не выполнялся, для него укажите --verify")
            if store:
                good = {i for i, v in verdicts.items() if v["status"] == "verified"}; out.append(saved(store.save(s, verdicts, {s.records[i].content_hash for i in good})))
                journal.append(store.path.with_name("journal.jsonl"), "evidence_saved", run.run_id, m12_version, content_hash_of(s), f"доказательств {len(s.records)}")
                if a.verify: out += [f"  нарушение: {x}" for x in store.problems()] or ["  база цела: записи, строки, ссылки и история сходятся"]
                if a.make_current is not None: out.append(_current(store, a, a.make_current or run.run_id))
            if a.evidence_id:
                select = lambda x: builder.rows.select(rule_of(x)); full = replace(s, records={i: replace(e, verification=verdicts[i]) for i, e in s.records.items()})
                if not a.evidence_id.startswith("evd_"): out += ["", f"Записи по «{a.evidence_id}»:"] + [f"  {head(full.records[e.evidence_id])}\n    {e.statement}" for e in asked]
                elif a.evidence_id in full.records and not store: out += ["", card(a.evidence_id, full, select)]
                elif store: out += ["", _stored(store, a.evidence_id, card)]
                else: raise ValueError(f"записи «{a.evidence_id}» нет в этом запуске; для прежних запусков укажите --evidence папка")
        finally:
            if store: store.close()
        return "\n".join(out)
    with Store(folder, create=False) as store:
        if a.verify: out += [f"нарушение: {x}" for x in store.problems()] or ["База цела: записи, строки, ссылки и история сходятся. Сами расчёты без CSV-файла не повторялись."]
        if a.make_current is not None: out.append(_current(store, a, a.make_current))
        if a.evidence_id: out.append(_stored(store, a.evidence_id, card))
        if not out: out = ["Текущие запуски:"] + [f"  {h['set_at']}  набор {h['dataset_id']}, запуск {h['run_id']}: {h['reason']}" for h in store.history()]
    return "\n".join(out)


def _stored(store, i: str, card) -> str:
    if (e := store.get(i)) is None: raise ValueError(f"записи «{i}» в базе нет")
    return card(i, store.near(i), None, store.versions(e.claim_key), store.events(i))


def _current(store, a, run_id: str) -> str:
    from .evidence_text import steps
    x = store.make_current(run_id, a.reason or "", a.replaces)
    return "\n".join([f"Текущий запуск: {run_id}"] + [f"  {t}" for t in steps(x["steps"])]) if x["changed"] else f"Запуск {run_id} уже текущий, ничего не изменено"


def settings(pairs: list[str]) -> dict:
    out: dict = {}
    for pair in pairs:
        name, _, value = pair.partition("="); module, _, key = name.partition(".")
        if not (module and key and value): raise ValueError(f"настройка «{pair}» записана неверно, образец: M03.duplicate_seconds=30")
        out.setdefault(module, {})[key] = json.loads(value)
    return out


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"): stream.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["case"]:
        from .case_cli import main as cases
        return cases(argv[1:])
    if argv[:1] == ["score"]:
        from .score_cli import main as scores
        return scores(argv[1:])
    parser = argparse.ArgumentParser(prog="python -m trace_aml", description="Проверка, нормализация и оценка качества данных TRACE.")
    parser.add_argument("file", nargs="?", help="CSV с операциями")
    parser.add_argument("--out", help="папка для результата, паспорта и журнала")
    parser.add_argument("--compare", action="store_true", help="сравнить с редакцией 9")
    parser.add_argument("--trace", metavar="ID", help="показать возможные пути денег для операции; «all» — для всех")
    parser.add_argument("--operation", metavar="ID", help="сравнить операцию с прошлой историей счёта")
    parser.add_argument("--account", metavar="ID", help="показать облик счёта")
    parser.add_argument("--network", metavar="ID", help="связи, роли, круги и группы схем счёта")
    parser.add_argument("--before", metavar="ID", help="вместе с --account или --network: облик или сеть на момент этой операции, без более поздних")
    parser.add_argument("--scenarios", action="store_true", help="список найденных сценариев по историям")
    parser.add_argument("--scenario", metavar="ID", help="карточка находки (scn_…), истории (sty_…) или сценарии операции")
    parser.add_argument("--set", action="append", default=[], metavar="M03.имя=значение", help="изменить настройку модуля")
    parser.add_argument("--typologies", action="store_true", help="каталог типологий: условия, исключения, окна, пределы; файл не нужен")
    parser.add_argument("--contracts", action="store_true", help="показать описание контрактов в JSON")
    parser.add_argument("--evidence", nargs="?", const="evidence", metavar="папка", help="собрать доказательства и сохранить их в базу (по умолчанию папка evidence)")
    parser.add_argument("--evidence-id", metavar="ID", help="карточка доказательства evd_… или записи по операции, счёту, находке, связи, пути")
    parser.add_argument("--verify", action="store_true", help="повторить расчёт при любом размере файла и проверить базу")
    parser.add_argument("--make-current", nargs="?", const="", metavar="run_…", help="сделать запуск текущим; нужна --reason")
    parser.add_argument("--replaces", metavar="ds_…", help="вместе с --make-current: набор, который заменяется")
    parser.add_argument("--reason", help="причина смены текущего запуска")
    a = parser.parse_args(argv)
    if a.typologies: print(typology.catalog()); return 0
    if a.contracts:
        print(json.dumps([describe(c) for c in CONTRACTS], ensure_ascii=False, indent=1)); return 0
    if a.make_current is not None and not a.evidence: parser.error("--make-current используется вместе с --evidence")
    if a.make_current is None and (a.replaces or a.reason): parser.error("--replaces и --reason используются вместе с --make-current")
    if a.verify and not a.evidence and not a.evidence_id: parser.error("--verify используется вместе с --evidence или --evidence-id")
    if not a.file and a.evidence and a.make_current != "":
        try: print(evidence(None, a)); return 0
        except (OSError, ValueError, RuntimeError) as e: print(f"Не удалось выполнить: {e}", file=sys.stderr); return 2
    if not a.file: parser.error("укажите CSV-файл")
    if a.before and not (a.account or a.network): parser.error("--before используется вместе с --account или --network")
    try:
        run = analyze_file(a.file, settings(a.set))
        print(report(run))
        if a.trace and run.accepted:
            if a.trace != "all" and a.trace not in run.dataset.by_id: raise ValueError(f"операции «{a.trace}» нет в файле")
            paths = run.flow.paths if a.trace == "all" else run.flow.of(a.trace)
            print("\n" + ("\n\n" + "=" * 80 + "\n\n").join(explain(run.flow, x.path_id) + "\n\n" + habit(run.habits[x.path_id], run.operations) for x in paths) if paths else f"\nДля операции {a.trace} возможных путей не найдено.")
        if run.accepted:
            for i in (a.operation, a.before):
                if i and i not in run.dataset.by_id: raise ValueError(f"операции «{i}» нет в файле")
            if a.operation: print("\n" + operation(run.operations, a.operation, run.behavior))
            if a.account and a.account not in run.accounts.profiles: raise ValueError(f"счёта «{a.account}» нет в файле")
            if a.account: print("\n" + account(run.accounts.before(a.before, a.account) if a.before else run.accounts.profiles[a.account], None if a.before else run.behavior))
        if run.accepted and a.network:
            net = run.network.before(a.before) if a.before else run.network
            if a.network not in net.dataset.accounts: raise ValueError(f"счёта «{a.network}» нет среди операций этого среза")
            print("\n" + network_text.account(net, a.network))
        if run.accepted and a.scenarios: print("\n" + scenario_text.listing(run.scenarios.stories, run.scenarios.by_id))
        if run.accepted and a.scenario: print("\n" + scenario(run, a.scenario))
        if run.accepted and (a.evidence or a.evidence_id): print("\n" + evidence(run, a))
        if a.compare:
            from pathlib import Path
            from .compat_v9 import compare
            print(compared(compare(Path(a.file).read_bytes(), run)))
        if a.out: print(f"\nСохранено: {run.save(a.out)}")
    except (OSError, ValueError, RuntimeError) as e:
        reason = f"файл не читается: {e.strerror}" if isinstance(e, OSError) else str(e)
        print(f"Не удалось выполнить: {reason}", file=sys.stderr); return 2
    return 0 if run.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
