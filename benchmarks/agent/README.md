# Agent benchmark

This benchmark asks whether SelfGraph helps an agent answer questions. It runs
the same model on the same questions under two conditions:

| Condition | Tools |
|-----------|-------|
| `baseline` | `list_documents`, `read_document`, and `search_documents` (plain text or regex search over lines). |
| `graph` | The same document tools, plus every read-only tool of the SelfGraph MCP server, over a graph of the same documents. |

It reports accuracy, wall time, tokens, cost, and tool calls for each condition.

The graph tools come from the MCP server itself (`src/selfgraph/mcp/server.py`):
the benchmark builds it in process with `build_server()`, keeps every tool
annotated read-only, and calls them through the server, so arguments are checked
and errors come back as an MCP client sees them. A read-only tool added to the
server shows up here with no change to the benchmark. Write tools are left out
so an agent cannot change the graph between questions. Tools named in
`STATEFUL_TOOLS` in `harness.py` (`use_namespace`) are left out too, even when
annotated read-only, since they change what later calls read. The `graph` prompt
adds the server's own instructions to the shared system prompt.

## Running it

```bash
pip install -e ".[llm,kuzu,mcp]"
export <PROVIDER>_API_KEY=...
python benchmarks/agent/run.py --model provider/model
```

| Flag | Default | Effect |
|------|---------|--------|
| `--model` | required | The agent model, in litellm form (`provider/model`). |
| `--judge` | `--model` | The judge model, in the same form. |
| `--conditions` | `baseline,graph` | Which conditions to run. |
| `--questions N` | all | Run the first N questions. |
| `--price IN,OUT` | litellm's cost data | USD per million input and output tokens for `--model`. |
| `--judge-price IN,OUT` | `--price` for the same model, else litellm's cost data | The same for `--judge`. |
| `--estimate` | off | Print the cost estimate and stop, with no model call. |
| `--results` | `benchmarks/agent/results` | Where the JSON goes. |

The run stops before any model call if litellm, Kuzu, or the MCP package is
missing, or if litellm finds no API key for the agent or judge model. It is
not run in CI, since it needs a paid model.

The graph is a fresh embedded Kuzu database in a temporary folder, filled from
`data/facts.json` with `data/schema.json` and `contradiction="supersede"`, so a
later team or account change retires the earlier one.

## Cost estimate

Every run first prints an estimate per condition and for the judge, then starts.
Use `--estimate` to see it without running. The estimate counts about four
characters per token over the system prompt, the tool specs, the questions, and
the average document, and assumes five model calls per question, each resending
the conversation so far. Treat it as an order of magnitude. Prices come from
`--price` and `--judge-price`, or from litellm's own cost data for the model;
a row with no price shows `n/a`.

## Scoring

Each answer is graded by the judge model with a fixed rubric (`JUDGE_PROMPT` in
`scoring.py`): `correct`, `partial`, or `wrong` against the gold answer. For a
question the documents cannot answer, an answer is correct only if it says it
could not find the information. A run that times out, hits the step limit, or
fails gives no answer and counts as `wrong`. A judge reply with no valid verdict
counts as `unscored`. Accuracy is `correct / runs`.

## Output

The run prints a markdown table of totals per condition and one line each for
the judge's usage and the graph build. It writes `results/<timestamp>.json`
with the options, the graph build (counts, warnings, seconds, tool names), one
record per run (answer, verdict, judge reason, wall seconds, model calls,
tokens, cost, failure, and every tool call with its arguments, status, and
seconds), and the totals per condition. Cost covers the calls with a known
price; the table marks it `(partial)` when some call had none. Judge tokens and
cost are reported apart from the conditions.

## Dataset

Everything in `data/` describes Velloran, a fictional company. Any resemblance
to a real company or person is unintended.

| File | Content |
|------|---------|
| `docs/*.md` | 31 short documents: meeting notes, emails, wiki pages, and chat logs from January to August 2025. Each starts with a `# Title` and a `Date:` line. |
| `facts.json` | The gold graph as `insert.facts` input: 38 entities, 89 relations, and 4 decisions, each relation tied to its document and dated when it took effect. |
| `schema.json` | Entity and relation types; `max_count` marks the relations that change over time. |
| `questions.json` | 38 questions with gold answers. |

The documents include facts that change (a person moves team, a team gets a new
lead, an account changes hands, a decision is reversed), sources that disagree
(an email names the wrong owner of a system, a renewal date is corrected), and
aliases (`AGW`, `the bus`, `Tomek`).

The questions cover seven kinds: `lookup`, `multi_hop` (2 to 4 hops),
`connection`, `impact` (what depends on or is affected by something),
`temporal`, `aggregation`, and `unanswerable`.

The corpus is small enough that the baseline agent can read every document. The
benchmark measures whether the graph tools help on questions that need several
documents, history, or corrections, not retrieval over a large corpus.

To add a question, add `{"id", "kind", "question", "answer"}` to
`data/questions.json`, with every fact a correct answer must contain in
`answer`. If it needs a fact the documents do not state, add it to a document
(or a new one with a `Date:` line) and the same fact to `facts.json`, then run
`pytest tests/test_agent_benchmark.py`.

## Results

Fill this in after the first run.

| Field | Value |
|-------|-------|
| Date | |
| SelfGraph version | |
| Model | |
| Judge | |

| Condition | Runs | Accuracy | Correct | Partial | Wrong | Mean s | p95 s | Input tokens | Output tokens | Cost (USD) | Tool calls |
|-----------|------|----------|---------|---------|-------|--------|-------|--------------|---------------|------------|------------|
| `baseline` | | | | | | | | | | | |
| `graph` | | | | | | | | | | | |
