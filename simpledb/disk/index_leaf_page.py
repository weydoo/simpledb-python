"""
Index Leaf Page - a leaf page of a clustered B+ tree index.

Stores full tuples in sorted order on the indexed key column, with slot
entries kept in key order so range scans can be answered by walking the
leaf sibling chain.
"""

from simpledb.disk.data_page import DataPage
from simpledb.disk.page import Page
from simpledb.heap.tuple import Tuple
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.main.catalog.type import Type
from simpledb.main.database_constants import DatabaseConstants


class IndexLeafPage(DataPage):
    """A clustered B+ tree leaf page.

    Structurally identical to a DataPage: the tuple is marshalled by the
    inherited DataPage._write / _read routines. The invariant added by
    this subclass is that slot i holds a tuple whose key column value is
    <= the key value held by slot i+1 (ties allowed).
    """

    def __init__(self, page: Page = None, schema: TupleDesc = None, index_column: str = None):
        """Construct a leaf view over an existing Page buffer.

        The same pattern as HeapPage: when handed a buffered Page we alias
        its byte array rather than calling super().__init__() so writes are
        visible through the buffer frame.
        """
        if page is None:
            super().__init__()
        else:
            self.data = page.get_data()
        self.schema = schema
        self.index_column = index_column
        self._key_idx = (
            schema.get_index_from_name(index_column)
            if (schema is not None and index_column is not None)
            else -1
        )

    def initialise(self, relation_name: str) -> None:
        """Initialise as an empty leaf page with the INDEX_LEAF_TYPE tag."""
        # Reuse SlottedPage.initialise directly to set the correct page-type
        # tag rather than DataPage.initialise (which would stamp DATA_PAGE_TYPE).
        super(DataPage, self).initialise(DatabaseConstants.INDEX_LEAF_TYPE)
        self.set_schema_name(relation_name)

    def iterator(self):
        """Return a page-local iterator over the leaf's tuples.

        The returned DataPageIterator yields tuples in slot order, which is
        key order because insert_sorted keeps the slot directory sorted.
        """
        from simpledb.access.read.data_page_iterator import DataPageIterator
        return DataPageIterator(self, self.schema)

    def key_at(self, slot_id: int):
        """Return the key column value stored at slot_id."""
        tmp = Tuple(self.schema)
        self.get_record(slot_id, tmp)
        return tmp.get_column(self._key_idx)

    def find_first_ge(self, key) -> int:
        """Return the smallest slot index whose key is >= `key`.

        If every key on the page is smaller than `key`, returns
        get_record_count() (one past the last slot). Runs in O(log n) via
        binary search over the slot directory.
        """
        lo, hi = 0, self.get_record_count()
        while lo < hi:
            mid = (lo + hi) // 2
            if self._compare(self.key_at(mid), key) < 0:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def insert_sorted(self, record: Tuple) -> bool:
        """Insert `record` preserving ascending order on the key column.

        Returns True on success, False if the page is too full for the
        record (caller should split the leaf and retry).
        """
        key = record.get_column(self._key_idx)
        slot_id = self.find_first_ge(key)
        record_size = record.get_schema().get_max_tuple_length()
        try:
            self.allocate_slot_at(slot_id, record_size)
        except OverflowError:
            return False
        offset = self.get_slot_offset(slot_id)
        self._write(record, offset)
        return True

    def split(self, buffer_manager, sibling_page_id):
        """Move the upper half of this leaf's records into sibling_page_id.

        Returns the key that must be pushed up to the parent (the first key
        of the new sibling leaf). Maintains the leaf sibling chain by
        linking this.next -> sibling -> old_next.
        """
        sibling = IndexLeafPage(
            buffer_manager.get_page(sibling_page_id),
            self.schema,
            self.index_column,
        )
        sibling.initialise(self.get_schema_name())
        # Preserve the sibling chain: new sibling points at current's next.
        sibling.set_next_page(self.get_next_page())

        num = self.get_record_count()
        mid = num // 2  # left half keeps [0..mid), right half gets [mid..num)
        moved_tuples = []
        for slot in range(mid, num):
            t = Tuple(self.schema)
            self.get_record(slot, t)
            moved_tuples.append(t)
        for t in moved_tuples:
            if not sibling.insert_sorted(t):
                raise RuntimeError("Sibling overflow during leaf split")

        # Rebuild the left half on this page so the freed space is reclaimed.
        kept_tuples = []
        for slot in range(0, mid):
            t = Tuple(self.schema)
            self.get_record(slot, t)
            kept_tuples.append(t)
        self.initialise(self.get_schema_name())
        # Restore our sibling link to point at the new sibling.
        self.set_next_page(sibling_page_id)
        for t in kept_tuples:
            if not self.insert_sorted(t):
                raise RuntimeError("Unexpected overflow re-populating left leaf")

        pushed_up_key = sibling.key_at(0)
        buffer_manager.unpin(sibling_page_id, True)
        return pushed_up_key

    def _compare(self, a, b) -> int:
        """Compare two key values, returning -1 / 0 / 1."""
        if a < b:
            return -1
        if a > b:
            return 1
        return 0
