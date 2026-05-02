from langgraph.graph import END, StateGraph

from app.graph.nodes import call_tools_node, classify_intent_node, generate_node, retrieve_node
from app.graph.state import AgentState

def build_graph() -> StateGraph:
    graph = StateGraph(AgentState)

    graph.add_node("classify_intent", classify_intent_node)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("call_tools", call_tools_node)
    graph.add_node("generate", generate_node)

    graph.set_entry_point("classify_intent")

    graph.add_conditional_edges(
        "classify_intent",
        lambda state: state.get("next_action", "generate"),
        {
            "retrieve": "retrieve",
            "call_tools": "call_tools",
            "generate": "generate",
        },
    )

    graph.add_edge("retrieve", "generate")
    graph.add_edge("call_tools", "generate")
    graph.add_edge("generate", END)

    return graph.compile()


agent_graph = build_graph()
