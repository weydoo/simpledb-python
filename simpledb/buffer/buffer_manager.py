"""
Buffer Manager for the database.
"""

from typing import List
from simpledb.disk.disk_manager import DiskManager
from simpledb.disk.page import Page
from simpledb.heap.page_id import PageId
from simpledb.buffer.buffer_frame import BufferFrame
from simpledb.buffer.replacement.replacer import Replacer


class BufferAccessException(Exception):
    """Raised when buffer access fails."""
    pass


class BufferManager:
    """Buffer Manager for the database."""

    def __init__(self, max_frames: int, replacer: Replacer, disk_manager: DiskManager):
        """Initialize the BufferManager.
        
        Args:
            max_frames: Maximum number of buffer frames in the pool
            replacer: Buffer replacement policy (e.g., Random, LRU)
            disk_manager: Disk manager for reading/writing pages
        """
        self.replacer = replacer
        self.max_frames = max_frames
        self.frames: List[BufferFrame] = []  # Buffer pool containing frames
        self.cache_hits = 0  # Number of times page was found in buffer
        self.disk_manager = disk_manager
        self.page_accesses = 0  # Total number of page requests

    def get_page(self, page_id: PageId) -> Page:
        """Get a page from the buffer pool.
        
        Implements buffer pool management with cache hit/miss handling.
        If page is in buffer (cache hit), returns it and updates replacement policy.
        If not in buffer (cache miss), finds a victim frame and loads page from disk.
        
        Args:
            page_id: ID of the page to retrieve
            
        Returns:
            Page object containing the requested data
        """
        self.page_accesses += 1
        found = self._find_frame_by_page_id(page_id)
        
        # Cache hit - page found in buffer pool
        if found is not None:
            self.replacer.notify(self.frames, found)  # Update replacement policy
            self.cache_hits += 1
            return found.get_page()
        
        # Cache miss - need to load page from disk
        frame = self._get_buffer_frame()  # Get victim frame
        self._replace_frame_in_buffer(page_id, frame)  # Load page into frame
        return frame.get_page()

    def _replace_frame_in_buffer(self, page_id: PageId, current: BufferFrame) -> None:
        """Replace the contents of a buffer frame with a new page.
        
        If the current frame is dirty (modified), writes it to disk first.
        Then reads the requested page from disk into the frame.
        
        Args:
            page_id: ID of the page to load into the frame
            current: Buffer frame to be replaced
        """
        if current.is_dirty():
            self.flush_page(current)  # Write dirty page to disk
        
        replacement = Page()
        try:
            self.disk_manager.read_page(page_id, replacement)  # Read from disk
            current.set_page(page_id, replacement)  # Load into frame
        except Exception as e:
            raise BufferAccessException(str(e))
        
        self.replacer.notify(self.frames, current)  # Update replacement policy

    def flush_dirty(self) -> int:
        """Flush all dirty frames in the buffer pool to disk.
        
        Called during shutdown or checkpoint to ensure all modified
        pages are written to persistent storage.
        
        Returns:
            Number of dirty pages that were flushed
        """
        flush_count = 0
        for frame in self.frames:
            if frame.is_dirty():
                self.flush_page(frame)
                flush_count += 1
        return flush_count

    def flush_page(self, frame: BufferFrame) -> None:
        """Write a page to disk."""
        try:
            self.disk_manager.write_page(frame.get_page_id(), frame.content)
        except Exception as e:
            raise BufferAccessException(str(e))
        frame.unpin()
        frame.set_dirty(False)

    def get_new_page(self) -> PageId:
        """Create a new page on disk."""
        return self.disk_manager.allocate_page()

    def get_total_disk_pages(self) -> int:
        """Get the total number of pages allocated on disk."""
        return self.disk_manager.get_num_pages()

    def pin(self, page_id: PageId) -> None:
        """Pin a page to prevent it from being evicted from the buffer.
        
        Pinning is used when a page is being actively used and should
        not be chosen as a replacement victim. Each pin must be matched
        with a corresponding unpin call.
        
        Args:
            page_id: ID of the page to pin
        """
        found = self._find_frame_by_page_id(page_id)
        if found is not None:
            found.pin()

    def mark_dirty(self, page_id: PageId) -> None:
        """Mark a page as dirty."""
        found = self._find_frame_by_page_id(page_id)
        if found is not None:
            found.set_dirty(True)

    def unpin(self, page_id: PageId, is_dirty: bool) -> None:
        """Unpin a page, allowing it to be evicted from the buffer.
        
        Decrements the pin count. When pin count reaches 0, the page
        becomes eligible for replacement. Optionally marks page as dirty.
        
        Args:
            page_id: ID of the page to unpin
            is_dirty: Whether the page was modified
        """
        found = self._find_frame_by_page_id(page_id)
        if found is not None:
            if is_dirty:
                found.set_dirty(True)
            found.unpin()

    def _find_frame_by_page_id(self, page_id: PageId) -> BufferFrame:
        """Find the frame containing the given page ID."""
        for frame in self.frames:
            if frame.contains(page_id):
                return frame
        return None

    def _get_buffer_frame(self) -> BufferFrame:
        """Get a buffer frame for page replacement.
        
        If buffer pool is not full, creates and returns a new frame.
        If full, uses the replacement policy to select a victim frame.
        
        Returns:
            Buffer frame that can be used for page replacement
        """
        if len(self.frames) < self.max_frames:
            # Buffer pool has space, create new frame
            frame = BufferFrame()
            self.frames.append(frame)
            return frame
        # Buffer pool is full, select victim using replacement policy
        return self.replacer.choose(self.frames)

    def get_cache_hits(self) -> int:
        """Get the number of cache hits."""
        return self.cache_hits

    def get_num_pinned(self) -> int:
        """Get the number of pinned pages."""
        return sum(1 for frame in self.frames if frame.is_pinned())

    def get_page_accesses(self) -> int:
        """Get the number of page accesses."""
        return self.page_accesses

    def get_cache_hit_ratio(self) -> float:
        """Calculate the cache hit ratio for performance monitoring.
        
        Returns:
            Ratio of cache hits to total page accesses (0.0 to 1.0)
        """
        if self.page_accesses == 0:
            return 0.0
        return self.cache_hits / self.page_accesses

    def print_stats(self):
        """Print buffer pool statistics for debugging and monitoring.
        
        Shows cache performance, number of pinned pages, and status
        of each frame (page ID, dirty flag, pin count).
        """
        bstatus = f"** Buffer Manager ({self.get_cache_hits()} cache hits, {self.get_page_accesses()} page accesses, {self.get_num_pinned()} pinned pages):\n" 
        for frame in self.frames:
            bstatus += f" {frame.get_page_id()}"
            if frame.is_dirty():
                bstatus += "*"  # Mark dirty pages
            if frame.is_pinned():
                bstatus += f"^{frame.pinned}"  # Show pin count
        print(bstatus)
