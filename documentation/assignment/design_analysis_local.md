# Option 4 — Integrated Index Structure: Local Implementation Reference

Personal working map for implementing Option 4 (Very High) of the DATA3404
programming assignment. The paired `design_analysis_cowork.txt` in this
folder is the broader prose brief; this file is the hands-on reference used
while writing code — every section cites concrete files and line numbers
against the current `main` branch.

---

## 1. Orientation cheatsheet

| Concern                        | Existing file                                                    | Why it matters to us |
| ------------------------------ | ---------------------------------------------------------------- | -------------------- |
| Page-type constants            | `simpledb/main/database_constants.py:24-25`                      | `INDEX_NODE_TYPE=2`, `INDEX_LEAF_TYPE=3` already reserved. |
| Slotted page format            | `simpledb/disk/slotted_page.py:14-22,117-142`                    | Header layout + `allocate_slot` we inherit. |
| Record marshaling              | `simpledb/disk/data_page.py:51-91`                               | `_write` / `_read` we inherit for leaf records. |
| Page chain iteration           | `simpledb/access/read/data_file_iterator.py:33-81`               | Template for `IndexLeafScanIterator`. |
| Heap baseline                  | `simpledb/heap/heap_file.py:15-71`                               | Template for `IndexFile`. |
| Access insert pattern          | `simpledb/access/write/heap_file_inserter.py:26-56`              | Template for `IndexFileInserter` (replace "append" with "sorted insert + split"). |
| Planner hook                   | `simpledb/executor/query_planner.py:103-138`                     | Where the access-via-index branch goes. |
| Predicate interface            | `simpledb/executor/filter/filter.py:20-51`                       | `should_stop_searching` enables short-circuit on sorted leaf input. |
| Range predicate has `sorted_data` flag | `simpledb/executor/filter/range.py:22-31`                | Already plumbed — we just need to flip it when reading from the index. |
| Catalog name → first-page      | `simpledb/disk/header_page.py:25-47`                             | Extend `add_entry` (stretch goal: persist storage kind). |
| Buffer stats for evaluation    | `simpledb/buffer/buffer_manager.py:121-141`                      | `print_stats`, `get_page_accesses`, `get_cache_hits`. |

`PageId.SIZE == 4` (`simpledb/heap/page_id.py:11`). Key type sizes from
`Type.get_len()` at `simpledb/main/catalog/type.py:17-28`:
STRING = 2 + 14 = 16 B, INTEGER = 4 B, DOUBLE = 8 B, BOOLEAN = 1 B.

---

## 2. New files to create (with sketch signatures)

### 2.1  `simpledb/disk/index_leaf_page.py`

Extend `DataPage`. Same record layout as a heap page, plus a sorted-insert
invariant on `index_column`.

```python
class IndexLeafPage(DataPage):
    def initialise(self, relation_name: str, index_column_idx: int) -> None:
        super().initialise(relation_name)
        self.set_version_type(DatabaseConstants.INDEX_LEAF_TYPE)
        self._index_column_idx = index_column_idx

    # ---- read-side ----
    def find_first_ge(self, key, schema) -> int:
        """Binary search slot directory; return first slot whose
        key >= `key`, or get_record_count() if none."""

    def key_at(self, slot: int, schema) -> Any:
        t = Tuple(schema)
        self.get_record(slot, t)
        return t.get_column(self._index_column_idx)

    # ---- write-side ----
    def insert_sorted(self, record: Tuple, schema) -> bool:
        """Insert keeping records sorted by the indexed key column.
        Returns False if there is not enough free space (caller splits)."""

    def split(self, buffer_manager, sibling_page_id) -> Any:
        """Move upper half of records to `sibling_page_id`; update
        next_page links; return first key of the new sibling."""
```

Key implementation notes:
- The slotted-page physical layout interleaves slot-dir growing up and
  records growing down; to "insert at slot k" means physically writing
  the tuple at `free_end - record_size` then memmove the slot array
  from slot k..n one position right. The raw `allocate_slot` in
  `slotted_page.py:125-142` does not currently do that; we need a new
  helper on `SlottedPage` or a local private `_shift_slot_dir(k)`.
- Do NOT change `SlottedPage.allocate_slot` — existing heap page code
  and `test_slotted_page.py` rely on its append-only semantics. Add a
  separate `allocate_slot_at(slot_id, record_size)` method, or do the
  shifting inside `IndexLeafPage.insert_sorted`.

### 2.2  `simpledb/disk/index_node_page.py`

New `SlottedPage` subclass. Slot payload = `(key_bytes, child_page_id)`.

```python
class IndexNodePage(SlottedPage):
    ENTRY_SIZE_CACHE = {}  # Type -> size, filled once per key type

    def initialise(self, relation_name: str, key_type: Type) -> None:
        super().initialise(DatabaseConstants.INDEX_NODE_TYPE)
        self.set_schema_name(relation_name)
        self._key_type = key_type

    def insert_routing_entry(self, key, child_page_id: PageId) -> bool: ...
    def get_routing_entry(self, slot: int) -> Tuple[Any, PageId]: ...
    def find_child(self, search_key) -> PageId:
        """Largest slot i with separator_key <= search_key; follow that
        child. Returns the leftmost child if search_key < all."""

    def split(self, buffer_manager, sibling_page_id) -> Any:
        """Move upper half of routing entries to sibling; return the
        key that is PUSHED UP into the parent (not copied, removed)."""
```

### 2.3  `simpledb/index/index_file.py` (new package)

```python
class IndexFile:
    def __init__(self, schema: TupleDesc, relation_name: str,
                 buffer_manager: BufferManager, index_column: str,
                 root_page_id: PageId = None):
        self.schema = schema
        self.buffer = buffer_manager
        self.relation_name = relation_name
        self.index_column = index_column
        self.key_type = schema.get_field_type_by_name(index_column)
        self.index_column_idx = schema.get_index_from_name(index_column)
        self.root_page_id = root_page_id  # may be None for fresh index

    # ---- construction -------------------------------------------------
    @classmethod
    def create(cls, schema, relation_name, buffer_manager, index_column):
        """Allocate first leaf as root, register in catalog header page,
        return IndexFile."""

    # ---- iterator protocol (mirrors HeapFile) -------------------------
    def iterator(self) -> 'IndexLeafScanIterator': ...
    def range_iterator(self, low, low_incl, high, high_incl) \
            -> 'IndexRangeIterator': ...
    def inserter(self) -> 'IndexFileInserter': ...

    def get_schema(self) -> TupleDesc: return self.schema
    def is_empty(self) -> bool: ...
    def print_stats(self) -> str: ...
```

Point of style: we mirror `HeapFile` exactly so the planner can treat the
two polymorphically. The class is intentionally **not** a subclass of
HeapFile — composition is clearer and avoids leaking heap assumptions.

### 2.4  `simpledb/index/index_file_iterator.py`, `index_range_iterator.py`

`IndexLeafScanIterator` walks the leaf sibling chain end-to-end.
Equivalent to `HeapFileIterator` but ignores internal nodes entirely.
Delegates slot iteration to `DataPageIterator` on each leaf.

`IndexRangeIterator`:
1. Descend from root using `IndexNodePage.find_child` until a leaf.
2. On that leaf, binary-search `find_first_ge(low)`; remember slot.
3. Yield tuples while `(row[key] [op] high)` holds; when the slot
   directory is exhausted, follow `next_page` to the sibling leaf and
   continue until the upper bound is crossed (use
   `Range.should_stop_searching` semantics — once the key is past the
   range we stop).
4. mark()/reset() capture `(leaf_page_id, slot)`.

### 2.5  `simpledb/access/write/index_file_inserter.py`

Classic B+ tree insert:
1. Descend from root, push every visited node PageId onto a stack.
2. At the target leaf, call `insert_sorted`.
3. If it returns False, allocate a sibling leaf via
   `buffer_manager.get_new_page`, call `leaf.split`, get `pushed_key`.
4. Pop parent from the stack; call `parent.insert_routing_entry`.
5. If parent overflows, split it and repeat up the stack.
6. If the root splits, allocate a new root node, set its two children
   to (old_root, new_sibling), store the pushed key, and update
   `IndexFile.root_page_id` (and the pointer stored in the catalog
   header-page entry so full restart is possible).

### 2.6  `simpledb/executor/index_scan.py`

```python
class IndexScan(AccessIterator):
    """Physical operator that the planner emits INSTEAD OF Filter(Access).
       Takes the already-resolved IndexFile and a predicate, chooses the
       right underlying iterator (range / equality / full scan) and
       re-exports the AccessIterator protocol."""
```

Rationale for a separate class (rather than just returning a
`IndexRangeIterator` directly): the planner also needs to handle `!=`
(full leaf scan + in-memory filter) and equality (range with
low==high==key, both inclusive). Centralising the decision keeps
`QueryPlanner` tidy.

---

## 3. Files to modify

### 3.1  `simpledb/main/catalog/catalog.py`

Add a dict parallel to `self.schemas`:

```python
self.index_specs: Dict[str, IndexSpec] = {}

class IndexSpec(NamedTuple):
    column: str
    key_type: Type
    root_header_page_id: PageId  # persistent pointer to the *IndexFile header*
```

Methods to add: `mark_indexed(name, column, key_type, root_hdr_pid)`,
`is_indexed(name)`, `get_index_spec(name)`.

Keep `add_schema` and `read_schema` untouched — tests at
`tests/test_main/test_database_manager.py` depend on today's shape.

### 3.2  `simpledb/main/database_manager.py:104-111`

Add:

```python
def get_index_file(self, name: str) -> 'IndexFile':
    schema = self.catalog.read_schema(name)
    spec   = self.catalog.get_index_spec(name)
    return IndexFile(schema, name, self.bm, spec.column, spec.root_header_page_id)

def get_table(self, name: str):
    """Polymorphic source: returns whichever access structure the
    catalog records for this table."""
    return (self.get_index_file(name) if self.catalog.is_indexed(name)
            else self.get_heap_file(name))
```

No existing caller of `get_heap_file` changes.

### 3.3  `simpledb/executor/query_planner.py`

Two edits:

(a) In `create_execution_plan` (line 89), run
`logical_plan = self._inject_index_scan(logical_plan)` first.

(b) Add:

```python
def _inject_index_scan(self, node: LogicalPlanNode) -> LogicalPlanNode:
    """Rewrite Filter(pred) → Access(T) into a single
    AccessViaIndex(T, pred) when T is index-organised and pred targets
    the indexed column. Recursive on children."""
```

(c) In `_build_iterator` (line 103), add:

```python
elif node.operation == "access_via_index":
    idx_file = self.dbms.get_index_file(node.kwargs["table_name"])
    return IndexScan(idx_file, node.kwargs["predicate"])
```

(d) The existing "access" branch still uses `get_heap_file`; that keeps
all pre-existing tests green.

### 3.4  `simpledb/disk/header_page.py` (stretch goal — persistence)

Extend `add_entry` to write an extra storage-kind byte after the 4-byte
page id, and `get_entry` to read it. Only bother if time allows; for
assignment purposes the schema + IndexSpec are declared at boot time in
`auctiondb.py` / `demo.py` anyway, so the in-memory catalog is enough.

### 3.5  `tests/performance/auctiondb.py:49-62`

Right after `catalog.add_schema(..., "Items")`:

```python
catalog.mark_indexed("Items", column="iid",
                     key_type=Type.INTEGER,
                     root_header_page_id=<allocated at first insert>)
```

And load Items via `dbms.get_index_file("Items").inserter()` (or the
`bulk_load` classmethod).

### 3.6  `simpledb/run/demo.py`

Add a tiny second schema to prove the index path end-to-end:

```python
products_schema = TupleDesc().add_integer("pid").add_string("name").add_double("price")
dbms.get_catalog().add_schema(products_schema, "Products")
dbms.get_catalog().mark_indexed("Products", "pid", Type.INTEGER, ...)
```

---

## 4. Tricky details / gotchas

- **Slotted sort-order insert.** `SlottedPage.allocate_slot` is
  append-only (`slotted_page.py:125-142`). Index leaf inserts have to
  physically reorder slot entries without moving the stored records.
  Either (a) add a new helper `insert_slot_at(slot_id, record_size)`
  that shifts the slot directory right by one entry and places the
  record bytes at `free_end - record_size`, or (b) keep records in
  physical write order but maintain a second "logical order" array of
  slot numbers inside the page. Option (a) is simpler for persistence
  and matches standard textbook slotted-page indexes; go with (a).

- **`HeapPage.__init__` shadows `DataPage.__init__`.** See
  `simpledb/heap/heap_page.py:13-16` — it wires `self.data` / `self.schema`
  directly and does NOT call `super().__init__`. Our `IndexLeafPage`
  must follow the same pattern so it is constructed identically from a
  buffer-manager `Page` (and not lose the `Page.data` aliasing).

- **Pin/unpin discipline.** Every `buffer.get_page(pid)` pins; forget
  to `buffer.unpin(pid, is_dirty)` and frames leak. Model every method
  after `HeapFileInserter.insert` (`heap_file_inserter.py:30-55`) —
  unpin on each branch. The insert descent pins all nodes on the path;
  unpin them in reverse order after propagation completes.

- **Root identification.** The catalog stores the PageId of an
  "index header page" that we allocate once on creation and never
  move. Its only content is the current root PageId. This makes root
  splits cheap — we rewrite a single field in a stable page rather
  than re-registering the table in the catalog.

- **mark() / reset() on IndexRangeIterator.** Needed if an index table
  is the right-hand side of a nested-loop join (see
  `executor/join/nested_loop_join.py:43-48`). Snapshot
  `(current_leaf_pid, slot_no, upper_bound_state)`. Fast to implement;
  do it first time we wire JOIN tests over an indexed table.

- **Fan-out sanity check.** With INTEGER keys:
  leaf entry = record_size ≈ 100 B ⇒ ≈ 9 records per 1024 B page.
  internal entry = 4 B key + 4 B PageId + 2 B slot ⇒ 976 / 10 ≈ 97 entries.
  100 000 rows ⇒ ≈ 11 112 leaves ⇒ internal level 1 ≈ 114 pages ⇒
  internal level 2 ≈ 2 pages ⇒ depth 4. Fits easily within the
  32-frame buffer during a descent.

- **STRING keys.** Keep them fixed-length per `Type.get_len()` (16 B
  including the length prefix). Comparisons use the same
  `_compare_strings` helper that `Range` already defines
  (`executor/filter/range.py:69-77`). Do not try to store
  variable-length keys — this would require redesigning the slotted
  layout.

---

## 5. Test layout to create

```
tests/
├── test_disk/
│   ├── test_index_leaf_page.py   (NEW)
│   └── test_index_node_page.py   (NEW)
├── test_index/                   (NEW dir)
│   ├── __init__.py
│   ├── test_index_file.py
│   └── test_index_file_iterator.py
├── test_executor/
│   └── test_index_query.py       (NEW — planner integration)
└── performance/
    └── index_benchmark.py        (NEW — harness for evaluation)
```

Test setup mirrors existing style: `tempfile.NamedTemporaryFile(suffix='.db')`
+ `DatabaseManager(temp_path)` + add_schema + populate. Example at
`tests/test_executor/test_query_planner.py:19-34`.

Coverage: `pip install coverage` (add to `requirements.txt` ONLY if the
rubric requires — otherwise leave dependencies untouched), then
`coverage run -m unittest discover -s tests -p "test_*.py"; coverage report -m`.

---

## 6. Implementation order (mirrors cowork.txt §6)

1. `IndexLeafPage` + its tests.
2. `IndexNodePage` + its tests.
3. `IndexFile` shell, lookup, equality, range; tests over a temp DB.
4. `IndexFileInserter` with leaf split, then node split, then root
   split; extend tests for multi-level trees (push row count until a
   root split is forced).
5. `Catalog` extension + `DatabaseManager.get_table` + regression
   tests that every existing `test_*.py` still passes.
6. Planner `_inject_index_scan` + `access_via_index` branch +
   integration tests.
7. `tests/performance/index_benchmark.py`, run it, tabulate the
   results for the report.
8. `README-ASSIGNMENT.md` + feed `design_analysis_cowork.txt` to cowork
   to produce the polished 4-page design doc.

---

## 7. How to run things (remember for every commit)

```bash
# full unit-test run
python3 -B -m unittest discover -s tests -p "test_*.py" -v

# targeted during B+ tree work
python3 -B -m unittest tests.test_disk.test_index_leaf_page -v
python3 -B -m unittest tests.test_index.test_index_file -v

# interactive REPL with the index demo
python3 -B -m simpledb.run.demo

# larger benchmark
python3 -B -m tests.performance.index_benchmark -d tests/performance/benchmark.db
```

---

## 8. Pitfalls I’m likely to hit (self-reminders)

- Forgetting that `Page.set_short_value` interprets the 2-byte field as
  UNSIGNED (`>H`) — a PageId stored into a short field will silently
  truncate. Use `set_integer_value` (`>i`) for anything holding a
  PageId. See `simpledb/disk/page.py:64-78`.
- `SlottedPage.get_schema_name()` relies on the length prefix at
  `NAME_LENGTH_POS` — ALWAYS initialise via `set_schema_name` before
  reading, or a newly-zeroed page will claim its name is `""` of
  length 0 and break alignment calculations.
- The existing `allocate_slot` includes `SLOT_ENTRY_SIZE` in its
  free-space check ONLY when a brand-new slot id is needed; our
  "insert at slot k with shift" path must also account for that
  2-byte growth of the slot directory to avoid clobbering the last
  record.
- `HeapPageIterator.has_next` uses `get_record_count()` which === 
  `get_num_slots()` — since we reorder slots on sorted-insert and do
  not leave "tombstones", leaf full-scan stays correct for free.
- `QueryPlanner.filter_where` is a static method that constructs the
  filter iterators — do not touch it; instead, bypass it by not
  emitting a `filter` logical node when we inject an
  `access_via_index` node.
