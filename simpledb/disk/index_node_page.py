"""
Index Node Page - an internal (non-leaf) page of a clustered B+ tree.

Holds routing entries of the form (separator_key, child_page_id) kept in
ascending key order. find_child maps a search key to the page id of the
subtree it belongs to.
"""

from simpledb.disk.slotted_page import SlottedPage
from simpledb.disk.page import Page
from simpledb.heap.page_id import PageId
from simpledb.main.catalog.type import Type
from simpledb.main.database_constants import DatabaseConstants


class IndexNodePage(SlottedPage):
    """Internal B+ tree node.

    Layout per slot entry:
        [key bytes (Type.get_len())] [child PageId (4 bytes)]
    Slots are kept in ascending key order; find_child does a linear scan
    over the directory. Linear (rather than binary) is fine because the
    slot directory is small (fan-out on a 1024-byte page with INTEGER
    keys is ~100, and routing is cheap at the buffer-manager level).
    """

    def __init__(self, page: Page = None, key_type: Type = None):
        if page is None:
            super().__init__()
        else:
            self.data = page.get_data()
        self.key_type = key_type

    def initialise(self, relation_name: str) -> None:
        """Initialise as an empty internal node with INDEX_NODE_TYPE tag."""
        super().initialise(DatabaseConstants.INDEX_NODE_TYPE)
        self.set_schema_name(relation_name)

    def get_routing_entry(self, slot_id: int):
        """Read the (separator_key, child_page_id) entry stored at slot_id."""
        offset = self.get_slot_offset(slot_id)
        key = self._read_key(offset)
        child_pid = PageId(self.get_integer_value(offset + self.key_type.get_len()))
        return key, child_pid

    def insert_routing_entry(self, key, child_page_id: PageId) -> bool:
        """Insert (key, child_page_id), keeping the slot directory sorted.

        Returns True on success, False when the node is full (caller
        splits and tries again).
        """
        slot_id = self._find_slot_ge(key)
        entry_size = self.key_type.get_len() + PageId.SIZE
        try:
            self.allocate_slot_at(slot_id, entry_size)
        except OverflowError:
            return False
        offset = self.get_slot_offset(slot_id)
        self._write_key(key, offset)
        self.set_integer_value(child_page_id.get(), offset + self.key_type.get_len())
        return True

    def find_child(self, search_key) -> PageId:
        """Return the child PageId for the subtree containing `search_key`.

        Interpretation of the routing entries: slot i stores the separator
        key S_i and the page id P_i of the subtree containing keys whose
        values satisfy S_i <= key < S_{i+1}. Slot 0 stores the leftmost
        child (its separator is the smallest possible key; in practice,
        the smallest key that has ever been inserted on the right of the
        leftmost leaf).
        """
        n = self.get_num_slots()
        if n == 0:
            raise RuntimeError("find_child called on an empty node page")
        # Return the largest slot whose separator key is <= search_key.
        # Linear scan is fine for small fan-out.
        target = 0
        for i in range(n):
            key_i, _ = self.get_routing_entry(i)
            if self._compare(key_i, search_key) <= 0:
                target = i
            else:
                break
        _, child_pid = self.get_routing_entry(target)
        return child_pid

    def split(self, buffer_manager, sibling_page_id):
        """Move the upper half of this node's routing entries to a sibling.

        Returns (pushed_up_key, sibling_page_id). Unlike a leaf split,
        the pushed-up key is REMOVED from both halves and inserted into
        the parent — the classic internal-node B+ tree split.
        """
        sibling = IndexNodePage(
            buffer_manager.get_page(sibling_page_id),
            self.key_type,
        )
        sibling.initialise(self.get_schema_name())

        n = self.get_num_slots()
        mid = n // 2
        # The entry at slot `mid` is what bubbles up. Its child pointer
        # becomes the leftmost pointer of the right sibling, which in our
        # layout means we insert it as sibling's slot 0 with the same key.
        pushed_key, pushed_child = self.get_routing_entry(mid)

        # Copy slot mid .. n-1 into sibling (keeping the pushed entry at
        # the bottom). The pushed key stays on the sibling because slot 0
        # of each node represents its leftmost child pointer.
        for i in range(mid, n):
            k, pid = self.get_routing_entry(i)
            if not sibling.insert_routing_entry(k, pid):
                raise RuntimeError("Sibling overflow during node split")

        # Re-materialise the left half to reclaim the freed space.
        kept = [self.get_routing_entry(i) for i in range(0, mid)]
        self.initialise(self.get_schema_name())
        for k, pid in kept:
            if not self.insert_routing_entry(k, pid):
                raise RuntimeError("Unexpected overflow re-populating left node")

        buffer_manager.unpin(sibling_page_id, True)
        return pushed_key, sibling_page_id

    # ---------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------

    def _find_slot_ge(self, key) -> int:
        """Return the slot index at which `key` should be inserted."""
        n = self.get_num_slots()
        for i in range(n):
            k_i, _ = self.get_routing_entry(i)
            if self._compare(k_i, key) >= 0:
                return i
        return n

    def _write_key(self, key, offset: int) -> None:
        if self.key_type == Type.INTEGER:
            self.set_integer_value(key, offset)
        elif self.key_type == Type.DOUBLE:
            self.set_double_value(key, offset)
        elif self.key_type == Type.STRING:
            self.set_string_value(key, offset)
        elif self.key_type == Type.BOOLEAN:
            self.set_boolean_value(key, offset)
        else:
            raise ValueError(f"Unsupported index key type: {self.key_type}")

    def _read_key(self, offset: int):
        if self.key_type == Type.INTEGER:
            return self.get_integer_value(offset)
        if self.key_type == Type.DOUBLE:
            return self.get_double_value(offset)
        if self.key_type == Type.STRING:
            return self.get_string_value(offset)
        if self.key_type == Type.BOOLEAN:
            return self.get_boolean_value(offset)
        raise ValueError(f"Unsupported index key type: {self.key_type}")

    @staticmethod
    def _compare(a, b) -> int:
        if a < b:
            return -1
        if a > b:
            return 1
        return 0
