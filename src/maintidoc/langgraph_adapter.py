"""Optional LangGraph runner; the reference implementation is in workflow.py."""

from typing import TypedDict

from .workflow import NODES, ProviderUnavailable, Workflow, WorkflowState


class GraphState(TypedDict):
    workflow: WorkflowState


def run_langgraph(workflow: Workflow, query: str, context=()) -> WorkflowState:
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError as exc:
        raise ProviderUnavailable("LangGraph is not installed in the project environment") from exc

    graph = StateGraph(GraphState)

    def step(state: GraphState) -> GraphState:
        return {"workflow": workflow.advance(state["workflow"])}

    def destination(state: GraphState) -> str:
        return state["workflow"].node

    edges = {node: node for node in NODES} | {"end": END}
    for node in NODES:
        graph.add_node(node, step)
        graph.add_conditional_edges(node, destination, edges)
    graph.add_edge(START, "receive")
    result = graph.compile().invoke(
        {"workflow": workflow.start(query, context)},
        config={"recursion_limit": workflow.transition_budget + 2},
    )
    return result["workflow"]
