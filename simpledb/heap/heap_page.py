"""
Heap Page class representing a page full of records.
"""

from simpledb.disk.data_page import DataPage
from simpledb.disk.page import Page
from simpledb.main.catalog.tuple_desc import TupleDesc


class HeapPage(DataPage):
    """Represents a heap file page containing database tuples.
    
    A heap page stores tuples in a slotted page format where each
    tuple is stored at a specific offset and referenced by a slot.
    Extends DataPage to provide heap-specific functionality.
    """

    def __init__(self, page: Page, schema: TupleDesc):
        """Initialize a HeapPage.
        
        Args:
            page: The underlying Page object containing raw data
            schema: Tuple descriptor defining structure of stored tuples
        """
        self.data = page.get_data()
        self.schema = schema

    def iterator(self):
        """Get an iterator for reading tuples from this page.
        
        Returns:
            DataPageIterator that yields tuples stored on this page
        """
        from simpledb.access.read.data_page_iterator import DataPageIterator
        return DataPageIterator(self, self.schema)
