"""Страница «Расследование». Файл выбирается здесь же: страница баллов (app_v9.py) закрыта для изменений и свой файл не передаёт."""
from pathlib import Path

import streamlit as st

from trace_aml import safe_text, screen_stories

DEMO = Path(__file__).resolve().parent.parent / "data" / "transactions.csv"

with st.sidebar:
    up = st.file_uploader("CSV с операциями для расследования", type=["csv"], key="stories_upload"); st.caption("Если файл не выбран, открыт официальный демо-набор. Файл страницы баллов сюда не передаётся: выберите его ещё раз.")
    st.caption("Решение принимает аналитик.")
raw, name = (up.getvalue(), up.name) if up else (DEMO.read_bytes(), DEMO.name)
st.caption("Файл: " + safe_text.markdown(name)); screen_stories.show(raw, name)
