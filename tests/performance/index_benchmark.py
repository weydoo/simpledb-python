"""
Benchmark: Heap scan vs B+ tree index on the same dataset.

Compares wall-clock time and page I/O for:
  - Point lookup   (WHERE iid = X)
  - Range scan     (WHERE iid >= X AND iid < Y)
  - Full table scan

Usage:
  python -B -m tests.performance.index_benchmark
  python -B -m tests.performance.index_benchmark --rows 5000
"""

import argparse
import os
import tempfile
import time

from simpledb.main.database_manager import DatabaseManager
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.executor.query_planner import QueryPlanner
from simpledb.parser.query import Query


def items_schema() -> TupleDesc:
    return (
        TupleDesc()
        .add_integer("iid")
        .add_string("name")
        .add_integer("category")
    )


def populate_heap(dbms, rows):
    heap = dbms.get_heap_file("Items")
    with heap.inserter() as ins:
        for iid in range(1, rows + 1):
            ins.insert([iid, f"item-{iid}", iid % 20])


def populate_index(dbms, rows):
    idx = dbms.get_index_file("Items")
    with idx.inserter() as ins:
        for iid in range(1, rows + 1):
            ins.insert([iid, f"item-{iid}", iid % 20])


def run_query(dbms, sql):
    planner = QueryPlanner(dbms)
    query = Query.generate_query(sql)
    logical = planner.create_logical_plan(query)
    plan = planner.create_execution_plan(logical)
    count = 0
    for _ in plan:
        count += 1
    plan.close()
    return count


def bench(label, dbms, sql, repeats=3):
    """Run a query `repeats` times, return best time and page I/O from last run."""
    best_time = float("inf")
    for _ in range(repeats):
        dbms.bm.page_accesses = 0
        t0 = time.perf_counter()
        count = run_query(dbms, sql)
        elapsed = time.perf_counter() - t0
        best_time = min(best_time, elapsed)
    io = dbms.bm.get_page_accesses()
    return count, best_time, io


def main():
    parser = argparse.ArgumentParser(description="Heap vs Index benchmark")
    parser.add_argument("--rows", type=int, default=1000, help="Number of rows to insert (default: 1000)")
    args = parser.parse_args()
    rows = args.rows

    db_heap = tempfile.NamedTemporaryFile(suffix=".db", delete=False).name
    db_idx = tempfile.NamedTemporaryFile(suffix=".db", delete=False).name

    try:
        dbms_heap = DatabaseManager(db_heap)
        dbms_idx = DatabaseManager(db_idx)

        for dbms in (dbms_heap, dbms_idx):
            dbms.get_catalog().add_schema(items_schema(), "Items")
        dbms_idx.get_catalog().mark_indexed("Items", "iid")

        print(f"Inserting {rows} rows into heap...")
        t0 = time.perf_counter()
        populate_heap(dbms_heap, rows)
        heap_insert_time = time.perf_counter() - t0

        print(f"Inserting {rows} rows into index...")
        t0 = time.perf_counter()
        populate_index(dbms_idx, rows)
        idx_insert_time = time.perf_counter() - t0

        print(f"\n{'='*70}")
        print(f"  Benchmark: {rows} rows  |  Best of 3 runs")
        print(f"{'='*70}")

        print(f"\n  Insert time:")
        print(f"    Heap:   {heap_insert_time:.4f}s")
        print(f"    Index:  {idx_insert_time:.4f}s")

        queries = [
            ("Point lookup (iid = 500)", f"SELECT iid, name FROM Items WHERE iid = {rows // 2};"),
            ("Range scan (50 rows)",     f"SELECT iid FROM Items WHERE iid >= {rows // 4} AND iid < {rows // 4 + 50};"),
            ("Full table scan",          "SELECT iid FROM Items;"),
        ]

        for label, sql in queries:
            h_count, h_time, h_io = bench("heap", dbms_heap, sql)
            i_count, i_time, i_io = bench("index", dbms_idx, sql)

            print(f"\n  {label}")
            print(f"    {'':20s} {'Time':>10s}  {'Pages':>8s}  {'Rows':>6s}")
            print(f"    {'Heap':20s} {h_time:10.5f}s {h_io:8d}  {h_count:6d}")
            print(f"    {'Index':20s} {i_time:10.5f}s {i_io:8d}  {i_count:6d}")

            if h_io > 0 and i_io > 0:
                speedup = h_io / i_io
                print(f"    Page I/O reduction: {speedup:.1f}x fewer pages with index")

        print(f"\n{'='*70}\n")

        dbms_heap.close()
        dbms_idx.close()

    finally:
        for p in (db_heap, db_idx):
            if os.path.exists(p):
                os.remove(p)


if __name__ == "__main__":
    main()
