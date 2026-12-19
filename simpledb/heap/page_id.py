"""
Page ID representation.
Identifies a page on disk.
"""

from simpledb.main.database_constants import DatabaseConstants


class PageId:
    """Represents a unique identifier for a database page.
    
    Each page in the database has a unique integer ID that allows
    it to be located on disk. Page IDs are used throughout the
    system to reference specific pages for reading, writing, and linking.
    """
    SIZE = 4  # Size in bytes to store a page ID (32-bit integer)
    
    def __init__(self, page_id: int = None):
        """Initialize a PageId.
        
        Args:
            page_id: Optional integer ID for the page. If None, creates invalid ID.
        """
        if page_id is None:
            self.page_id = DatabaseConstants.INVALID_PAGE_ID
        else:
            self.page_id = page_id

    def is_valid(self) -> bool:
        """Check if this PageId represents a valid page.
        
        Invalid page IDs are used to indicate null references or
        deallocated pages.
        
        Returns:
            True if this is a valid page ID, False if invalid
        """
        return self.page_id != DatabaseConstants.INVALID_PAGE_ID

    def get(self) -> int:
        """Get the integer value of this PageId.
        
        Returns:
            The integer page ID
        """
        return self.page_id

    def set(self, value: int) -> None:
        """Set the integer value of this PageId.
        
        Args:
            value: New integer page ID to set
        """
        self.page_id = value

    def __eq__(self, other) -> bool:
        """Check if two PageIds are equal.
        
        Args:
            other: Another object to compare with
            
        Returns:
            True if both objects are PageIds with same value, False otherwise
        """
        if not isinstance(other, PageId):
            return False
        return self.page_id == other.page_id

    def __hash__(self) -> int:
        """Get hash value for use in dictionaries and sets.
        
        Returns:
            Hash of the integer page ID
        """
        return hash(self.page_id)

    def __str__(self) -> str:
        """Get string representation of this PageId.
        
        Returns:
            String in format "PageId(<value>)"
        """
        return f"PageId({self.page_id})"

    def __repr__(self) -> str:
        """String representation for debugging."""
        return self.__str__()
