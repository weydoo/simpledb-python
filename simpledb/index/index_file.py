"""
IndexFile - container for a clustered B+ tree index over a table.

Mirrors the public surface of HeapFile (iterator / inserter / is_empty /
get_schema / print_stats) so the query planner can treat the two as
polymorphic sources.

Catalog layout used by IndexFile
--------------------------------

A logical index-organised table is represented on disk as a three-level
pointer chain:

    HeaderPage(name) -> IndexHeaderPage -> rootNode / rootLeaf

The extra *IndexHeaderPage* is a one-slot page holding the current root
PageId. Keeping this indirection means the table's catalog entry never
has to be rewritten after the index is created, even when the root
splits: only the single "current root" word inside IndexHeaderPage is
rewritten.

IndexHeaderPage stores:
    slot 0: a 4-byte PageId = current root of the B+ tree.
"""

from typing import Any, Optional

from simpledb.buffer.buffer_manager import BufferManager
from simpledb.disk.header_page import HeaderPage
from simpledb.disk.index_leaf_page import IndexLeafPage
from simpledb.disk.slotted_page import SlottedPage
from simpledb.heap.page_id import PageId
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.main.catalog.type import Type
from simpledb.main.database_constants import DatabaseConstants


INDEX_HEADER_ROOT_SLOT = 0


class IndexFile:
    """Clustered B+ tree index organised table."""

    def __init__(
        self,
        schema: TupleDesc,
        relation_name: str,
        buffer_manager: BufferManager,
        index_column: str,
    ):
        self.schema = schema
        self.buffer = buffer_manager
        self.relation_name = relation_name
        self.index_column = index_column
        self.key_type: Type = schema.get_field_type_by_name(index_column)
        self.index_column_idx = schema.get_index_from_name(index_column)

        # Resolve or allocate the persistent index header page.
        self.index_header_page_id = HeaderPage.find_catalog_entry(
            buffer_manager, relation_name
        )
        if not self.index_header_page_id.is_valid():
            self._bootstrap_index_pages()

    # ---------------------------------------------------------------------
    # Construction helpers
    # ---------------------------------------------------------------------

    def _bootstrap_index_pages(self) -> None:
        """Allocate index header page + an empty root leaf page."""
        # 1) Allocate the permanent header page first (its PageId is what the
        #    catalog entry points at).
        self.index_header_page_id = self.buffer.get_new_page()
        header_page = SlottedPage(self.buffer.get_page(self.index_header_page_id).get_data())
        header_page.initialise(DatabaseConstants.INDEX_NODE_TYPE)
        header_page.set_schema_name(self.relation_name)
        # 2) Allocate the initial root leaf.
        root_leaf_pid = self.buffer.get_new_page()
        root_leaf = IndexLeafPage(
            self.buffer.get_page(root_leaf_pid),
            self.schema,
            self.index_column,
        )
        root_leaf.initialise(self.relation_name)
        self.buffer.unpin(root_leaf_pid, True)
        # 3) Write the root pointer into slot 0 of the header page.
        self._write_root_pointer(header_page, root_leaf_pid)
        self.buffer.unpin(self.index_header_page_id, True)
        # 4) Register the index in the on-disk catalog header.
        HeaderPage.insert_catalog_entry(
            self.buffer, self.relation_name, self.index_header_page_id
        )

    def _write_root_pointer(
        self, header_page: SlottedPage, root_pid: PageId
    ) -> None:
        """Create or update slot 0 of the index header page to hold root_pid."""
        if header_page.get_num_slots() == 0:
            slot_id = header_page.allocate_slot(PageId.SIZE)
        else:
            slot_id = INDEX_HEADER_ROOT_SLOT
        offset = header_page.get_slot_offset(slot_id)
        header_page.set_integer_value(root_pid.get(), offset)

    # ---------------------------------------------------------------------
    # Public helpers
    # ---------------------------------------------------------------------

    def get_root_page_id(self) -> PageId:
        """Return the current root PageId (leaf or node)."""
        page = SlottedPage(self.buffer.get_page(self.index_header_page_id).get_data())
        offset = page.get_slot_offset(INDEX_HEADER_ROOT_SLOT)
        pid = PageId(page.get_integer_value(offset))
        self.buffer.unpin(self.index_header_page_id, False)
        return pid

    def set_root_page_id(self, root_pid: PageId) -> None:
        """Rewrite the root pointer stored in the index header page."""
        page = SlottedPage(self.buffer.get_page(self.index_header_page_id).get_data())
        self._write_root_pointer(page, root_pid)
        self.buffer.unpin(self.index_header_page_id, True)

    def _load_root_for_type(self) -> bool:
        """Return True if the current root is an internal node."""
        root_pid = self.get_root_page_id()
        page = self.buffer.get_page(root_pid)
        sp = SlottedPage(page.get_data())
        is_node = sp.get_version_type() == DatabaseConstants.INDEX_NODE_TYPE
        self.buffer.unpin(root_pid, False)
        return is_node

    # ---------------------------------------------------------------------
    # Public API (mirrors HeapFile)
    # ---------------------------------------------------------------------

    def iterator(self):
        """Full-table scan following the leaf sibling chain."""
        from simpledb.index.index_leaf_scan_iterator import IndexLeafScanIterator
        return IndexLeafScanIterator(self)

    def range_iterator(
        self,
        low=None,
        low_inclusive: bool = True,
        high=None,
        high_inclusive: bool = True,
    ):
        """Range scan between [low, high]. Either bound may be None."""
        from simpledb.index.index_range_iterator import IndexRangeIterator
        return IndexRangeIterator(
            self,
            low=low,
            low_inclusive=low_inclusive,
            high=high,
            high_inclusive=high_inclusive,
        )

    def inserter(self):
        """Return an inserter over this index file."""
        from simpledb.access.write.index_file_inserter import IndexFileInserter
        return IndexFileInserter(self)

    def get_schema(self) -> TupleDesc:
        return self.schema

    def is_empty(self) -> bool:
        root_pid = self.get_root_page_id()
        sp = SlottedPage(self.buffer.get_page(root_pid).get_data())
        is_empty = (
            sp.get_version_type() == DatabaseConstants.INDEX_LEAF_TYPE
            and sp.get_num_slots() == 0
        )
        self.buffer.unpin(root_pid, False)
        return is_empty

    def print_stats(self) -> str:
        return (
            f"IndexFile {self.relation_name} on column {self.index_column} "
            f"(key_type={self.key_type.value}), indexHeaderPageId="
            f"{self.index_header_page_id.get()}"
        )

    # ---------------------------------------------------------------------
    # Descent helpers shared with iterators / inserter
    # ---------------------------------------------------------------------

    def descend_to_leaf(self, key) -> PageId:
        """Walk from the root down to the leaf responsible for `key`.

        Unpins every internal node visited. Returns the leaf's PageId
        (the caller is responsible for pinning it again if needed).
        """
        from simpledb.disk.index_node_page import IndexNodePage
        current_pid = self.get_root_page_id()
        while True:
            page = self.buffer.get_page(current_pid)
            sp = SlottedPage(page.get_data())
            if sp.get_version_type() == DatabaseConstants.INDEX_LEAF_TYPE:
                self.buffer.unpin(current_pid, False)
                return current_pid
            node = IndexNodePage(page, self.key_type)
            next_pid = node.find_child(key)
            self.buffer.unpin(current_pid, False)
            current_pid = next_pid

    def descend_to_leftmost_leaf(self) -> PageId:
        """Walk to the leaf holding the smallest keys (used by full scans)."""
        from simpledb.disk.index_node_page import IndexNodePage
        current_pid = self.get_root_page_id()
        while True:
            page = self.buffer.get_page(current_pid)
            sp = SlottedPage(page.get_data())
            if sp.get_version_type() == DatabaseConstants.INDEX_LEAF_TYPE:
                self.buffer.unpin(current_pid, False)
                return current_pid
            node = IndexNodePage(page, self.key_type)
            _, next_pid = node.get_routing_entry(0)
            self.buffer.unpin(current_pid, False)
            current_pid = next_pid
