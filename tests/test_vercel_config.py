import json
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_vercel_uses_unified_entrypoint_for_both_api_paths():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["vercel"]["entrypoint"] == "app:application"

    vercel = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    functions = vercel["functions"]
    assert "app.py" in functions
    assert "api/live.py" not in functions
    assert "api/v2/forecast.py" not in functions
    assert vercel["git"]["deploymentEnabled"]["gh-pages"] is False
