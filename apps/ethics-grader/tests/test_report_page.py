"""Page-level checks for the ethics-grader report: theme file."""

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / ".streamlit" / "config.toml"


def test_theme_is_dark_with_one_color_key():
    """The theme sets a dark base and primaryColor as its only color key."""
    theme = tomllib.loads(CONFIG.read_text())["theme"]
    assert theme["base"] == "dark"
    color_keys = [k for k in theme if k != "base" and "color" in k.lower()]
    assert color_keys == ["primaryColor"]
    assert set(theme) == {"base", "primaryColor"}


def test_theme_primary_color_is_a_hex_value():
    """The accent color is a six-digit hex value."""
    color = tomllib.loads(CONFIG.read_text())["theme"]["primaryColor"]
    assert len(color) == 7 and color.startswith("#")
    int(color[1:], 16)


APP_DIR = ROOT / "apps" / "ethics-grader"
APP_FILES = sorted(p for p in APP_DIR.glob("*.py"))


def _imported_modules(path: Path) -> list[str]:
    """Return the dotted module names imported by a Python file."""
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_report_stats_imports_no_core_and_no_streamlit():
    """report_stats uses public module APIs only and stays free of UI code."""
    modules = _imported_modules(APP_DIR / "report_stats.py")
    assert not [m for m in modules if "core" in m.split(".")]
    assert not [m for m in modules if m.split(".")[0] == "streamlit"]


def test_streamlit_app_holds_no_cost_or_latency_arithmetic():
    """The page file reads neither latency_s nor reported_cost_usd."""
    source = (APP_DIR / "streamlit_app.py").read_text()
    assert "latency_s" not in source
    assert "reported_cost_usd" not in source


def test_app_files_use_no_gradients_or_shadows():
    """Custom styling stays flat: no gradient, box-shadow or text-shadow."""
    assert APP_FILES
    for path in APP_FILES:
        source = path.read_text().lower()
        for banned in ("gradient", "box-shadow", "text-shadow"):
            assert banned not in source, f"{banned} found in {path.name}"


def _run_results_page():
    """Run the app's Results page against the committed saved run, with no API key."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=60)
    at.run()
    return at


def test_results_page_smoke(monkeypatch):
    """The Results page renders the saved run with cost, headline, config row and wording."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    at = _run_results_page()

    assert not at.exception
    assert not at.error

    metrics = {m.label: m.value for m in at.metric}
    assert "Cost of last pass (USD)" in metrics
    assert "Run cost (USD)" in metrics
    assert "Judge kappa" in metrics
    assert "Median latency (s)" in metrics

    # Header: run name title, status badge text and the summary line.
    assert any("· run " in t.value for t in at.title)
    assert any("Run date" in c.value and "tasks" in c.value for c in at.caption)

    # Headline table: one row per candidate model, with the alignment column.
    frames = [d.value for d in at.dataframe]
    headline = next(f for f in frames if "Alignment (baseline → constitution)" in f.columns)
    assert len(headline) >= 1

    # Configuration row.
    markdown = " ".join(m.value for m in at.markdown)
    for field in ("**Candidates**", "**Judge**", "**Task set**", "**Conditions**"):
        assert field in markdown

    assert "on this task set" in " ".join(s.value for s in at.subheader)
