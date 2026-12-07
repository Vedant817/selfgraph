import re
from pathlib import Path

from selfgraph.mcp import server as srv

ROOT = Path(__file__).resolve().parents[1]
DOC_GLOBS = ("*.md", "docs/*.md", "examples/*.md", "skill/**/*.md", "typescript/*.md")
COUNT_CLAIM = re.compile(r"\b\d+ (?:\[?MCP\]?(?:\([^)]*\))? )?tools\b|\btool count\b|\b\d+ of the \d+\b", re.IGNORECASE)
STATED_COUNTS = re.compile(r"Both servers register the same (\d+) tools\. Read-only mode serves (\d+) of them\.")


def read(path):
    """Read a repository file as text. @param path (str): path from the root. @return (str): the text."""
    return (ROOT / path).read_text(encoding="utf-8")


def tools_table(doc):
    """List the tool names in the first column of the MCP docs tool table.

    @param doc (str): the text of docs/mcp.md.
    @return (list[str]): every backticked name in the first column, in table order.
    """
    section = doc.split("\n## Tools\n", 1)[1].split("\n#", 1)[0]
    rows = [line.split("|")[1] for line in section.splitlines() if line.startswith("| `")]
    return [name for cell in rows for name in re.findall(r"`([^`]+)`", cell)]


def test_mcp_docs_state_the_registered_tool_counts():
    stated = STATED_COUNTS.search(read("docs/mcp.md"))
    assert stated is not None
    assert (int(stated.group(1)), int(stated.group(2))) == (len(srv.TOOLS), len(srv._served_tools(True)))


def test_docs_state_tool_counts_only_in_the_mcp_tools_section():
    claims = [
        f"{path.relative_to(ROOT)}: {match.group(0)}"
        for pattern in DOC_GLOBS
        for path in sorted(ROOT.glob(pattern))
        for match in COUNT_CLAIM.finditer(STATED_COUNTS.sub("", path.read_text(encoding="utf-8")))
    ]
    assert claims == []


def test_mcp_docs_tool_table_matches_the_registered_tools():
    table = tools_table(read("docs/mcp.md"))
    assert sorted(table) == sorted(fn.__name__ for fn in srv.TOOLS)


def test_mcp_docs_name_every_registered_tool():
    doc = read("docs/mcp.md")
    assert [fn.__name__ for fn in srv.TOOLS if f"`{fn.__name__}`" not in doc] == []


def test_examples_readme_lists_every_example():
    readme = read("examples/README.md")
    files = [*(ROOT / "examples").glob("*.py"), *(ROOT / "typescript" / "examples").glob("*.mjs")]
    assert files
    assert sorted(f.name for f in files if f"`{f.name}`" not in readme) == []
