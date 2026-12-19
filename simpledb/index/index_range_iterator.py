"""
IndexRangeIterator - bounded range scan over a clustered B+ tree.

Descends from the root once, seeks to the first leaf slot whose key is
>= `low` (if given) or to the leftmost slot otherwise, and then walks
the leaf sibling chain while emitting tuples whose key is still within
the upper bound. Supports inclusive / exclusive bounds on either side,
and either bound can be None (open-ended).

Equality lookups reduce to a two-sided inclusive range with low == high.
"""

from simpledb.access.read.access_iterator import AccessIterator
from simpledb.access.read.data_page_iterator import DataPageIterator
from simpledb.buffer.buffer_manager import BufferAccessException
from simpledb.disk.index_leaf_page import IndexLeafPage
from simpledb.heap.page_id import PageId
from simpledb.heap.tuple import Tuple
from simpledb.main.catalog.tuple_desc import TupleDesc


class IndexRangeIterator(AccessIterator):
    """Iterator that emits tuples whose key lies in [low, high]."""

    def __init__(
        self,
        index_file,
        low=None,
        low_inclusive: bool = True,
        high=None,
        high_inclusive: bool = True,
    ):
        self.index_file = index_file
        self.buffer = index_file.buffer
        self.schema = index_file.schema
        self.index_column = index_file.index_column
        self._key_idx = index_file.index_column_idx

        self.low = low
        self.low_inclusive = low_inclusive
        self.high = high
        self.high_inclusive = high_inclusive

        self.current_page_id = None
        self.current_leaf = None
        self.page_iterator = None
        self._next_tuple = None
        self._exhausted = False

        self._marked_page_id = None
        self._marked_slot = 0

        self._seek_start()
        self.mark()

    # ---------------------------------------------------------------------
    # AccessIterator
    # ---------------------------------------------------------------------

    def has_next(self) -> bool:
        if self._exhausted:
            return False
        if self._next_tuple is not None:
            return True
        self._fetch_next()
        return self._next_tuple is not None

    def __next__(self) -> Tuple:
        if not self.has_next():
            raise StopIteration()
        t = self._next_tuple
        self._next_tuple = None
        return t

    def get_schema(self) -> TupleDesc:
        return self.schema

    def close(self) -> None:
        if self.current_leaf is not None:
            self.buffer.unpin(self.current_page_id, False)
            self.current_leaf = None
            self.page_iterator = None

    def mark(self) -> None:
        if self.current_page_id is not None:
            self._marked_page_id = PageId(self.current_page_id.get())
            self._marked_slot = (
                self.page_iterator.get_slot_no() if self.page_iterator else 0
            )

    def reset(self) -> None:
        if self._marked_page_id is None:
            raise RuntimeError("reset() before mark()")
        if self.current_leaf is not None:
            self.buffer.unpin(self.current_page_id, False)
        self.current_page_id = PageId(self._marked_page_id.get())
        self._open_current_leaf()
        if self.page_iterator is not None:
            self.page_iterator.set_slot(self._marked_slot)
        self._next_tuple = None
        self._exhausted = False

    # ---------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------

    def _seek_start(self) -> None:
        """Position the iterator at the first candidate tuple."""
        if self.low is not None:
            start_pid = self.index_file.descend_to_leaf(self.low)
        else:
            start_pid = self.index_file.descend_to_leftmost_leaf()

        self.current_page_id = PageId(start_pid.get())
        try:
            self._open_current_leaf()
        except BufferAccessException:
            self._exhausted = True
            return

        if self.low is not None:
            start_slot = self.current_leaf.find_first_ge(self.low)
            if not self.low_inclusive:
                # skip entries exactly equal to low
                while (
                    start_slot < self.current_leaf.get_record_count()
                    and self.current_leaf.key_at(start_slot) == self.low
                ):
                    start_slot += 1
            self.page_iterator.set_slot(start_slot)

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
            self.current_page_id = PageId(next_pid.get())
            self._open_current_leaf()
        else:
            self.current_page_id = PageId()
            self._exhausted = True

    def _fetch_next(self) -> None:
        """Advance until we find a tuple inside the range or run out."""
        while not self._exhausted:
            if self.page_iterator is None or not self.page_iterator.has_next():
                if self.current_page_id is None or not self.current_page_id.is_valid():
                    self._exhausted = True
                    return
                try:
                    self._advance_to_next_leaf()
                except BufferAccessException:
                    self._exhausted = True
                    return
                if self._exhausted:
                    return
                continue
            candidate = self.page_iterator.__next__()
            key = candidate.get_column(self._key_idx)
            if self.high is not None:
                if self.high_inclusive:
                    if key > self.high:
                        self._exhausted = True
                        self.close()
                        return
                else:
                    if key >= self.high:
                        self._exhausted = True
                        self.close()
                        return
            self._next_tuple = candidate
            return
