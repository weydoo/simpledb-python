"""
Unit tests for IndexNodePage.
"""

import unittest

from simpledb.disk.index_node_page import IndexNodePage
from simpledb.heap.page_id import PageId
from simpledb.main.catalog.type import Type
from simpledb.main.database_constants import DatabaseConstants


class TestIndexNodePage(unittest.TestCase):
    """Test the IndexNodePage class."""

    def test_initialise_sets_index_node_type(self):
        page = IndexNodePage(key_type=Type.INTEGER)
        page.initialise("Items")
        self.assertEqual(page.get_version_type(), DatabaseConstants.INDEX_NODE_TYPE)
        self.assertEqual(page.get_magic(), DatabaseConstants.PAGE_MAGIC)
        self.assertEqual(page.get_num_slots(), 0)
        self.assertEqual(page.get_schema_name(), "Items")

    def test_routing_entry_roundtrip(self):
        page = IndexNodePage(key_type=Type.INTEGER)
        page.initialise("Items")
        self.assertTrue(page.insert_routing_entry(10, PageId(7)))
        self.assertTrue(page.insert_routing_entry(20, PageId(8)))
        k0, p0 = page.get_routing_entry(0)
        k1, p1 = page.get_routing_entry(1)
        self.assertEqual((k0, p0.get()), (10, 7))
        self.assertEqual((k1, p1.get()), (20, 8))

    def test_insert_keeps_order(self):
        page = IndexNodePage(key_type=Type.INTEGER)
        page.initialise("Items")
        for k, pid in [(50, 1), (10, 2), (30, 3), (40, 4), (20, 5)]:
            self.assertTrue(page.insert_routing_entry(k, PageId(pid)))
        keys = [page.get_routing_entry(i)[0] for i in range(page.get_num_slots())]
        self.assertEqual(keys, [10, 20, 30, 40, 50])

    def test_find_child_picks_largest_separator_le_key(self):
        page = IndexNodePage(key_type=Type.INTEGER)
        page.initialise("Items")
        # Separator keys 10 / 20 / 30 mapping to page ids 100 / 200 / 300.
        # Keys < 10 fall into page 100 (leftmost pointer semantics).
        for k, pid in [(10, 100), (20, 200), (30, 300)]:
            page.insert_routing_entry(k, PageId(pid))
        self.assertEqual(page.find_child(5).get(), 100)
        self.assertEqual(page.find_child(10).get(), 100)
        self.assertEqual(page.find_child(19).get(), 100)
        self.assertEqual(page.find_child(20).get(), 200)
        self.assertEqual(page.find_child(25).get(), 200)
        self.assertEqual(page.find_child(30).get(), 300)
        self.assertEqual(page.find_child(999).get(), 300)


if __name__ == "__main__":
    unittest.main()
