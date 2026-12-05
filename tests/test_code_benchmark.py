import json
import re
import shutil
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


def test_corpus_pins_each_repository_to_a_full_commit():
    from selfgraph.code._languages import LANGUAGES

    repos = json.loads((SCRIPT.parent / "corpus.json").read_text("utf-8"))["repos"]

    assert len({repo["name"] for repo in repos}) == len(repos) >= 2
    for repo in repos:
        assert re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", repo["url"]), repo
        assert re.fullmatch(r"[0-9a-f]{40}", repo["commit"]), repo
        assert repo["reference"] in ("jedi", "checker"), repo
        assert repo["languages"] and set(repo["languages"]) <= set(LANGUAGES), repo
        assert not repo["root"].startswith("/") and ".." not in repo["root"].split("/"), repo


def test_run_corpus_clones_a_pinned_repository_and_scores_it(tmp_path):
    pytest.importorskip("jedi")
    origin = tmp_path / "origin"
    shutil.copytree(BASIC, origin)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "fixture"]):
        subprocess.run([*git, *args], cwd=origin, check=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=origin, check=True, capture_output=True, text=True)
    sha = commit.stdout.strip()
    for args in (["rm", "-q", "a.py"], ["commit", "-q", "-m", "later"]):
        subprocess.run([*git, *args], cwd=origin, check=True)
    entry = {"name": "basic", "url": str(origin), "commit": sha, "root": ".", "languages": ["python"]}
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({"repos": [{**entry, "reference": "jedi"}]}), "utf-8")
    out = tmp_path / "results.json"

    done = subprocess.run(
        [sys.executable, str(SCRIPT.parent / "run_corpus.py"), "--corpus", str(corpus)]
        + ["--cache", str(tmp_path / "cache"), "--json", str(out), "--only", "basic"],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    lines = done.stdout.strip().splitlines()
    assert lines[0].startswith("| Root | Reference | Files | Reference resolved | Precision |")
    assert len(lines) == 3 and lines[2].startswith(f"| [basic]({origin}) at `{sha[:7]}` | Jedi | 3 |")
    results = json.loads(out.read_text("utf-8"))
    assert set(results) == {"date", "selfgraph_commit", "jedi", "typescript", "results"}
    [row] = results["results"]
    assert (row["name"], row["commit"], row["files"]) == ("basic", sha, 3)
    assert row["calls"] > 0 and row["reference_resolved"] > 0 and row["selfgraph_resolved"] > 0
