# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The mapping behind the diff graph (``models/graphs/diff_graph.py``)

``create_mapping`` pairs the nodes of two trial trees through apted's edit
mapping and merges each pair into one node of the diff graph;
``id_to_node1`` and ``id_to_node2`` give, for the index of a node of each
tree, the node of the diff graph that holds it. Every node of both trees
must be there once: a node left out raises ``KeyError`` when the edges are
merged, and a node in two pairs splits into two nodes of the graph.
apted's chained mode returned such mappings for some pairs of trees (#487);
the pairs below are three of them, with nodes shaped like the trial
graph's.
"""

import pytest

from noworkflow.now.models.graphs.diff_graph import create_mapping
from noworkflow.now.models.graphs.trial_graph import Node

# Pairs of trees in bracket notation: ``{a{b}{c}}`` is a node ``a`` with
# children ``b`` and ``c``.
PAIRS = [
    # The chained mapping left out one node of the second tree.
    ("{c{c}}", "{a{c{a{c}{b}{c{a}}{b{b}}}}{b}{c}{a}}"),
    ("{b{a}}", "{b{c{c}{c{a{b}{a{c}}}}}{b{a}{b}}{b}}"),
    # The chained mapping put one node in two pairs.
    ("{c{c{b}{c{b}}}}", "{b{c{a{c}}{a{a{a{c{c}}{c}}}}{c}}{b}}"),
]


def parse(text, trial_id):
    """The tree of ``text``, numbered in preorder like the trial graph's

    Returns the root and the list of nodes by index.
    """
    nodes = []
    stack = []
    root = None
    position = 0
    while position < len(text):
        char = text[position]
        if char == "{":
            end = position + 1
            while text[end] not in "{}":
                end += 1
            parent = stack[-1] if stack else None
            node = Node(
                index=len(nodes),
                parent_index=-1 if parent is None else parent.index,
                name=text[position + 1 : end],
                caller_id=0,
                children=[],
                activations={},
                duration={},
                full_tooltip=False,
                tooltip={},
                children_index=-1 if parent is None else len(parent.children),
                trial_ids=[trial_id],
                has_return=False,
            )
            if parent is None:
                root = node
            else:
                parent.children.append(node)
            nodes.append(node)
            stack.append(node)
            position = end
        else:
            stack.pop()
            position += 1
    return root, nodes


@pytest.mark.parametrize("text1, text2", PAIRS)
def test_the_diff_graph_holds_each_node_of_both_trees_once(text1, text2):
    root1, nodes1 = parse(text1, "trial 1")
    root2, nodes2 = parse(text2, "trial 2")

    _, id_to_node1, id_to_node2 = create_mapping(root1, root2)

    missing1 = {node.index for node in nodes1} - set(id_to_node1)
    missing2 = {node.index for node in nodes2} - set(id_to_node2)
    assert (missing1, missing2) == (set(), set()), "nodes left out of the graph"
    assert len(id_to_node1) == len(nodes1)
    assert len(id_to_node2) == len(nodes2)
    for index, merged in id_to_node1.items():
        assert merged.original1 == index
        if merged.original2 is not None:
            assert id_to_node2[merged.original2] is merged, (
                "node {} of the first tree is in two pairs".format(index)
            )
    for index, merged in id_to_node2.items():
        assert merged.original2 == index
        if merged.original1 is not None:
            assert id_to_node1[merged.original1] is merged, (
                "node {} of the second tree is in two pairs".format(index)
            )
