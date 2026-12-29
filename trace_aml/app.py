"""Экран для показа: streamlit run trace_aml/app.py. Первая страница — прежний app_v9.py без изменений, вторая — «Расследование»."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:] = [str(ROOT)] + [p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent and p != str(ROOT)]

import streamlit as st  # noqa: E402

st.set_page_config(page_title="TRACE Lite", layout="wide")
st.navigation([st.Page(ROOT / "app_v9.py", title="Баллы редакции 9", url_path="scores", default=True), st.Page(ROOT / "trace_aml" / "page_stories.py", title="Расследование", url_path="stories")]).run()
