# DATA3404 Assignment 1 – SimpleDB Extension

## Chosen Option

**Option 4: Integrated Index Structure**

---

## Overview

Our project extends the SimpleDB database engine by implementing an integrated **clustered B+ Tree index structure** that stores table data directly within the index and integrates with the query processing pipeline.
check
The implementation enables efficient query execution by replacing full table scans with index-based scans when applicable.

---

## Features Implemented

* Integrated index structure for storing and retrieving table data
* Support for indexed access based on predicate conditions
* Integration with query planner to automatically select index scans
* Compatibility with existing SimpleDB architecture (iterator-based execution model)
* Unit tests covering index functionality and edge cases
* Performance evaluation comparing index scans vs full table scans

---

## Project Structure

* `simpledb/` – core database engine (modified to support indexing)
* `simpledb/index/` – index implementation
* `tests/` – unit tests for index functionality and overall system
* `requirements.txt` – dependencies

---

## Setup Instructions

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Run the Database Demo

```bash
python -B -m simpledb.run.demo
```

---

## Running Tests

### Run all tests

```bash
pytest
```

### Run tests with coverage

```bash
pytest --cov
```
The project achieves:
- 100/100 tests passed
- 87% total test coverage

---

## Using the Index

The index is automatically used by the query planner when:

* A predicate is applied on an indexed column
* The query can be optimized using index access

Example:

```sql
SELECT * FROM Students WHERE id = '123';
```

If an index exists on `id`, the system will use an **IndexScan** instead of a full table scan.

---

## Assumptions and Limitations

* Index currently supports **equality-based predicates**
* Only one index per table is assumed
* No support for transaction management or recovery (consistent with SimpleDB design)
* Performance improvements depend on dataset size and query selectivity

---

## Performance Note

Index-based queries reduce page accesses compared to full table scans.
This was verified using BufferManager statistics during testing.

---

## Academic Integrity & AI Usage

* All code was written by the project group with help from ClaudeAI. Nothing was copied from external sources.
* genAI tools were used for planning and debugging assistance, as documented in the report
* The implementation follows the existing SimpleDB design principles and integrates cleanly with its architecture
