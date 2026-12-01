# Call resolution benchmark

This benchmark measures how well `graph.code.index` resolves calls. It compares
the `CALLS` and `CONSTRUCTS` edges SelfGraph's resolver produces with the
targets a reference resolver finds for the same call sites:

| Language | Reference |
|----------|-----------|
| Python | [Jedi](https://github.com/davidhalter/jedi), asked `goto` with imports followed at each callee's name. |
| TypeScript and JavaScript | The TypeScript compiler's type checker, through `ts_reference.mjs`. |

Both run in process over the indexer's own parse of the root, without a graph
store. Nothing here is part of the package.

## Running it

```bash
pip install -e ".[code]" jedi
python benchmarks/code/resolve_accuracy.py src/selfgraph
```

For TypeScript, write the compiler's answers first (it loads `typescript` from
`typescript/node_modules`, so run `npm ci` there once):

```bash
node benchmarks/code/ts_reference.mjs path/to/repo reference.json
python benchmarks/code/resolve_accuracy.py path/to/repo --language typescript --language tsx \
  --language javascript --reference reference.json
```

| Flag | Default | Effect |
|------|---------|--------|
| `--language` | `python` | Language ids to read. Repeat for several. |
| `--reference` | none | A JSON file of reference answers. Without it, Jedi is asked. |
| `--max-files` | 400 | The most files Jedi is asked about, in path order. |
| `--max-calls` | 400 | The most calls per file Jedi is asked about. |
| `--examples` | 20 | Disagreements to print on stderr. |
| `--json` | none | Also write the figures to this file. |

A reference file is a JSON list with one object per call: `file`, `line`,
`column`, `end_line`, and `end_column` locate the call (paths relative to the
root, lines and columns from 1, columns in characters, the end exclusive), and
`target_file`, `target_line`, `target_column`, and `target_name` locate the
declaration it reaches, with `target_file` null when the reference finds none
inside the root.

## What it reports

Each call site is matched to the reference by its file and span. A reference
answer counts only when it is a single function, method, or class inside the
root; calls into the standard library or dependencies have no in-root target and
are left out.

| Figure | Meaning |
|--------|---------|
| `reference_resolved` | Calls the reference resolves to a declaration inside the root. |
| `selfgraph_resolved` | Calls SelfGraph links with a `CALLS` or `CONSTRUCTS` edge. |
| `agree`, `disagree` | Calls both resolve, to the same or to a different declaration. |
| `unverified` | Calls SelfGraph resolves and the reference does not. |
| `precision` | `agree / (agree + disagree)`: correctness where the reference has an answer. |
| `precision_strict` | `agree / selfgraph_resolved`: counts every unverified call as wrong. |
| `recall` | `agree / reference_resolved`. |
| `edge_precision`, `edge_recall` | The same over distinct caller and target pairs instead of call sites. |
| `honest_rate` | Resolved calls among those whose last name matches a declaration in the root. |

Overload signatures and the body they belong to count as one target, since the
checker names the matching signature and SelfGraph the body. A `new` expression
counts as reaching the class it names, even when that class inherits its
constructor.

## Results

Measured on 2026-12-01 with the commands above, the pinned grammars, Jedi
0.20.1, and TypeScript 5.9.3, at SelfGraph commit `b4b584b`.

| Root | Reference | Files | Reference resolved | Precision | Strict precision | Recall | Edge recall |
|------|-----------|-------|--------------------|-----------|------------------|--------|-------------|
| `src/selfgraph` (this repository) | Jedi | 65 | 3,193 | 100.0% | 99.5% | 99.7% | 99.7% |
| `typescript/src` (this repository) | checker | 70 | 5,161 | 100.0% | 100.0% | 95.4% | 94.1% |
| [requests](https://github.com/psf/requests) `src/requests` at `3c7baaa` | Jedi | 19 | 273 | 100.0% | 93.8% | 99.6% | 99.6% |
| [ky](https://github.com/sindresorhus/ky) at `3541888` | checker | 98 | 1,733 | 100.0% | 100.0% | 96.6% | 98.6% |

Precision is 100.0% in every root: no call resolves to a different declaration
than the reference finds.

The unverified calls are almost all aliases the reference does not follow, such
as `from ._types import is_prepared as _is_prepared` in requests or
`c = _ids._canonical_id` here, and receivers whose
declared type is a protocol or interface while the reference sees no in-root
target. The calls SelfGraph leaves unresolved go through objects built at run
time, through parameters with no annotation, through classes built by a function
call such as a mixin, or through decorators and protocols that only type
inference across call sites would settle.
