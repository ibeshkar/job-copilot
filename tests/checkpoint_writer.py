# What: a tiny graph that writes checkpoints, and a command-line entry point that runs it as
#       a separate process: `python -m tests.checkpoint_writer <db> <prefix> <runs>`.
# Why: tests/test_checkpointing.py must establish what happens when a second *process* writes
#      to the same checkpoint file at the same time. The child prints "ready", waits for one
#      line on stdin (so both sides start together without sleeping), writes its runs and
#      prints "done".
# Used by: tests/test_checkpointing.py.

import operator
import sys
from typing import Annotated, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

STEPS = 3  # every run saves STEPS + 2 checkpoints (the input, the start, one per step)


class Count(TypedDict, total=False):
    n: int
    trail: Annotated[list[str], operator.add]


def counter_graph(checkpointer: BaseCheckpointSaver, name: str = "s") -> CompiledStateGraph:
    """A graph of STEPS steps; each adds one to `n` and its own name to `trail`."""
    graph = StateGraph(Count)
    previous = START
    for index in range(1, STEPS + 1):
        node = f"{name}{index}"
        graph.add_node(node, lambda state, node=node: {"n": state.get("n", 0) + 1, "trail": [node]})
        graph.add_edge(previous, node)
        previous = node
    graph.add_edge(previous, END)
    return graph.compile(checkpointer=checkpointer)


def thread(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def write_runs(graph: CompiledStateGraph, prefix: str, runs: int) -> None:
    """Run the graph `runs` times, each on its own graph thread "<prefix>-<i>"."""
    for index in range(runs):
        graph.invoke({"n": 0}, thread(f"{prefix}-{index}"))


def main(db_path: str, prefix: str, runs: int) -> None:
    from app.agent.checkpoint import close_checkpointers, make_checkpointer

    graph = counter_graph(make_checkpointer(db_path))
    print("ready", flush=True)
    sys.stdin.readline()
    write_runs(graph, prefix, runs)
    close_checkpointers()
    print("done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]))
