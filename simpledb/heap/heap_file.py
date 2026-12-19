"""
HeapFile - a collection of unordered pages containing tuples.
"""

from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.heap.page_id import PageId
from simpledb.heap.heap_page import HeapPage
from simpledb.buffer.buffer_manager import BufferManager, BufferAccessException
from simpledb.disk.header_page import HeaderPage
from simpledb.main.database_constants import DatabaseConstants
import time
import random


class HeapFile:
    """Represents a collection of unordered pages containing tuples.
    
    A heap file is the simplest storage structure where tuples are stored
    without any particular order. Pages are linked together in a chain.
    Supports both persistent storage (with a table name) and temporary storage.
    """

    def __init__(self, schema: TupleDesc, relation_name: str = None, buffer_manager: BufferManager = None):
        """Initialize a HeapFile.
        
        Args:
            schema: Tuple descriptor defining the structure of stored tuples
            relation_name: Name of the table (None for temporary files)
            buffer_manager: Buffer manager for page I/O operations
        """
        self.schema = schema
        self.buffer = buffer_manager
        self.relation_name = relation_name
        self.first_page_id = None
        
        if relation_name is not None and buffer_manager is not None:
            # Persistent HeapFile - look up existing or create new
            self.first_page_id = HeaderPage.find_catalog_entry(buffer_manager, relation_name)
            if not self.first_page_id.is_valid():
                # Create new heap file
                self.first_page_id = buffer_manager.get_new_page()
                HeaderPage.insert_catalog_entry(buffer_manager, relation_name, self.first_page_id)
                first_page = HeapPage(buffer_manager.get_page(self.first_page_id), schema)
                first_page.initialise(relation_name)
                buffer_manager.unpin(self.first_page_id, True)
        else:
            # Temporary HeapFile - generate unique name
            ts = str(int(time.time() * 1000))  # Timestamp
            rnd = str(100 + (int(random.random() * 100) % 100))  # Random suffix
            self.relation_name = "tmp" + ts[-min(DatabaseConstants.MAX_TABLE_NAME_LENGTH + 6, len(ts)):]
            self.first_page_id = buffer_manager.get_new_page()
            first_page = HeapPage(buffer_manager.get_page(self.first_page_id), schema)
            first_page.initialise(self.relation_name)
            buffer_manager.unpin(self.first_page_id, True)

    def iterator(self):
        """Get an iterator for reading all tuples in this heap file.
        
        Returns:
            HeapFileIterator that yields tuples from all pages in the file
        """
        from simpledb.access.read.heap_file_iterator import HeapFileIterator
        return HeapFileIterator(self.buffer, self.first_page_id, self.schema)

    def inserter(self):
        """Get an inserter for adding new tuples to this heap file.
        
        Returns:
            HeapFileInserter that can write new tuples to the file
        """
        from simpledb.access.write.heap_file_inserter import HeapFileInserter
        return HeapFileInserter(self.buffer, self.first_page_id, self.schema)

    def get_schema(self) -> TupleDesc:
        """Get the schema of this heap file."""
        return self.schema

    def is_empty(self) -> bool:
        """Check if this heap file contains any tuples.
        
        Returns:
            True if file is empty (no tuples), False otherwise
        """
        if self.first_page_id is None or self.first_page_id.get() == DatabaseConstants.INVALID_PAGE_ID:
            return True
        else:
            # Check if first page has any records
            first_page = HeapPage(self.buffer.get_page(self.first_page_id), self.schema)
            records_on_1st_pg = first_page.get_record_count()
            self.buffer.unpin(self.first_page_id, False)
            return records_on_1st_pg == 0

    def print_stats(self) -> str:
        """Get debugging information about this heap file.
        
        Returns:
            String containing file statistics for debugging
        """
        return f"Relation {self.relation_name}, firstPageId {self.first_page_id.get()}, schema {hash(self.schema)}"
