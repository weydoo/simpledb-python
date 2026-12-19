"""
IndexScan - physical operator that replaces Filter(Access(T)) when T is
index-organised and the predicate targets the indexed column.

It dispatches to the underlying IndexFile's iterators based on the kind
of comparison:

  =  / !=  -> equality lookup via a one-key range scan; != degrades to a
              full leaf scan + in-memory !=-filter.
  < / <= / > / >=  -> bounded range scan.

This wrapper keeps the decision logic out of QueryPlanner and presents
the same AccessIterator contract the planner expects under an access
node.
"""

from simpledb.access.read.access_iterator import AccessIterator
from simpledb.executor.filter.equals import Equals
from simpledb.executor.filter.filter import Filter
from simpledb.executor.filter.not_modifier import NotModifier
from simpledb.heap.tuple import Tuple
from simpledb.main.catalog.tuple_desc import TupleDesc
from simpledb.parser.filter_args import Comparison


class IndexScan(AccessIterator):
    """Pipelined range/equality scan over a clustered B+ tree."""

    def __init__(self, index_file, filter_args):
        self.index_file = index_file
        self.filter_args = filter_args
        self.schema = index_file.schema

        column = filter_args.get_column()
        comparison = filter_args.get_comparison()
        raw_value = filter_args.get_value()
        value = self.schema.get_field_type_by_name(column).parse_type(raw_value)

        self._underlying = self._build_underlying(comparison, value)

    # ---------------------------------------------------------------------
    # AccessIterator delegation
    # ---------------------------------------------------------------------

    def __next__(self) -> Tuple:
        return self._underlying.__next__()

    def has_next(self) -> bool:
        return self._underlying.has_next()

    def get_schema(self) -> TupleDesc:
        return self.schema

    def close(self) -> None:
        self._underlying.close()

    def mark(self) -> None:
        self._underlying.mark()

    def reset(self) -> None:
        self._underlying.reset()

    # ---------------------------------------------------------------------
    # Dispatch
    # ---------------------------------------------------------------------

    def _build_underlying(self, comparison: Comparison, value):
        if comparison == Comparison.EQUAL:
            return self.index_file.range_iterator(
                low=value, low_inclusive=True, high=value, high_inclusive=True
            )
        if comparison == Comparison.GEQ:
            return self.index_file.range_iterator(low=value, low_inclusive=True)
        if comparison == Comparison.GREATER:
            return self.index_file.range_iterator(low=value, low_inclusive=False)
        if comparison == Comparison.LEQ:
            return self.index_file.range_iterator(high=value, high_inclusive=True)
        if comparison == Comparison.LESS:
            return self.index_file.range_iterator(high=value, high_inclusive=False)
        if comparison == Comparison.NOT_EQUAL:
            # !=: no efficient range push-down; do a full scan and filter out
            # matches in memory. Still benefits from the clustered layout's
            # ordered iteration.
            full_scan = self.index_file.iterator()
            return Filter(full_scan, self.filter_args.get_column(), NotModifier(Equals(value)))
        raise ValueError(f"Unsupported comparison for IndexScan: {comparison}")
