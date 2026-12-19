"""
Unit tests for IndexLeafPage.

Covers the page-level invariants required of a clustered B+ tree leaf:
sorted insertion, binary-search lookup, split redistribution, page-type
tagging, and the sibling-chain update maintained by split().
"""

import unittest
import tempfile
import os

from simpledb.disk.index_leaf_page import IndexLeafPage
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.heap.tuple import Tuple
from simpledb.main.database_constants import DatabaseConstants
from simpledb.main.database_manager import DatabaseManager


def make_row(schema, iid, name, age):
    t = Tuple(schema)
    t.set_column(0, iid)
    t.set_column(1, name)
    t.set_column(2, age)
    return t


class TestIndexLeafPage(unittest.TestCase):
    """Test the IndexLeafPage class."""

    def setUp(self):
        self.schema = (
            TupleDesc().add_integer("iid").add_string("name").add_integer("age")
        )

    def test_initialise_sets_index_leaf_type(self):
        page = IndexLeafPage(schema=self.schema, index_column="iid")
        page.initialise("Items")
        self.assertEqual(page.get_version_type(), DatabaseConstants.INDEX_LEAF_TYPE)
        self.assertEqual(page.get_magic(), DatabaseConstants.PAGE_MAGIC)
        self.assertEqual(page.get_record_count(), 0)
        self.assertEqual(page.get_schema_name(), "Items")

    def test_insert_sorted_keeps_order(self):
        page = IndexLeafPage(schema=self.schema, index_column="iid")
        page.initialise("Items")
        for iid in [5, 1, 9, 3, 7]:
            self.assertTrue(page.insert_sorted(make_row(self.schema, iid, "x", 1)))
        keys = [page.key_at(i) for i in range(page.get_record_count())]
        self.assertEqual(keys, [1, 3, 5, 7, 9])

    def test_find_first_ge(self):
        page = IndexLeafPage(schema=self.schema, index_column="iid")
        page.initialise("Items")
        for iid in [10, 20, 30, 40, 50]:
            page.insert_sorted(make_row(self.schema, iid, "x", 1))
        self.assertEqual(page.find_first_ge(9), 0)
        self.assertEqual(page.find_first_ge(10), 0)
        self.assertEqual(page.find_first_ge(25), 2)
        self.assertEqual(page.find_first_ge(50), 4)
        self.assertEqual(page.find_first_ge(51), 5)

    def test_find_first_ge_on_empty_page_returns_zero(self):
        page = IndexLeafPage(schema=self.schema, index_column="iid")
        page.initialise("Items")
        self.assertEqual(page.find_first_ge(42), 0)

    def test_full_page_returns_false(self):
        page = IndexLeafPage(schema=self.schema, index_column="iid")
        page.initialise("Items")
        iid = 1
        while page.insert_sorted(make_row(self.schema, iid, "x", 1)):
            iid += 1
        # One more insert should fail.
        self.assertFalse(page.insert_sorted(make_row(self.schema, iid, "x", 1)))
        # And the slot directory must still be sorted.
        keys = [page.key_at(i) for i in range(page.get_record_count())]
        self.assertEqual(keys, sorted(keys))

    def test_split_halves_the_page(self):
        db_path = tempfile.NamedTemporaryFile(suffix=".db").name
        dbms = DatabaseManager(db_path)
        try:
            bm = dbms.get_buffer_manager()
            left_pid = bm.get_new_page()
            sib_pid = bm.get_new_page()

            left = IndexLeafPage(bm.get_page(left_pid), self.schema, "iid")
            left.initialise("Items")
            for iid in range(1, 11):
                self.assertTrue(left.insert_sorted(make_row(self.schema, iid, "x", 1)))
            left_before = left.get_record_count()
            self.assertEqual(left_before, 10)

            pushed_key = left.split(bm, sib_pid)
            bm.unpin(left_pid, True)

            # Left half keeps the lower keys; right half gets the upper half.
            left = IndexLeafPage(bm.get_page(left_pid), self.schema, "iid")
            left_keys = [left.key_at(i) for i in range(left.get_record_count())]
            bm.unpin(left_pid, False)

            sib = IndexLeafPage(bm.get_page(sib_pid), self.schema, "iid")
            sib_keys = [sib.key_at(i) for i in range(sib.get_record_count())]
            bm.unpin(sib_pid, False)

            self.assertEqual(left_keys, [1, 2, 3, 4, 5])
            self.assertEqual(sib_keys, [6, 7, 8, 9, 10])
            self.assertEqual(pushed_key, 6)

            # Sibling chain: left.next == sib
            left = IndexLeafPage(bm.get_page(left_pid), self.schema, "iid")
            self.assertEqual(left.get_next_page().get(), sib_pid.get())
            bm.unpin(left_pid, False)
        finally:
            dbms.close()
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()
