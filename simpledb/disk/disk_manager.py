"""
Disk Manager for the database.
"""

import os
from simpledb.main.database_constants import DatabaseConstants
from simpledb.heap.page_id import PageId
from simpledb.disk.page import Page
from simpledb.disk.header_page import HeaderPage


class DiskManager:
    """Manages persistent storage of database pages on disk.
    
    Handles low-level file operations including reading/writing pages,
    allocating new pages, and managing the database file structure.
    Provides the interface between the buffer pool and physical storage.
    """

    def __init__(self, db_name: str, num_pages: int = 1, tmp_file = None):
        """Open or create a database file.
        
        Args:
            db_name: Name of the database file
            num_pages: Initial number of pages to allocate if creating new file
            tmp_file: Optional temporary file handle for in-memory databases
        """
        self.db_name = db_name
        self.num_pages = 0
        self.page_accesses = 0  # Counter for disk I/O operations

        # Check if file exists or is already opened as temp file
        if tmp_file is not None:
            self.db_file = tmp_file  # Use provided temp file
        else:
            file_exists = os.path.exists(db_name)
            # Open existing file in read/write mode, or create new one
            self.db_file = open(db_name, 'r+b' if file_exists else 'w+b')
        
        self._initialise(num_pages)

    def _initialise(self, num_pages: int) -> None:
        """Initialize the database file structure.
        
        If file is empty, creates header page and allocates initial space.
        Otherwise, determines the current number of pages based on file size.
        
        Args:
            num_pages: Number of pages to allocate for new files
        """
        self.db_file.seek(0, 2)  # Seek to end to check file size
        file_size = self.db_file.tell()
        
        if file_size == 0:
            # New file - initialize with header page
            self.num_pages = num_pages
            hpage = HeaderPage()
            hpage.initialise()
            self._write_page(PageId(DatabaseConstants.FIRST_PAGE_ID), hpage)
            # Extend file to allocate space for all pages
            self.db_file.seek(num_pages * DatabaseConstants.PAGE_SIZE - 1)
            self.db_file.write(b'\0')  # Write null byte to extend file
        
        # Calculate actual number of pages based on file size
        self.db_file.seek(0, 2)
        self.num_pages = self.db_file.tell() // DatabaseConstants.PAGE_SIZE
        self.page_accesses = 0

    def reset(self) -> None:
        """Reset the database file to empty state.
        
        Closes current file, deletes it, and creates a new empty file.
        Used for testing and database reinitialization.
        """
        try:
            self.db_file.close()
        except:
            pass  # Ignore errors during cleanup
        
        if os.path.exists(self.db_name):
            os.remove(self.db_name)
        
        # Create new empty database file
        self.db_file = open(self.db_name, 'w+b')
        self._initialise(1)

    def get_num_pages(self) -> int:
        """Get the number of pages in the database."""
        return self.num_pages

    def allocate_page(self) -> PageId:
        """Allocate a new page in the database file.
        
        Extends the file by one page and returns the new page ID.
        The actual page space is allocated but not initialized.
        
        Returns:
            PageId of the newly allocated page
        """
        page_id = PageId(self.num_pages)
        self.num_pages += 1
        return page_id

    def deallocate_page(self, page_id: PageId) -> None:
        """Deallocate a page, marking it as invalid.
        
        Note: This doesn't actually free space in the file, just marks
        the page as invalid in the header. The space can be reused.
        
        Args:
            page_id: ID of the page to deallocate
        """
        hpage = HeaderPage()
        try:
            self._read_page(page_id, hpage)
            hpage.set_num_pointers(DatabaseConstants.INVALID_PAGE_ID)
            self._write_page(page_id, hpage)
            page_id.set(DatabaseConstants.INVALID_PAGE_ID)
        except:
            pass  # Page may not exist or be already invalid

    def read_page(self, page_id: PageId, page: Page) -> None:
        """Read the page from disk."""
        assert page_id.is_valid() and page_id.get() < self.num_pages
        self._read_page(page_id, page)

    def _read_page(self, page_id: PageId, page: Page) -> None:
        """Internal method to read a page from disk.
        
        Seeks to the correct position in the file and reads PAGE_SIZE bytes.
        Updates the page access counter for performance monitoring.
        
        Args:
            page_id: ID of the page to read
            page: Page object to store the read data
        """
        self.db_file.seek(page_id.get() * DatabaseConstants.PAGE_SIZE)
        data = self.db_file.read(DatabaseConstants.PAGE_SIZE)
        if len(data) == DatabaseConstants.PAGE_SIZE:
            page.set_data(data)
        self.page_accesses += 1

    def write_page(self, page_id: PageId, page: Page) -> None:
        """Write the page to disk."""
        assert page_id.is_valid() and page_id.get() < self.num_pages
        self._write_page(page_id, page)

    def _write_page(self, page_id: PageId, page: Page) -> None:
        """Internal method to write a page to disk.
        
        Seeks to the correct position and writes the page data.
        Flushes to ensure data is physically written to disk.
        Updates the page access counter for performance monitoring.
        
        Args:
            page_id: ID of the page to write
            page: Page object containing the data to write
        """
        self.db_file.seek(page_id.get() * DatabaseConstants.PAGE_SIZE)
        self.db_file.write(page.get_data())
        self.db_file.flush()  # Ensure data is written to disk
        self.page_accesses += 1

    def get_page_accesses(self) -> int:
        """Get the total number of disk I/O operations performed.
        
        Useful for performance monitoring and debugging.
        
        Returns:
            Number of disk read/write operations
        """
        return self.page_accesses

    def __del__(self):
        """Destructor to ensure database file is properly closed.
        
        Called when DiskManager object is garbage collected.
        Ensures file handle is released even if close() wasn't called.
        """
        if hasattr(self, 'db_file'):
            try:
                self.db_file.close()
            except:
                pass  # Ignore errors during cleanup
