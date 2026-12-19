"""
IndexLeafScanIterator - full-table scan of an index-organised table.

Walks the leaf sibling chain end-to-end. Because leaves are kept in key
order, the tuples emitted are also in key order. This is also the
iterator returned by IndexFile.iterator() for the "full scan" case when
no predicate is pushed down.
"""

from simpledb.access.read.access_iterator import AccessIterator
from simpledb.access.read.data_page_iterator import DataPageIterator
from simpledb.buffer.buffer_manager import BufferAccessException
from simpledb.disk.index_leaf_page import IndexLeafPage
from simpledb.heap.page_id import PageId
from simpledb.heap.tuple import Tuple
from simpledb.main.catalog.tuple_desc import TupleDesc


class IndexLeafScanIterator(AccessIterator):
    """Full-table scan over the leaf-level sibling chain."""

    def __init__(self, index_file):
        self.index_file = index_file
        self.buffer = index_file.buffer
        self.schema = index_file.schema
        self.index_column = index_file.index_column

        start_pid = index_file.descend_to_leftmost_leaf()
        self.current_page_id = PageId(start_pid.get())
        self.current_leaf = None
        self.page_iterator = None
        self._marked_page_id = None
        self._marked_slot = 0
        try:
            self._open_current_leaf()
            self.mark()
        except BufferAccessException:
            pass

    # ---------------------------------------------------------------------
    # AccessIterator protocol
    # ---------------------------------------------------------------------

    def __next__(self) -> Tuple:
        if not self.has_next():
            raise StopIteration()
        return self.page_iterator.__next__()

    def has_next(self) -> bool:
        if self.page_iterator is None:
            return False
        if self.page_iterator.has_next():
            return True
        if self.current_page_id.is_valid():
            try:
                self._advance_to_next_leaf()
                return self.has_next()
            except BufferAccessException:
                return False
        return False

    def get_schema(self) -> TupleDesc:
        return self.schema

    def close(self) -> None:
        if self.current_leaf is not None:
            self.buffer.unpin(self.current_page_id, False)
            self.current_leaf = None
            self.page_iterator = None

    def mark(self) -> None:
        self._marked_page_id = PageId(self.current_page_id.get())
        if self.page_iterator is not None:
            self._marked_slot = self.page_iterator.get_slot_no()

    def reset(self) -> None:
        if self._marked_page_id is None:
            raise RuntimeError("reset() before mark()")
        if self.current_leaf is not None:
            self.buffer.unpin(self.current_page_id, False)
        self.current_page_id = PageId(self._marked_page_id.get())
        self._open_current_leaf()
        if self.page_iterator is not None:
            self.page_iterator.set_slot(self._marked_slot)

    # ---------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------

    def _open_current_leaf(self) -> None:
        page = self.buffer.get_page(self.current_page_id)
        self.current_leaf = IndexLeafPage(page, self.schema, self.index_column)
        self.page_iterator = DataPageIterator(self.current_leaf, self.schema)

    def _advance_to_next_leaf(self) -> None:
        next_pid = self.current_leaf.get_next_page()
        self.buffer.unpin(self.current_page_id, False)
        self.current_leaf = None
        self.page_iterator = None
        if next_pid.is_valid():
            self.current_page_id = next_pid
            self._open_current_leaf()
        else:
            self.current_page_id = PageId()  # invalid - done
