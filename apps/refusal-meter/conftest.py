"""Puts this app's folder on sys.path so tests import its helper modules, as Streamlit does."""

import sys
from pathlib import Path

APP_FOLDER = str(Path(__file__).resolve().parent)
if APP_FOLDER not in sys.path:
    sys.path.insert(0, APP_FOLDER)
