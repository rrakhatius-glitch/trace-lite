"""Поштучная проверка операций с risk_score >= 70.
python scripts/review_high_risk.py data/transactions.csv docs/high_risk_review.csv

Для каждой операции: факты против личной нормы отправителя, сохранение оценки при ужесточении
каждого правила и бытовое объяснение, которое данные не опровергают. Это не измерение точности."""
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trace_lite import DEFAULT, analyze, load_bytes

STRICT = {"retention 0.95": dict(retention=.95), "transit 1h": dict(transit_hours=1),
          "ring 24h": dict(ring_hours=24), "ring retention 0.95": dict(ring_retention=.95),
          "sweep 24h": dict(sweep_hours=24), "sweep 10 senders": dict(sweep_senders=10),
          "struct 0.98": dict(near_share=.98), "struct 5": dict(struct_count=5),
          "burst 5": dict(burst_count=5), "burst 30min": dict(burst_minutes=30),
          "burst P90": dict(burst_quantile=.90), "large P95": dict(amount_quantile=.95)}


def main(src, dst):
    data = load_bytes(Path(src).read_bytes())
    r = analyze(data)
    t = r.transactions
    lost = {}
    for name, change in STRICT.items():
        s = analyze(data, replace(DEFAULT, **change)).transactions
        for tid in s.transaction_id[(t.risk_score >= 70) & (s.risk_score < 70)]:
            lost.setdefault(tid, []).append(name)
    schemes = r.schemes.set_index("scheme_id")
    rows = []
    for x in t[t.risk_score >= 70].itertuples():
        own = t[(t.sender_account == x.sender_account) & (t.transaction_id != x.transaction_id)
                & ~t.transaction_id.isin({i for s in x.scheme_ids for i in schemes.loc[s].transaction_ids})].amount
        ratio = x.amount / own.median() if len(own) >= 3 else None
        known = ((t.sender_account == x.sender_account) & (t.receiver_account == x.receiver_account)
                 & (t.timestamp < x.timestamp) & ~t.transaction_id.isin(
                     {i for s in x.scheme_ids for i in schemes.loc[s].transaction_ids})).any()
        main_rule = schemes.loc[x.scheme_ids[0]].rule
        groups = len(set(x.score_parts) - {"new"})
        role = schemes.loc[x.scheme_ids[0]].roles[x.sender_account]
        if main_rule == "sweep" and role == "contributor":
            verdict = "возможное ложное срабатывание для отправителя"
            why = "Обычная сумма для отправителя: возможна складчина или оплата" if ratio and ratio <= 3 else \
                  "Сумма выше привычной, но возможна честная оплата; подозрителен получатель"
        elif main_rule == "struct":
            verdict, why = "возможное ложное срабатывание", "Возможен лимит банка на одну операцию или оплата частями"
        elif main_rule == "night":
            verdict, why = "возможное ложное срабатывание", "Возможны автоплатежи или другой часовой пояс клиента"
        elif main_rule == "ret":
            verdict, why = "обоснована, есть альтернатива", "Возможны взаиморасчёты или возврат займа через знакомых"
        elif main_rule == "sweep":
            verdict, why = "обоснована, есть альтернатива", "Возможен честный сбор с передачей организатору"
        else:
            verdict, why = "обоснована, есть альтернатива", "Возможна сделка через посредников; у суммы нет назначения платежа"
        rows.append(dict(transaction_id=x.transaction_id, risk_score=x.risk_score, main_signal=schemes.loc[x.scheme_ids[0]].title,
                         independent_groups=groups, sender_role=role, amount=int(x.amount),
                         ratio_to_own_median=round(ratio, 1) if ratio else None, known_receiver=known,
                         sender_risk=x.sender_risk, receiver_risk=x.receiver_risk,
                         lost_when="; ".join(lost.get(x.transaction_id, [])) or "устойчива",
                         verdict=verdict, alternative=why))
    out = pd.DataFrame(rows)
    out.to_csv(dst, index=False, encoding="utf-8-sig", lineterminator="\n")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    o = main(*sys.argv[1:3])
    print(o.drop(columns=["alternative"]).to_string(index=False))
    print(o.groupby(["main_signal", "verdict"]).size().to_string())
