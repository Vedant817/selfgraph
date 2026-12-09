import re
from pathlib import Path

from selfgraph.mcp import server as srv
from selfgraph.runtime import GraphSettings, _pinned_namespace

ROOT = Path(__file__).resolve().parents[1]
DOC_GLOBS = ("*.md", "docs/*.md", "examples/*.md", "skill/**/*.md", "typescript/*.md")
COUNT_CLAIM = re.compile(r"\b\d+ (?:\[?MCP\]?(?:\([^)]*\))? )?tools\b|\btool count\b|\b\d+ of the \d+\b", re.IGNORECASE)
STATED_COUNTS = re.compile(
    r"Both servers register the same (\d+) tools with `--tools all`\. Read-only mode serves (\d+) of them\."
)


def read(path):
    """Read a repository file as text. @param path (str): path from the root. @return (str): the text."""
    return (ROOT / path).read_text(encoding="utf-8")


def tools_section(doc):
    """Cut the "Tools" section out of the MCP docs.

    @param doc (str): the text of docs/mcp.md.
    @return (str): the section text, up to the next heading.
    """
    return doc.split("\n## Tools\n", 1)[1].split("\n#", 1)[0]


def tools_table(doc):
    """List the tool names in the first column of the MCP docs tool table.

    @param doc (str): the text of docs/mcp.md.
    @return (list[str]): every backticked name in the first column, in table order.
    """
    rows = [line.split("|")[1] for line in tools_section(doc).splitlines() if line.startswith("| `")]
    return [name for cell in rows for name in re.findall(r"`([^`]+)`", cell)]


def test_mcp_docs_state_the_registered_tools():
    doc = read("docs/mcp.md")
    stated = STATED_COUNTS.search(tools_section(doc))
    assert stated is not None
    read_only_count = len(srv._served_tools(True, "all", _pinned_namespace(GraphSettings(read_only=True))))
    assert (int(stated.group(1)), int(stated.group(2))) == (len(srv.TOOLS), read_only_count)
    assert sorted(tools_table(doc)) == sorted(fn.__name__ for fn in srv.TOOLS)


def test_docs_state_tool_counts_only_in_the_mcp_tools_section():
    texts = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8") for g in DOC_GLOBS for path in ROOT.glob(g)
    }
    section = tools_section(texts["docs/mcp.md"])
    texts["docs/mcp.md"] = texts["docs/mcp.md"].replace(section, STATED_COUNTS.sub("", section, count=1))
    claims = [f"{name}: {match.group(0)}" for name in sorted(texts) for match in COUNT_CLAIM.finditer(texts[name])]
    assert claims == []


def test_mcp_docs_name_every_registered_tool():
    doc = read("docs/mcp.md")
    assert [fn.__name__ for fn in srv.TOOLS if f"`{fn.__name__}`" not in doc] == []


def test_examples_readme_lists_every_example():
    readme = read("examples/README.md")
    files = [*(ROOT / "examples").glob("*.py"), *(ROOT / "typescript" / "examples").glob("*.mjs")]
    assert files
    assert sorted(f.name for f in files if f"`{f.name}`" not in readme) == []
