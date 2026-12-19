"""
IndexFileInserter - insert into a clustered B+ tree index file.

Implements a textbook B+ tree insert:
  1. Descend from the root to the target leaf, remembering the path of
     parent pages.
  2. Insert the record into the leaf in sorted position. If the leaf is
     full, split it and propagate the first key of the new sibling up
     into the parent. Internal-node splits push a separator key further
     up in the same way. A split at the root creates a new internal
     root and updates the stable index header page.
"""

from typing import List

from simpledb.access.write.access_inserter import AccessInserter
from simpledb.disk.index_leaf_page import IndexLeafPage
from simpledb.disk.index_node_page import IndexNodePage
from simpledb.disk.slotted_page import SlottedPage
from simpledb.heap.page_id import PageId
from simpledb.heap.tuple import Tuple
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.main.database_constants import DatabaseConstants


class IndexFileInserter(AccessInserter):
    """Insert tuples into a clustered B+ tree."""

    def __init__(self, index_file):
        self.index_file = index_file
        self.buffer = index_file.buffer
        self.schema = index_file.schema
        self.index_column = index_file.index_column
        self._key_idx = index_file.index_column_idx

    # ---------------------------------------------------------------------
    # AccessInserter
    # ---------------------------------------------------------------------

    def get_schema(self) -> TupleDesc:
        return self.schema

    def insert(self, row: list) -> None:
        record = Tuple(self.schema, row)
        key = record.get_column(self._key_idx)

        parents: List[PageId] = []  # pages visited on the way down (excl. leaf)
        current_pid = self.index_file.get_root_page_id()

        # Descend to the leaf.
        while True:
            page = self.buffer.get_page(current_pid)
            sp = SlottedPage(page.get_data())
            if sp.get_version_type() == DatabaseConstants.INDEX_LEAF_TYPE:
                break
            node = IndexNodePage(page, self.index_file.key_type)
            next_pid = node.find_child(key)
            # We don't hold pins on parent nodes during descent - the standard
            # SimpleDB discipline is to unpin once we're done with a frame.
            # When we need to re-insert into a parent after a leaf split we
            # re-pin it via buffer.get_page().
            self.buffer.unpin(current_pid, False)
            parents.append(PageId(current_pid.get()))
            current_pid = next_pid

        leaf = IndexLeafPage(page, self.schema, self.index_column)
        leaf_pid = current_pid

        if leaf.insert_sorted(record):
            self.buffer.unpin(leaf_pid, True)
            return

        # Leaf is full: split, then propagate the new-sibling-first-key up.
        new_leaf_pid = self.buffer.get_new_page()
        pushed_key = leaf.split(self.buffer, new_leaf_pid)
        # Retry the original record on whichever half it belongs in.
        if self._compare(key, pushed_key) < 0:
            if not leaf.insert_sorted(record):
                raise RuntimeError("Leaf still full after split")
        else:
            sibling = IndexLeafPage(
                self.buffer.get_page(new_leaf_pid),
                self.schema,
                self.index_column,
            )
            if not sibling.insert_sorted(record):
                raise RuntimeError("Sibling leaf still full after split")
            self.buffer.unpin(new_leaf_pid, True)
        self.buffer.unpin(leaf_pid, True)

        self._propagate_split(parents, leaf_pid, pushed_key, new_leaf_pid)

    def close(self) -> None:
        pass

    # ---------------------------------------------------------------------
    # Split propagation up the tree
    # ---------------------------------------------------------------------

    def _propagate_split(
        self,
        parents: List[PageId],
        left_child_pid: PageId,
        pushed_key,
        right_child_pid: PageId,
    ) -> None:
        """Insert (pushed_key, right_child_pid) into parent; split if full."""
        while parents:
            parent_pid = parents.pop()
            parent_page = self.buffer.get_page(parent_pid)
            parent = IndexNodePage(parent_page, self.index_file.key_type)
            if parent.insert_routing_entry(pushed_key, right_child_pid):
                self.buffer.unpin(parent_pid, True)
                return
            # Parent full: split it.
            new_sibling_pid = self.buffer.get_new_page()
            bubbled_key, _ = parent.split(self.buffer, new_sibling_pid)
            # Decide which half of the parent the new entry belongs in.
            if self._compare(pushed_key, bubbled_key) < 0:
                if not parent.insert_routing_entry(pushed_key, right_child_pid):
                    raise RuntimeError("Node still full after split")
            else:
                sibling = IndexNodePage(
                    self.buffer.get_page(new_sibling_pid), self.index_file.key_type
                )
                if not sibling.insert_routing_entry(pushed_key, right_child_pid):
                    raise RuntimeError("Sibling node still full after split")
                self.buffer.unpin(new_sibling_pid, True)
            self.buffer.unpin(parent_pid, True)
            # Walk up: the new (bubbled_key, new_sibling_pid) pair is the next
            # thing to insert into the grandparent (if any).
            pushed_key = bubbled_key
            left_child_pid = parent_pid
            right_child_pid = new_sibling_pid

        # No parent left: grow a new root.
        self._grow_new_root(left_child_pid, pushed_key, right_child_pid)

    def _grow_new_root(
        self, left_child_pid: PageId, separator_key, right_child_pid: PageId
    ) -> None:
        new_root_pid = self.buffer.get_new_page()
        new_root = IndexNodePage(
            self.buffer.get_page(new_root_pid), self.index_file.key_type
        )
        new_root.initialise(self.index_file.relation_name)

        # Slot 0 is the leftmost child pointer; per our find_child semantics
        # its separator key is simply the smallest key reachable on its left
        # (we use the minimum representable sentinel: the pushed separator).
        new_root.insert_routing_entry(self._min_sentinel(), left_child_pid)
        new_root.insert_routing_entry(separator_key, right_child_pid)
        self.buffer.unpin(new_root_pid, True)
        self.index_file.set_root_page_id(new_root_pid)

    # ---------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------

    def _min_sentinel(self):
        """Return a value that compares less than any real key.

        Used as the separator key for the leftmost child pointer of an
        internal node. The value never leaks outside the B+ tree routing
        layer (clients only ever see tuples from leaves).
        """
        from simpledb.main.catalog.type import Type

        t = self.index_file.key_type
        if t == Type.INTEGER:
            return -2**31
        if t == Type.DOUBLE:
            return float("-inf")
        if t == Type.STRING:
            return ""
        if t == Type.BOOLEAN:
            return False
        raise ValueError(f"Unsupported key type for sentinel: {t}")

    def _compare(self, a, b) -> int:
        if a < b:
            return -1
        if a > b:
            return 1
        return 0
