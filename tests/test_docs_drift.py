import re
from pathlib import Path

from selfgraph.mcp import server as srv

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    """Read a repository file as text. @param path (str): path from the root. @return (str): the text."""
    return (ROOT / path).read_text(encoding="utf-8")


def test_mcp_docs_state_the_registered_tool_count():
    stated = re.search(r"Both servers register the same (\d+) tools\.", read("docs/mcp.md"))
    assert stated is not None
    assert int(stated.group(1)) == len(srv.TOOLS)


def test_mcp_docs_name_every_registered_tool():
    doc = read("docs/mcp.md")
    assert [fn.__name__ for fn in srv.TOOLS if f"`{fn.__name__}`" not in doc] == []


def test_examples_readme_lists_every_example():
    readme = read("examples/README.md")
    files = [*(ROOT / "examples").glob("*.py"), *(ROOT / "typescript" / "examples").glob("*.mjs")]
    assert files
    assert sorted(f.name for f in files if f"`{f.name}`" not in readme) == []
