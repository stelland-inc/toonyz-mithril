"""Scaffold smoke tests — no episode data required."""
from pathlib import Path
import subprocess
import sys


def test_cli_help_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "eval", "--help"],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
    )
    assert result.returncode == 0
    assert "schema" in result.stdout


def test_schema_subcommand_empty_dir_exits_zero(tmp_path: Path) -> None:
    """Empty dataset dir is not a CI failure — dataset not yet populated."""
    result = subprocess.run(
        [sys.executable, "-m", "eval", "schema",
         "--dataset-dir", str(tmp_path),
         "--results-dir", str(tmp_path / "results")],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
    )
    assert result.returncode == 0
    assert "No scene batch JSON files found" in result.stdout


def test_schema_valid_episodes() -> None:
    """Every episode in data/episodes must validate against the real SceneBatch schema."""
    import json
    from pathlib import Path
    from eval.gates.gate0.schema import SceneBatch

    episodes_dir = Path(__file__).parent.parent / "data" / "episodes"
    files = sorted(episodes_dir.glob("*.json"))
    assert files, "Expected at least one scene batch file in data/episodes"
    for f in files:
        raw = json.loads(f.read_text(encoding="utf-8-sig"))  # handle BOM if present
        SceneBatch.model_validate(raw)
