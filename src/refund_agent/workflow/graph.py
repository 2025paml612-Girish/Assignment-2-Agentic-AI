"""A tiny state-graph runtime (same idea as LangGraph, no extra dependency).

Nodes are async functions that receive the shared AgentState and mutate it.
Edges are either fixed (a -> b) or conditional (a -> router(state) -> one of several nodes).
A step cap guarantees every run terminates.
"""
from __future__ import annotations

from typing import Awaitable, Callable

from ..models import AgentState

END = "__end__"
NodeFn = Callable[[AgentState], Awaitable[None]]
RouterFn = Callable[[AgentState], str]


class StateGraph:
    def __init__(self, max_steps: int = 40):
        self.nodes: dict[str, NodeFn] = {}
        self.edges: dict[str, str] = {}
        self.cond: dict[str, tuple[RouterFn, dict[str, str]]] = {}
        self.entry: str | None = None
        self.max_steps = max_steps

    def add_node(self, name: str, fn: NodeFn) -> None:
        self.nodes[name] = fn

    def add_edge(self, src: str, dst: str) -> None:
        self.edges[src] = dst

    def add_conditional_edges(self, src: str, router: RouterFn, mapping: dict[str, str]) -> None:
        self.cond[src] = (router, mapping)

    def set_entry(self, name: str) -> None:
        self.entry = name

    def describe(self) -> list[tuple[str, str, str]]:
        """(src, label, dst) triples, used to draw the workflow diagram."""
        out = [(s, "", d) for s, d in self.edges.items()]
        for s, (_, mapping) in self.cond.items():
            out += [(s, label, d) for label, d in mapping.items()]
        return out

    async def run(self, state: AgentState) -> AgentState:
        node = self.entry
        steps = 0
        while node and node != END:
            steps += 1
            if steps > self.max_steps:
                raise RuntimeError("workflow exceeded max steps")
            state.trace.append(node)
            await self.nodes[node](state)
            if node in self.cond:
                router, mapping = self.cond[node]
                label = router(state)
                node = mapping[label]
            else:
                node = self.edges.get(node, END)
        return state
