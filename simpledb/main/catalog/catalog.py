"""
Catalog for storing database schemas.
"""

from typing import Dict, NamedTuple, Optional
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.main.catalog.type import Type


class IndexSpec(NamedTuple):
    """Sidecar record describing the integrated index attached to a table.

    Stored alongside the TupleDesc in Catalog when a relation is
    index-organised. The planner reads this to decide whether a
    predicate on the table can be pushed into an IndexScan.
    """

    column: str
    key_type: Type


class Catalog:
    """Stores the schemas for the database."""
    """Currently just stores the Schema in-memory, does not write it to disk"""

    def __init__(self):
        """Initialize the Catalog."""
        self.schemas: Dict[str, TupleDesc] = {}
        self.index_specs: Dict[str, IndexSpec] = {}

    def add_schema(self, schema: TupleDesc, name: str) -> None:
        """Store a schema definition in the Catalog."""
        if name not in self.schemas:
            self.schemas[name.capitalize()] = schema
        else:
            raise RuntimeError("Schema Already Exists")

    def read_schema(self, name: str) -> TupleDesc:
        """Get the schema associated with the given name."""
        return self.schemas.get(name.capitalize())

    def find_name_of_schema(self, schema: TupleDesc) -> str:
        """Find the name of the given schema."""
        for name, s in self.schemas.items():
            if s == schema:
                return name
        return "_NO_SCHEMA_FOUND_"

    def print_schemas(self) -> None:
        """Print all schemas in the Catalog."""
        if not self.schemas:
            print("No schemas in catalog.")
            return

        print("Tables in Catalog:")
        for name, schema in self.schemas.items():
            marker = ""
            spec = self.index_specs.get(name)
            if spec is not None:
                marker = f"  [indexed on {spec.column}]"
            print(f" {name}: {schema.str()}{marker}")

    # ------------------------------------------------------------------
    # Option 4: annotations for index-organised tables
    # ------------------------------------------------------------------

    def mark_indexed(self, name: str, column: str) -> None:
        """Mark `name` as an index-organised table keyed on `column`.

        The schema for `name` must already have been registered via
        add_schema(). The indexed column's Type is looked up from the
        schema so it can be used later for key comparisons / encoding.
        """
        key = name.capitalize()
        schema = self.schemas.get(key)
        if schema is None:
            raise RuntimeError(f"Cannot index unknown table {name!r}")
        if not schema.has_field(column):
            raise RuntimeError(f"Table {name!r} has no column {column!r}")
        key_type = schema.get_field_type_by_name(column)
        self.index_specs[key] = IndexSpec(column=column, key_type=key_type)

    def is_indexed(self, name: str) -> bool:
        """Is the given table index-organised?"""
        return name.capitalize() in self.index_specs

    def get_index_spec(self, name: str) -> Optional[IndexSpec]:
        """Return the IndexSpec for `name`, or None if not indexed."""
        return self.index_specs.get(name.capitalize())
