"""
Buffer Frame representing a slot in the buffer pool.
"""

from simpledb.disk.page import Page
from simpledb.heap.page_id import PageId


class BufferFrameDirtyException(Exception):
    """Raised when trying to replace a dirty frame."""
    pass


class AllBufferFramesPinnedException(Exception):
    """Raised when all buffer frames are pinned."""
    pass


class BufferFrame:
    """Represents a single frame in the buffer pool.
    
    Each buffer frame contains one database page and tracks metadata
    including dirty flag (whether page was modified) and pin count
    (number of active users preventing eviction).
    """

    def __init__(self):
        """Initialize an empty buffer frame."""
        self.content = Page()  # The actual page data
        self.page_id = PageId()  # ID of the page stored in this frame
        self.is_dirty_flag = False  # True if page was modified
        self.pinned = 0  # Number of users preventing eviction

    def is_empty(self) -> bool:
        """Check if this frame contains a valid page.
        
        Returns:
            True if frame is empty (no valid page loaded), False otherwise
        """
        return not self.page_id.is_valid()

    def is_dirty(self) -> bool:
        """Check whether the current frame is dirty."""
        return self.is_dirty_flag

    def set_dirty(self, is_dirty: bool) -> None:
        """Mark the current frame as dirty."""
        self.is_dirty_flag = is_dirty

    def is_pinned(self) -> bool:
        """Check whether the current frame is pinned."""
        return self.pinned > 0

    def pin(self) -> None:
        """Pin this frame to prevent it from being evicted.
        
        Increments the pin count. A frame can only be chosen for replacement
        when its pin count is 0. Each pin() call must be matched with unpin().
        """
        self.pinned += 1

    def unpin(self) -> None:
        """Unpin this frame, allowing it to be evicted.
        
        Decrements the pin count. When count reaches 0, the frame becomes
        eligible for replacement. Does nothing if frame is not pinned.
        """
        if self.is_pinned():
            self.pinned -= 1

    def contains(self, pid: PageId) -> bool:
        """Check if this frame contains the specified page.
        
        Args:
            pid: Page ID to check for
            
        Returns:
            True if this frame contains the given page, False otherwise
        """
        return self.page_id == pid

    def get_page_id(self) -> PageId:
        """Get the PageId of this frame."""
        return PageId(self.page_id.get())

    def get_page(self) -> Page:
        """Get the page stored in this frame.
        
        Automatically pins the frame to prevent eviction while the page
        is being used. Caller must call unpin() when done with the page.
        
        Returns:
            The Page object stored in this frame
        """
        self.pin()  # Pin to prevent eviction while in use
        return self.content

    def set_page(self, pid: PageId, page: Page) -> None:
        """Store a new page in this frame.
        
        Replaces the current page content with a new page. Can only be
        called if the current page is not dirty (unwritten modifications).
        
        Args:
            pid: ID of the page to store
            page: Page data to store
            
        Raises:
            BufferFrameDirtyException: If current page is dirty
        """
        if self.is_dirty():
            raise BufferFrameDirtyException()
        self.content.copy(page)  # Copy page data
        self.page_id.set(pid.get())  # Set page ID
        self.pinned = 0  # Reset pin count
        self.is_dirty_flag = False  # Mark as clean
