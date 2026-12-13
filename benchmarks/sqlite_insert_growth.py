"""Benchmark small inserts into a growing SQLite graph (issue #1281).

Run from the repository root, with a Python that has this checkout installed:

    python benchmarks/sqlite_insert_growth.py --sizes 0 2000 5000 10000

The graph grows in bulk batches, then 20 two-entity inserts and one
check_answerable run are timed at each size. On the pre-fix code the small
inserts decode every stored entity through resolution, so their cost grows
with the graph; with the match-key index they stay flat.
"""

from __future__ import annotations

import argparse
import asyncio
import time

from selfgraph import SelfGraph, SQLiteStore


async def measure(graph: SelfGraph, sizes: list[int]) -> None:
    have = 0
    for n in sizes:
        while have < n:
            batch = min(1000, n - have)
            await graph.insert.facts(
                {"entities": [{"name": f"Person {have + j}", "type": "Person"} for j in range(batch)]},
                source_id=f"bulk{have}",
            )
            have += batch
        started = time.perf_counter()
        for i in range(20):
            await graph.insert.facts(
                {
                    "entities": [
                        {"name": f"New {n}-{i}", "type": "Person"},
                        {"name": f"Org {n}-{i}", "type": "Company"},
                    ]
                },
                source_id=f"new{n}-{i}",
            )
        inserts = time.perf_counter() - started
        started = time.perf_counter()
        report = await graph.check_answerable("Where does Zorblax work?")
        print(
            f"{n:>6} entities: 20 small inserts {inserts:5.2f}s "
            f"| check_answerable {time.perf_counter() - started:5.2f}s ({report.verdict})"
        )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[0, 2000, 5000, 10000])
    parser.add_argument("--path", default="sqlite-insert-growth.sqlite")
    args = parser.parse_args()
    async with SelfGraph(SQLiteStore(args.path)) as graph:
        await measure(graph, args.sizes)


if __name__ == "__main__":
    asyncio.run(main())
