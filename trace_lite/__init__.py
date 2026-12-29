"""TRACE Lite: единый аналитический движок."""
from .config import DEFAULT, Config
from .engine import AnalysisResult, analyze, analyze_bytes, analyze_file
from .io import DataError, load_bytes

__version__ = "0.5.0"
__all__ = ["DEFAULT", "Config", "AnalysisResult", "analyze", "analyze_bytes", "analyze_file", "DataError", "load_bytes"]
