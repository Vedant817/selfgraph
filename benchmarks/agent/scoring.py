from __future__ import annotations

import json
import math
import re
import statistics
from typing import Any

VERDICTS = ("correct", "partial", "wrong")
_OBJECT = re.compile(r"\{.*\}", re.DOTALL)

JUDGE_PROMPT = """You grade an answer to a question about a fictional company against a gold answer.

Rubric:
- correct: the answer states every fact the gold answer requires and nothing that contradicts it. Wording, order,
  and extra detail that does not contradict the gold answer do not matter.
- partial: the answer gets some required facts right but misses others, or hedges between a right and a wrong
  answer.
- wrong: the answer is missing, contradicts the gold answer, or names the wrong entity.

When the gold answer says the documents do not hold the answer, the answer is correct only if it says it could not
find the information. Any specific value given as the answer is wrong.

Reply with one JSON object and nothing else: {"verdict": "correct" | "partial" | "wrong", "reason": "<one sentence>"}"""


async def judge(client: Any, model: str, question: dict[str, Any], answer: str) -> dict[str, Any]:
    """Ask the judge model to grade one answer with the fixed rubric.

    @param client (Any): the chat client.
    @param model (str): the judge model name.
    @param question (dict[str, Any]): the question with its gold answer.
    @param answer (str): the agent's answer.
    @return (dict[str, Any]): the verdict, a reason, and the judge reply; raises ValueError with no valid verdict.
    """
    user = f"Question: {question['question']}\nGold answer: {question['answer']}\nAnswer to grade: {answer}"
    messages = [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": user}]
    reply = await client.complete(model, messages, [])
    found = _OBJECT.search(reply.content or "")
    try:
        parsed = json.loads(found.group(0)) if found else {}
    except json.JSONDecodeError:
        parsed = {}
    verdict = str(parsed.get("verdict", "")).strip().lower() if isinstance(parsed, dict) else ""
    if verdict not in VERDICTS:
        raise ValueError(f"judge reply has no verdict: {(reply.content or '')[:200]!r}")
    return {"verdict": verdict, "reason": str(parsed.get("reason", "")), "reply": reply}


def _cost(usages: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum the cost of some usages, noting whether every call had a price.

    @param usages (list[dict[str, Any]]): usage records with a cost, None when a call had no price.
    @return (dict[str, Any]): the summed known cost and whether it covers every call.
    """
    known = [u["cost"] for u in usages if u["cost"] is not None]
    return {"cost": round(sum(known), 6), "cost_complete": len(known) == len(usages)}


def summarize(runs: list[dict[str, Any]], conditions: list[str]) -> dict[str, dict[str, Any]]:
    """Total the runs of each condition.

    @param runs (list[dict[str, Any]]): the run records.
    @param conditions (list[str]): the conditions in report order.
    @return (dict[str, dict[str, Any]]): per condition: verdicts, accuracy, wall time, tokens, cost, and tool calls.
    """
    totals = {}
    for condition in conditions:
        mine = [r for r in runs if r["condition"] == condition]
        seconds = [r["seconds"] for r in mine]
        counts = {v: sum(r["verdict"] == v for r in mine) for v in (*VERDICTS, "unscored")}
        calls = [c for r in mine for c in r["tool_calls"]]
        judged = [r["judge_usage"] for r in mine if r["judge_usage"]["calls"]]
        totals[condition] = {
            "runs": len(mine),
            **counts,
            "accuracy": round(counts["correct"] / len(mine), 4) if mine else None,
            "mean_seconds": round(statistics.fmean(seconds), 3) if seconds else None,
            "p95_seconds": sorted(seconds)[math.ceil(0.95 * len(seconds)) - 1] if seconds else None,
            "input_tokens": sum(r["usage"]["input_tokens"] for r in mine),
            "output_tokens": sum(r["usage"]["output_tokens"] for r in mine),
            **_cost([r["usage"] for r in mine]),
            "tool_calls": len(calls),
            "tool_errors": sum(not c["ok"] for c in calls),
            "failures": sum(r["failure"] is not None for r in mine),
            "judge_input_tokens": sum(u["input_tokens"] for u in judged),
            "judge_output_tokens": sum(u["output_tokens"] for u in judged),
            "judge_cost": _cost(judged)["cost"],
        }
    return totals


def _number(value: Any) -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f}" if isinstance(value, float) else str(value)


def markdown(result: dict[str, Any]) -> str:
    """Render the totals per condition as a markdown table, with lines for the judge and the graph build.

    @param result (dict[str, Any]): the benchmark result with runs and summary.
    @return (str): the markdown.
    """
    summary = result["summary"]
    lines = [
        "| Condition | Runs | Accuracy | Correct | Partial | Wrong | Unscored | Mean s | p95 s | Input tokens "
        "| Output tokens | Cost (USD) | Tool calls | Tool errors | Failures |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for condition, s in summary.items():
        cost = f"{s['cost']:.4f}" + ("" if s["cost_complete"] else " (partial)")
        lines.append(
            f"| {condition} | {s['runs']} | {_number(s['accuracy'])} | {s['correct']} | {s['partial']} | {s['wrong']} "
            f"| {s['unscored']} | {_number(s['mean_seconds'])} | {_number(s['p95_seconds'])} | {s['input_tokens']} "
            f"| {s['output_tokens']} | {cost} | {s['tool_calls']} | {s['tool_errors']} | {s['failures']} |"
        )
    judged = list(summary.values())
    lines += [
        "",
        f"Judge: {sum(s['judge_input_tokens'] for s in judged)} input tokens, "
        f"{sum(s['judge_output_tokens'] for s in judged)} output tokens, "
        f"{sum(s['judge_cost'] for s in judged):.4f} USD.",
    ]
    graph = result.get("graph")
    if graph:
        counts = graph.get("counts") or {}
        lines.append(
            f"Graph: built in {graph['seconds']:.2f} s, {counts.get('entities')} entities, "
            f"{counts.get('relations')} current relations, {len(graph['tools'])} read-only tools."
        )
    return "\n".join(lines)


def estimate_markdown(totals: dict[str, dict[str, Any]]) -> str:
    """Render the cost estimate as a markdown table.

    @param totals (dict[str, dict[str, Any]]): per condition and for the judge: input tokens, output tokens, and cost.
    @return (str): the markdown, with n/a where no price is known.
    """
    lines = ["| Estimate | Input tokens | Output tokens | Cost (USD) |", "|---|---|---|---|"]
    for name, total in totals.items():
        cost = "n/a" if total["cost"] is None else f"{total['cost']:.4f}"
        lines.append(f"| {name} | {total['input_tokens']} | {total['output_tokens']} | {cost} |")
    known = [t["cost"] for t in totals.values() if t["cost"] is not None]
    missing = "" if len(known) == len(totals) else " for the priced rows; pass --price or --judge-price for the rest"
    lines += ["", f"Estimated total: {sum(known):.4f} USD{missing}."]
    return "\n".join(lines)
