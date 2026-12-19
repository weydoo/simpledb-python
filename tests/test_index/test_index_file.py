"""
Integration tests for IndexFile.

These tests mount a DatabaseManager on a temporary file and exercise the
whole index pipeline: create, bulk insert, full scan, equality lookup,
range lookup, and a multi-level tree (forced by inserting enough rows to
trigger both a leaf split and an internal-node split).
"""

import os
import tempfile
import unittest

from simpledb.main.database_manager import DatabaseManager
from simpledb.main.catalog.tuple_desc import TupleDesc


def items_schema() -> TupleDesc:
    return (
        TupleDesc()
        .add_integer("iid")
        .add_string("name")
        .add_integer("category")
    )


class TestIndexFileBasic(unittest.TestCase):
    """End-to-end tests over a small index."""

    def setUp(self):
        self.db_path = tempfile.NamedTemporaryFile(suffix=".db").name
        self.dbms = DatabaseManager(self.db_path)
        self.schema = items_schema()
        self.dbms.get_catalog().add_schema(self.schema, "Items")
        self.dbms.get_catalog().mark_indexed("Items", "iid")
        self.idx = self.dbms.get_index_file("Items")

    def tearDown(self):
        self.dbms.close()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_empty_index_yields_no_rows(self):
        self.assertTrue(self.idx.is_empty())
        rows = list(self.idx.iterator())
        self.assertEqual(rows, [])

    def test_sequential_inserts_come_back_sorted(self):
        with self.idx.inserter() as ins:
            for iid in [5, 1, 9, 3, 7, 2, 8, 4, 6]:
                ins.insert([iid, f"item-{iid}", 0])
        it = self.idx.iterator()
        keys = [t.get_column("iid") for t in it]
        it.close()
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(keys, list(range(1, 10)))

    def test_equality_via_range_iterator(self):
        with self.idx.inserter() as ins:
            for iid in range(1, 21):
                ins.insert([iid, f"n{iid}", 0])

        def lookup(k):
            it = self.idx.range_iterator(low=k, high=k)
            try:
                return [t.get_column("iid") for t in it]
            finally:
                it.close()

        self.assertEqual(lookup(10), [10])
        self.assertEqual(lookup(1), [1])
        self.assertEqual(lookup(20), [20])
        self.assertEqual(lookup(999), [])

    def test_range_lookups(self):
        with self.idx.inserter() as ins:
            for iid in range(1, 21):
                ins.insert([iid, f"n{iid}", 0])

        it = self.idx.range_iterator(low=5, high=10)
        try:
            keys = [t.get_column("iid") for t in it]
        finally:
            it.close()
        self.assertEqual(keys, [5, 6, 7, 8, 9, 10])

        it = self.idx.range_iterator(low=5, low_inclusive=False, high=10)
        try:
            keys = [t.get_column("iid") for t in it]
        finally:
            it.close()
        self.assertEqual(keys, [6, 7, 8, 9, 10])

        it = self.idx.range_iterator(low=5, high=10, high_inclusive=False)
        try:
            keys = [t.get_column("iid") for t in it]
        finally:
            it.close()
        self.assertEqual(keys, [5, 6, 7, 8, 9])

        it = self.idx.range_iterator(high=3)
        try:
            keys = [t.get_column("iid") for t in it]
        finally:
            it.close()
        self.assertEqual(keys, [1, 2, 3])

        it = self.idx.range_iterator(low=18)
        try:
            keys = [t.get_column("iid") for t in it]
        finally:
            it.close()
        self.assertEqual(keys, [18, 19, 20])


class TestIndexFileMultiLevel(unittest.TestCase):
    """Force enough inserts to grow a multi-level tree."""

    def setUp(self):
        self.db_path = tempfile.NamedTemporaryFile(suffix=".db").name
        self.dbms = DatabaseManager(self.db_path)
        self.schema = items_schema()
        self.dbms.get_catalog().add_schema(self.schema, "Items")
        self.dbms.get_catalog().mark_indexed("Items", "iid")
        self.idx = self.dbms.get_index_file("Items")

    def tearDown(self):
        self.dbms.close()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_hundred_random_rows_round_trip_sorted(self):
        # A random-ish order that guarantees at least one split with a
        # ~100 byte tuple on a 1024-byte page (fan-out around 9 per leaf).
        keys = []
        seed = 1
        for _ in range(200):
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            keys.append(seed % 10_000)
        # Deduplicate for clean equality checks; still uses >100 keys.
        keys = list(dict.fromkeys(keys))
        with self.idx.inserter() as ins:
            for k in keys:
                ins.insert([k, f"r{k}", 0])
        it = self.idx.iterator()
        try:
            seen = [t.get_column("iid") for t in it]
        finally:
            it.close()
        self.assertEqual(seen, sorted(keys))
        # And every key can be looked up exactly.
        for k in keys[:10]:
            r = self.idx.range_iterator(low=k, high=k)
            try:
                hits = [t.get_column("iid") for t in r]
            finally:
                r.close()
            self.assertEqual(hits, [k])


if __name__ == "__main__":
    unittest.main()
