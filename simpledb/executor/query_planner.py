"""
Query Planner - creates logical and execution plans for queries.
"""

from typing import List, Any
from simpledb.main.database_manager import DatabaseManager
from simpledb.parser.query import Query
from simpledb.access.read.access_iterator import AccessIterator
from simpledb.executor.projection.projection import Projection
from simpledb.executor.limit.limit import Limit
from simpledb.executor.ordering import InMemoryOrderBy
from simpledb.executor.filter.filter import Filter
from simpledb.executor.filter.equals import Equals
from simpledb.executor.filter.range import GreaterThanEquals, GreaterThan, LessThanEquals, LessThan
from simpledb.executor.filter.not_modifier import NotModifier
from simpledb.parser.filter_args import Comparison
from simpledb.executor.join.nested_loop_join import NestedLoopJoin
from simpledb.executor.index_scan import IndexScan


class LogicalPlanNode:
    """Represents a node in the logical query plan."""

    def __init__(self, operation: str, **kwargs):
        self.operation = operation
        self.kwargs = kwargs
        self.children: List['LogicalPlanNode'] = []

    def add_child(self, child: 'LogicalPlanNode'):
        self.children.append(child)

    def __str__(self):
        return f"{self.operation}({', '.join(f'{k}={v}' for k, v in self.kwargs.items())})"


class QueryPlanner:
    """Creates logical and execution plans for database queries."""

    def __init__(self, dbms: DatabaseManager):
        self.dbms = dbms

    def create_logical_plan(self, query: Query) -> LogicalPlanNode:
        """
        Create a logical plan tree from a parsed query.

        The logical plan represents the operations that need to be performed
        in a tree structure, starting from the leaves (data access) and working
        up to the final result (projection/limit).

        Note: so far, only a single join is supported...
        """
        # Start with the base table access
        root = LogicalPlanNode("access", table_name=query.get_table_name())

        # Add join if present
        if query.has_join_arguments():
            join_args = query.get_join_args()
            join_node = LogicalPlanNode("join", join_condition=join_args)
            join_node.add_child(root)
            join_node.add_child(LogicalPlanNode("access", table_name=join_args.get_join_table()))
            root = join_node

        # Add filters according to WHERE clause
        if query.has_filter_arguments():
            for filter_args in query.get_filter_args():
                filter_node = LogicalPlanNode("filter", filter_condition=filter_args)
                filter_node.add_child(root)
                root = filter_node

        # Add ordering
        if query.has_orderby_clause():
            order_node = LogicalPlanNode("order_by", columns=query.get_orderby_columns())
            order_node.add_child(root)
            root = order_node

        # Add projection
        if query.get_projected_columns():
            project_node = LogicalPlanNode("project", columns=query.get_projected_columns())
            project_node.add_child(root)
            root = project_node

        # Add limit
        if query.has_limit_clause():
            limit_node = LogicalPlanNode("limit", count=query.get_limit())
            limit_node.add_child(root)
            root = limit_node

        return root

    def create_execution_plan(self, logical_plan: LogicalPlanNode) -> AccessIterator:
        """
        Create an execution plan from a logical plan.

        This recursively walks the logical plan tree and creates the
        corresponding iterator pipeline.

        Option 4 adds a small pre-pass `_inject_index_scan` that rewrites
        Filter(pred) -> Access(T) subtrees into a single AccessViaIndex(T,
        pred) node whenever T is index-organised on the predicate's
        column. That lets _build_iterator emit an IndexScan instead of a
        full heap scan + in-memory Filter.
        """
        rewritten = self._inject_index_scan(logical_plan)
        return self._build_iterator(rewritten)

    # ------------------------------------------------------------------
    # Option 4: rewrite Filter(Access(T)) -> AccessViaIndex(T, pred)
    # ------------------------------------------------------------------

    def _inject_index_scan(self, node: LogicalPlanNode) -> LogicalPlanNode:
        """Recursively rewrite index-friendly filter subtrees.

        Pattern matched:
            filter(pred) -> access(T)
        where catalog.is_indexed(T) is true AND pred.get_column() is T's
        indexed column.

        The rewritten node is LogicalPlanNode("access_via_index",
        table_name=T, filter_condition=pred), and no filter node above
        it — the IndexScan applies the predicate itself via range
        bounds.
        """
        # Recurse first so children are rewritten bottom-up.
        new_children = [self._inject_index_scan(c) for c in node.children]
        node.children = new_children

        if (
            node.operation == "filter"
            and len(node.children) == 1
            and node.children[0].operation == "access"
        ):
            access_node = node.children[0]
            table_name = access_node.kwargs["table_name"]
            catalog = self.dbms.get_catalog()
            if catalog.is_indexed(table_name):
                spec = catalog.get_index_spec(table_name)
                filter_args = node.kwargs["filter_condition"]
                if filter_args.get_column().lower() == spec.column.lower():
                    replacement = LogicalPlanNode(
                        "access_via_index",
                        table_name=table_name,
                        filter_condition=filter_args,
                    )
                    return replacement
        return node

    def _build_iterator(self, node: LogicalPlanNode) -> AccessIterator:
        """Recursively build the iterator pipeline from a logical plan node."""
        if node.operation == "access":
            # Base table access — polymorphic over heap / index tables.
            # We still fall back to a heap file here so that non-indexed
            # tables (or indexed tables without a predicate push-down)
            # behave exactly as before.
            catalog = self.dbms.get_catalog()
            if catalog.is_indexed(node.kwargs["table_name"]):
                table = self.dbms.get_index_file(node.kwargs["table_name"])
            else:
                table = self.dbms.get_heap_file(node.kwargs["table_name"])
            return table.iterator()

        elif node.operation == "access_via_index":
            idx_file = self.dbms.get_index_file(node.kwargs["table_name"])
            return IndexScan(idx_file, node.kwargs["filter_condition"])

        elif node.operation == "join":
            # Join operation
            left_iterator = self._build_iterator(node.children[0])
            right_iterator = self._build_iterator(node.children[1])
            # Use nested loop join by default
            return NestedLoopJoin(left_iterator, right_iterator, node.kwargs["join_condition"])

        elif node.operation == "filter":
            # Filter operation according to WHERE clause
            child_iterator = self._build_iterator(node.children[0])
            return QueryPlanner.filter_where(child_iterator, node.kwargs["filter_condition"])

        elif node.operation == "order_by":
            # Order by operation
            child_iterator = self._build_iterator(node.children[0])
            return InMemoryOrderBy(child_iterator, node.kwargs["columns"])

        elif node.operation == "project":
            # Projection operation
            child_iterator = self._build_iterator(node.children[0])
            return Projection(child_iterator, *node.kwargs["columns"])

        elif node.operation == "limit":
            # Limit operation
            child_iterator = self._build_iterator(node.children[0])
            return Limit(child_iterator, node.kwargs["count"])

        else:
            raise ValueError(f"Unknown operation: {node.operation}")

    @staticmethod
    def filter_where(query_iter, filter_args):
        """
        Applies the filter condition described by where_arg to the iterator rows, and returns an iterator over this
        pipelined view.

        You will need to implement the rest of the WHERE clause comparison signs. Currently we can only check if a column
        is equal. Have a look at the signs you need to implement in FilterArgs, and look at the filters that are available
        in Range and NotModifier classes
        """
        schema = query_iter.get_schema()
        # Gets the column name of the where clause
        column = filter_args.get_column()
        # Obtains the where value in the appropriate type to use for filtering (i.e. we need to convert the string
        # "10.9" to a (double)'10.9' so we can compare our records
        value = schema.get_field_type_by_name(column).parse_type(filter_args.get_value())
        # Applies the right where filter
        comparison = filter_args.get_comparison()
        if comparison == Comparison.EQUAL:
            return Filter(query_iter, column, Equals(value))
        elif comparison == Comparison.NOT_EQUAL:
            return Filter(query_iter, column, NotModifier(Equals(value)))
        elif comparison == Comparison.GEQ:
            return Filter(query_iter, column, GreaterThanEquals(value))
        elif comparison == Comparison.GREATER:
            return Filter(query_iter, column, GreaterThan(value))
        elif comparison == Comparison.LEQ:
            return Filter(query_iter, column, LessThanEquals(value))
        elif comparison == Comparison.LESS:
            return Filter(query_iter, column, LessThan(value))
        else:
            return query_iter