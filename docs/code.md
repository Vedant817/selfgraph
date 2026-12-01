# Code

`graph.code.index` parses a codebase into a graph of files, declarations, module
references, and call sites, and writes it through the normal insert path. Every
fact carries evidence that quotes the lines it came from, so an answer can cite a
file and a line. Read the graph back with the usual tools: `retrieve`,
`neighbors`, `find_path`, `entities`, `relations`, and raw Cypher.

The indexer reads files and nothing else. It never runs the project, installs its
dependencies, starts a language server, or runs a build.

```bash
pip install "selfgraph[code]"
```

```python
from selfgraph import SelfGraph, KuzuStore

graph = SelfGraph(KuzuStore("code.kuzu"), namespace="myapp")
result = await graph.code.index("./myapp")
print([(f.path, f.status) for f in result.files])
near = await graph.neighbors("file:src/app.py", direction="out", depth=2)
```

```ts
const graph = new SelfGraph(new KuzuStore("code.kuzu"), { namespace: "myapp" });
const result = await graph.code.index("./myapp", { languages: ["typescript"] });
```

`SyncSelfGraph` has the same `graph.code.index`. Give each codebase its own
namespace.

## Options

| Option | Default | Meaning |
|--------|---------|---------|
| `roots` | | One directory, or up to eight that form one graph. With several, each path starts with its root's directory name, so the roots need different names and must not overlap. |
| `languages` | every language whose grammar is installed | Language ids to index, such as `["python", "typescript"]`. Files of other languages are skipped as `not_selected`. |
| `ignore` | none | Extra patterns in `.gitignore` syntax, applied at each root after its `.gitignore` and `.selfgraphignore` files. |
| `limits` | `files` 5000, `file_bytes` 1 MiB, `total_bytes` 50 MiB, `entries` 200000, `entities` 200000, `relations` 500000 | Bounds on the run. Pass only the ones to change. A file over `file_bytes` is skipped; going over any other bound raises before anything is written. |

Python, TypeScript (`typescript`, `tsx`), and JavaScript are parsed. Hidden files
and folders, dependency and build folders such as `node_modules`, and symbolic
links are never indexed.

Each file is a source whose id is its path, written as a
[replacement](inserting.md#replacing-a-source) of that source. The result lists
every file with its `status` (`added`, or `updated` when the graph already held
it), `language`, `source_version`, `entities` and `relations` counts, and
`source_diff`. `skipped` lists each file that was not indexed with its `reason`
(`unsupported`, `generated`, `not_selected`, `no_grammar`, `grammar_missing`,
`too_large`, `binary`, `not_utf8`, `unreadable`, or `unparsable`), `notices`
lists syntax errors and unreadable ignore files, and `ignored` counts the paths
the ignore rules excluded.
