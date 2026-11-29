"""The workflow graph.

    intake -> extraction -> format -> consistency -> graph -> decision -> communication
    communication --PENDING_VENDOR--> await_vendor -> apply_vendor_reply -> intake (loop)
    communication --PENDING_STAFF---> END   (Task 24 inserts await_staff -> finalize here)
    communication --APPROVED/REJECTED--> END

Later stages (integrity, sanctions) go before graph, which stays the last checking stage.
`await_vendor` holds only the interrupt() (LangGraph re-runs an interrupted node from its
start on resume); events, messages and state changes happen in the neighbouring nodes.
"""
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from vte.models import Stage
from vte.workflow.nodes import (
    NodeFn,
    apply_vendor_reply_node,
    await_vendor_node,
    communication_node,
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
    (Stage.communication, communication_node),
]
AWAIT_VENDOR = "await_vendor"
APPLY_VENDOR_REPLY = "apply_vendor_reply"


def node_name(stage: Stage) -> str:
    # Graph node names must not collide with state keys (e.g. "decision").
    return f"{stage.value}_stage"


def route_after_communication(state: RunState) -> str:
    """Where a run goes once the decision is communicated (the Task 24 seam: PENDING_STAFF
    will route to await_staff instead of END)."""
    status = (state.get("decision") or {}).get("status")
    if status == "PENDING_VENDOR":
        return AWAIT_VENDOR
    return END


def build_graph(checkpointer) -> CompiledStateGraph:
    builder = StateGraph(RunState)
    prev = START
    for stage, fn in STAGE_NODES:
        builder.add_node(node_name(stage), fn)
        builder.add_edge(prev, node_name(stage))
        prev = node_name(stage)
    builder.add_node(AWAIT_VENDOR, await_vendor_node)
    builder.add_node(APPLY_VENDOR_REPLY, apply_vendor_reply_node)
    builder.add_conditional_edges(prev, route_after_communication,
                                  {AWAIT_VENDOR: AWAIT_VENDOR, END: END})
    builder.add_edge(AWAIT_VENDOR, APPLY_VENDOR_REPLY)
    builder.add_edge(APPLY_VENDOR_REPLY, node_name(Stage.intake))
    return builder.compile(checkpointer=checkpointer)
