import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_python")

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "benchmarks" / "code" / "resolve_accuracy.py"
BASIC = REPO / "tests" / "fixtures" / "code-resolve" / "py" / "basic"
ANSWERS = [
    ("main.py", 7, "helper()", ("a.py", 1, "helper")),
    ("main.py", 7, "w.run()", ("a.py", 6, "run")),
    ("main.py", 7, "util.tweak()", None),
    ("main.py", 11, "store.render()", ("a.py", 6, "run")),
    ("main.py", 19, "service.save()", ("b/util.py", 6, "save")),
]


def _at(path: str, line: int, text: str) -> tuple[int, int]:
    """Find where a text first starts on a line of a fixture file.

    @param path (str): the file, relative to the fixture root.
    @param line (int): the 1-based line.
    @param text (str): the text to find.
    @return (tuple[int, int]): the line and the 1-based column.
    """
    return line, (BASIC / path).read_text("utf-8").split("\n")[line - 1].index(text) + 1


def test_resolve_accuracy_scores_the_resolver_against_a_reference_file(tmp_path):
    rows = []
    for path, line, call, target in ANSWERS:
        _, column = _at(path, line, call)
        row = {"file": path, "line": line, "column": column, "end_line": line, "end_column": column + len(call)}
        if target is None:
            row["target_file"] = None
        else:
            target_line, target_column = _at(*target)
            row.update(
                target_file=target[0], target_line=target_line, target_column=target_column, target_name=target[2]
            )
        rows.append(row)
    reference = tmp_path / "reference.json"
    reference.write_text(json.dumps(rows), "utf-8")
    out = tmp_path / "figures.json"

    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(BASIC), "--reference", str(reference), "--json", str(out)],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    figures = json.loads(out.read_text("utf-8"))
    assert figures == json.loads(done.stdout)
    assert {key: figures[key] for key in ("calls", "files", "reference_resolved", "selfgraph_resolved")} == {
        "calls": 5,
        "files": 3,
        "reference_resolved": 4,
        "selfgraph_resolved": 4,
    }
    assert (figures["agree"], figures["disagree"], figures["unverified"]) == (2, 1, 1)
    assert (figures["precision"], figures["precision_strict"], figures["recall"]) == (66.7, 50.0, 50.0)
    assert (figures["edge_precision"], figures["edge_recall"], figures["honest_rate"]) == (50.0, 50.0, 80.0)
    examples = [json.loads(line) for line in done.stderr.splitlines()]
    assert examples == [
        {"call": "main.py:7", "callee": "util.tweak", "ours": "function:b/util.py:tweak", "reference": None},
        {
            "call": "main.py:11",
            "callee": "store.render",
            "ours": "method:a.py:widget.render",
            "reference": "method:a.py:widget.run",
        },
        {"call": "main.py:19", "callee": "service.save", "ours": None, "reference": "method:b/util.py:repo.save"},
    ]
