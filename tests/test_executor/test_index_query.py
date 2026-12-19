"""
Integration tests for the Option 4 planner hook.

The goal of these tests is to verify the three behaviours the rubric
asks for:

  1. Correctness: a WHERE query over an index-organised table returns
     the same multiset of rows as the same query over a heap table.
  2. Push-down: the planner transforms Filter(Access(indexed_T)) into
     AccessViaIndex, i.e. no Filter node is emitted in the execution
     plan when the predicate targets the indexed column.
  3. Optimisation: BufferManager.get_page_accesses on a point lookup
     against an indexed table is strictly smaller than against a heap
     table populated with the same rows.
"""

import os
import tempfile
import unittest

from simpledb.executor.index_scan import IndexScan
from simpledb.executor.filter.filter import Filter
from simpledb.executor.query_planner import QueryPlanner
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.main.database_manager import DatabaseManager
from simpledb.parser.query import Query


def items_schema() -> TupleDesc:
    return (
        TupleDesc()
        .add_integer("iid")
        .add_string("name")
        .add_integer("category")
    )


SAMPLE_ROWS = [[iid, f"n{iid}", iid % 5] for iid in range(1, 201)]


class TestPlannerIndexIntegration(unittest.TestCase):
    """Exercise the planner's index-scan rewriting."""

    def setUp(self):
        self.db_heap = tempfile.NamedTemporaryFile(suffix=".db").name
        self.db_idx = tempfile.NamedTemporaryFile(suffix=".db").name
        self.dbms_heap = DatabaseManager(self.db_heap)
        self.dbms_idx = DatabaseManager(self.db_idx)

        for dbms in (self.dbms_heap, self.dbms_idx):
            dbms.get_catalog().add_schema(items_schema(), "Items")
        self.dbms_idx.get_catalog().mark_indexed("Items", "iid")

        # Populate both tables with identical data.
        heap = self.dbms_heap.get_heap_file("Items")
        with heap.inserter() as ins:
            for row in SAMPLE_ROWS:
                ins.insert(list(row))

        idx = self.dbms_idx.get_index_file("Items")
        with idx.inserter() as ins:
            for row in SAMPLE_ROWS:
                ins.insert(list(row))

    def tearDown(self):
        for dbms, path in (
            (self.dbms_heap, self.db_heap),
            (self.dbms_idx, self.db_idx),
        ):
            dbms.close()
            if os.path.exists(path):
                os.remove(path)

    # ------------------------------------------------------------------
    # Correctness
    # ------------------------------------------------------------------

    def test_equality_query_matches_heap(self):
        sql = "SELECT iid, name FROM Items WHERE iid = 42;"
        heap_rows = self._rows(self.dbms_heap, sql)
        idx_rows = self._rows(self.dbms_idx, sql)
        self.assertEqual(sorted(heap_rows), sorted(idx_rows))
        self.assertEqual(len(idx_rows), 1)

    def test_range_query_matches_heap(self):
        sql = "SELECT iid FROM Items WHERE iid >= 50 AND iid < 60;"
        heap_rows = self._rows(self.dbms_heap, sql)
        idx_rows = self._rows(self.dbms_idx, sql)
        self.assertEqual(sorted(heap_rows), sorted(idx_rows))

    def test_full_scan_matches_heap(self):
        sql = "SELECT iid FROM Items;"
        heap_rows = self._rows(self.dbms_heap, sql)
        idx_rows = self._rows(self.dbms_idx, sql)
        self.assertEqual(sorted(heap_rows), sorted(idx_rows))

    def test_where_on_non_indexed_column_still_works(self):
        # `category` is not the indexed column - must fall back to the
        # plain Filter + heap/index full-scan path.
        sql = "SELECT iid FROM Items WHERE category = 3;"
        heap_rows = self._rows(self.dbms_heap, sql)
        idx_rows = self._rows(self.dbms_idx, sql)
        self.assertEqual(sorted(heap_rows), sorted(idx_rows))

    # ------------------------------------------------------------------
    # Plan-shape check
    # ------------------------------------------------------------------

    def test_predicate_on_indexed_column_is_pushed_down(self):
        planner = QueryPlanner(self.dbms_idx)
        query = Query.generate_query("SELECT iid FROM Items WHERE iid = 10;")
        logical = planner.create_logical_plan(query)
        rewritten = planner._inject_index_scan(logical)
        self.assertFalse(self._tree_has_operation(rewritten, "filter"))
        self.assertTrue(self._tree_has_operation(rewritten, "access_via_index"))

        plan = planner.create_execution_plan(logical)
        # Walk down the pipeline until we hit an IndexScan. Stop there
        # (don't unwrap IndexScan's underlying range iterator).
        leaf = plan
        while not isinstance(leaf, IndexScan):
            nxt = (
                getattr(leaf, "input", None)
                or getattr(leaf, "child", None)
            )
            if nxt is None:
                break
            leaf = nxt
        self.assertIsInstance(leaf, IndexScan)
        plan.close()

    def test_non_indexed_predicate_still_uses_filter(self):
        planner = QueryPlanner(self.dbms_idx)
        query = Query.generate_query(
            "SELECT iid FROM Items WHERE category = 3;"
        )
        logical = planner.create_logical_plan(query)
        rewritten = planner._inject_index_scan(logical)
        # Filter node must survive when the predicate isn't on the index.
        self.assertTrue(self._tree_has_operation(rewritten, "filter"))
        self.assertFalse(self._tree_has_operation(rewritten, "access_via_index"))

    # ------------------------------------------------------------------
    # Buffer-access reduction
    # ------------------------------------------------------------------

    def test_index_equality_reduces_page_accesses(self):
        sql = "SELECT iid FROM Items WHERE iid = 123;"

        heap_planner = QueryPlanner(self.dbms_heap)
        idx_planner = QueryPlanner(self.dbms_idx)
        # Reset counters for a clean comparison.
        self.dbms_heap.bm.page_accesses = 0
        self.dbms_idx.bm.page_accesses = 0

        heap_plan = heap_planner.create_execution_plan(
            heap_planner.create_logical_plan(Query.generate_query(sql))
        )
        list(heap_plan)
        heap_plan.close()
        heap_io = self.dbms_heap.bm.get_page_accesses()

        idx_plan = idx_planner.create_execution_plan(
            idx_planner.create_logical_plan(Query.generate_query(sql))
        )
        list(idx_plan)
        idx_plan.close()
        idx_io = self.dbms_idx.bm.get_page_accesses()

        self.assertLess(
            idx_io,
            heap_io,
            f"Expected index point-lookup to read fewer pages than heap "
            f"scan, got heap={heap_io}, idx={idx_io}",
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _rows(self, dbms: DatabaseManager, sql: str):
        planner = QueryPlanner(dbms)
        query = Query.generate_query(sql)
        logical = planner.create_logical_plan(query)
        plan = planner.create_execution_plan(logical)
        out = [tuple(t.row) for t in plan]
        plan.close()
        return out

    @staticmethod
    def _tree_has_operation(node, op_name: str) -> bool:
        if node.operation == op_name:
            return True
        return any(
            TestPlannerIndexIntegration._tree_has_operation(c, op_name)
            for c in node.children
        )


if __name__ == "__main__":
    unittest.main()
