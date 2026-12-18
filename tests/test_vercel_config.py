import json
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_vercel_uses_file_based_api_functions():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    vercel_tool = pyproject.get("tool", {}).get("vercel", {})
    assert "entrypoint" not in vercel_tool

    vercel = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    functions = vercel["functions"]
    assert "api/live.py" in functions
    assert "api/v2/forecast.py" in functions
    assert vercel["git"]["deploymentEnabled"]["gh-pages"] is False
