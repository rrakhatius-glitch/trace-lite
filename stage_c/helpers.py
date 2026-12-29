"""Построение синтетических наборов."""
from datetime import datetime, timedelta
K = 1000


def rows(ops, start="2026-11-16 09:00", ages=None):
    b = datetime.fromisoformat(start)
    return [dict(transaction_id=o[4] if len(o) > 4 else f"X{i:02d}", timestamp=str(b + timedelta(minutes=o[0])), sender_account=o[1], receiver_account=o[2],
                 amount=str(o[3]), channel="card", city="X", sender_account_age_days=str((ages or {}).get(o[1], 500))) for i, o in enumerate(ops)]


hist = lambda acc, v, n=3: [(-20 * 1440 + 1440 * i, acc, f"H{acc}{i}", v, f"h{acc}{i}") for i in range(n)]
