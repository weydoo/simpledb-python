"""
Page class representing a PAGE_SIZE page in the database.
"""

import struct
from simpledb.main.database_constants import DatabaseConstants


class Page:
    """Represents a fixed-size database page.
    
    A page is the basic unit of I/O in the database system.
    Each page contains PAGE_SIZE bytes of raw data that can store
    different types of database structures (tuples, indexes, headers, etc.).
    Provides methods for reading/writing different data types at specific offsets.
    """
    """self.data stores the page's actual data as bytearray"""

    def __init__(self, data: bytes = None):
        """Create a new page.
        
        Args:
            data: Optional initial data for the page. If None, creates empty page.
                  Must be exactly PAGE_SIZE bytes if provided.
        """
        if data is None:
            # Create empty page filled with zeros
            self.data = bytearray(DatabaseConstants.PAGE_SIZE)
        else:
            self.set_data(data)

    def set_data(self, data: bytearray) -> None:
        """Set the page data.
        
        Args:
            data: Byte array containing page data. Must be exactly PAGE_SIZE bytes.
            
        Raises:
            AssertionError: If data length is not PAGE_SIZE
        """
        if len(data) != DatabaseConstants.PAGE_SIZE:
            raise AssertionError(f"Data length {len(data)} != PAGE_SIZE {DatabaseConstants.PAGE_SIZE}")
        self.data = data

    def get_data(self) -> bytearray:
        """Get the data byte array."""
        return self.data

    def copy(self, other: 'Page') -> None:
        """Copy the contents of another page into this one."""
        self.data = bytearray(other.data)

    def get_boolean_value(self, offset: int) -> bool:
        """Get the boolean value at the offset."""
        return self.data[offset] != 0

    def set_boolean_value(self, value: bool, offset: int) -> None:
        """Set the boolean value at the offset."""
        self.data[offset] = 1 if value else 0

    def get_string_value(self, offset: int) -> str:
        """Read a string value from the page at the given offset.
        
        Strings are stored with a 2-byte length prefix followed by ASCII characters.
        
        Args:
            offset: Byte offset within the page to read from
            
        Returns:
            The string value stored at the offset
        """
        length = struct.unpack_from('>H', self.data, offset)[0]  # Read 2-byte length
        start = offset + 2  # String data starts after length
        end = start + length
        return self.data[start:end].decode('ascii')

    def set_string_value(self, value: str, offset: int) -> None:
        """Write a string value to the page at the given offset.
        
        Stores string with 2-byte length prefix followed by ASCII characters.
        String must fit within remaining page space.
        
        Args:
            value: String value to store
            offset: Byte offset within the page to write to
        """
        value_bytes = value.encode('ascii')
        length = len(value_bytes)
        struct.pack_into('>H', self.data, offset, length)  # Write 2-byte length
        self.data[offset + 2:offset + 2 + length] = value_bytes  # Write string data

    def get_double_value(self, offset: int) -> float:
        """Read a double-precision floating point value from the page.
        
        Args:
            offset: Byte offset within the page to read from
            
        Returns:
            The double value stored at the offset
        """
        return struct.unpack_from('>d', self.data, offset)[0]  # Big-endian double

    def set_double_value(self, value: float, offset: int) -> None:
        """Write a double-precision floating point value to the page.
        
        Args:
            value: Double value to store
            offset: Byte offset within the page to write to
        """
        struct.pack_into('>d', self.data, offset, value)  # Big-endian double

    def get_integer_value(self, offset: int) -> int:
        """Read a 32-bit integer value from the page.
        
        Args:
            offset: Byte offset within the page to read from
            
        Returns:
            The integer value stored at the offset
        """
        return struct.unpack_from('>i', self.data, offset)[0]  # Big-endian int

    def set_integer_value(self, value: int, offset: int) -> None:
        """Write a 32-bit integer value to the page.
        
        Args:
            value: Integer value to store
            offset: Byte offset within the page to write to
        """
        struct.pack_into('>i', self.data, offset, value)  # Big-endian int

    def get_short_value(self, offset: int) -> int:
        """Read a 16-bit short integer value from the page.
        
        Args:
            offset: Byte offset within the page to read from
            
        Returns:
            The short value stored at the offset
        """
        return struct.unpack_from('>H', self.data, offset)[0]  # Big-endian short

    def set_short_value(self, value: int, offset: int) -> None:
        """Write a 16-bit short integer value to the page.
        
        Args:
            value: Short value to store (0-65535)
            offset: Byte offset within the page to write to
        """
        struct.pack_into('>H', self.data, offset, value)  # Big-endian short
