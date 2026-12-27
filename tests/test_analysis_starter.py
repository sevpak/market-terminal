import ast
import sqlite3
from pathlib import Path

import db
import pandas as pd


def _get_table_from_db():
    """Load just the starter's helper; importing the notebook-like script runs it."""
    source = Path(__file__).parents[1].joinpath("analysis", "analysis_starter.py").read_text()
    tree = ast.parse(source)
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "get_table_from_db")
    namespace = {"db": db, "pd": pd, "sqlite3": sqlite3}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "analysis_starter.py", "exec"), namespace)
    return namespace["get_table_from_db"]


def test_get_table_from_db_returns_empty_frame_for_missing_table(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "analysis.db"))

    result = _get_table_from_db()("gem_prices")

    assert result.empty
