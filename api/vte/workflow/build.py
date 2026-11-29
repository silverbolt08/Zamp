"""The workflow graph.

    intake -> extraction -> format -> consistency -> graph -> decision -> communication
    communication --PENDING_VENDOR--> await_vendor -> apply_vendor_reply -> intake (loop)
    communication --PENDING_STAFF---> await_staff -> finalize -> END
    communication --APPROVED/REJECTED--> finalize -> END

Later stages (integrity, sanctions) go before graph, which stays the last checking stage.
`await_vendor` and `await_staff` hold only the interrupt() (LangGraph re-runs an interrupted node from its
start on resume); events, messages and state changes happen in the neighbouring nodes.
"""
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from vte.models import Stage
from vte.workflow.nodes import (
    NodeFn,
    apply_vendor_reply_node,
    await_staff_node,
    await_vendor_node,
    communication_node,
    consistency_node,
    decision_node,
    extraction_node,
    finalize_node,
    format_node,
    graph_node,
    intake_node,
    integrity_node,
    sanctions_node,
)
from vte.workflow.state import RunState

STAGE_NODES: list[tuple[Stage, NodeFn]] = [
    (Stage.intake, intake_node),
    (Stage.extraction, extraction_node),
    (Stage.format, format_node),
    (Stage.consistency, consistency_node),
    (Stage.integrity, integrity_node),
    (Stage.sanctions, sanctions_node),
    (Stage.graph, graph_node),  # later stages go before graph: it stays last
    (Stage.decision, decision_node),
    (Stage.communication, communication_node),
]
AWAIT_VENDOR = "await_vendor"
APPLY_VENDOR_REPLY = "apply_vendor_reply"
AWAIT_STAFF = "await_staff"
FINALIZE = "finalize"


def node_name(stage: Stage) -> str:
    # Graph node names must not collide with state keys (e.g. "decision").
    return f"{stage.value}_stage"


def route_after_communication(state: RunState) -> str:
    """Where a run goes once the decision is communicated: wait for the vendor, wait for
    staff, or finish (a rule-made APPROVED / REJECTED)."""
    status = (state.get("decision") or {}).get("status")
    if status == "PENDING_VENDOR":
        return AWAIT_VENDOR
    if status == "PENDING_STAFF":
        return AWAIT_STAFF
    return FINALIZE


def build_graph(checkpointer) -> CompiledStateGraph:
    builder = StateGraph(RunState)
    prev = START
    for stage, fn in STAGE_NODES:
        builder.add_node(node_name(stage), fn)
        builder.add_edge(prev, node_name(stage))
        prev = node_name(stage)
    builder.add_node(AWAIT_VENDOR, await_vendor_node)
    builder.add_node(APPLY_VENDOR_REPLY, apply_vendor_reply_node)
    builder.add_node(AWAIT_STAFF, await_staff_node)
    builder.add_node(FINALIZE, finalize_node)
    builder.add_conditional_edges(prev, route_after_communication, {
        AWAIT_VENDOR: AWAIT_VENDOR, AWAIT_STAFF: AWAIT_STAFF, FINALIZE: FINALIZE})
    builder.add_edge(AWAIT_VENDOR, APPLY_VENDOR_REPLY)
    builder.add_edge(APPLY_VENDOR_REPLY, node_name(Stage.intake))
    builder.add_edge(AWAIT_STAFF, FINALIZE)
    builder.add_edge(FINALIZE, END)
    return builder.compile(checkpointer=checkpointer)
