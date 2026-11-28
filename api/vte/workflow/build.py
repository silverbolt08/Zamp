"""The stage graph: a straight line through the Phase 2 stages."""
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from vte.models import Stage
from vte.workflow.nodes import (
    NodeFn,
    consistency_node,
    decision_node,
    extraction_node,
    format_node,
    graph_node,
    intake_node,
)
from vte.workflow.state import RunState

STAGE_NODES: list[tuple[Stage, NodeFn]] = [
    (Stage.intake, intake_node),
    (Stage.extraction, extraction_node),
    (Stage.format, format_node),
    (Stage.consistency, consistency_node),
    (Stage.graph, graph_node),  # later stages go before graph: it stays last
    (Stage.decision, decision_node),
]


def node_name(stage: Stage) -> str:
    # Graph node names must not collide with state keys (e.g. "decision").
    return f"{stage.value}_stage"


def build_graph(checkpointer) -> CompiledStateGraph:
    builder = StateGraph(RunState)
    prev = START
    for stage, fn in STAGE_NODES:
        builder.add_node(node_name(stage), fn)
        builder.add_edge(prev, node_name(stage))
        prev = node_name(stage)
    builder.add_edge(prev, END)
    return builder.compile(checkpointer=checkpointer)
