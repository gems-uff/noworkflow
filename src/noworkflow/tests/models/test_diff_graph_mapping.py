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

import random

import pytest
from apted import APTED

from noworkflow.now.models.graphs.diff_graph import CONFIG, NowConfig, create_mapping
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


def random_tree(rng, size, names):
    """A random tree of ``size`` nodes in bracket notation"""
    if size == 1:
        return "{" + rng.choice(names) + "}"
    children = []
    left = size - 1
    while left:
        child = rng.randint(1, left)
        children.append(random_tree(rng, child, names))
        left -= child
    return "{" + rng.choice(names) + "".join(children) + "}"


class NoKeyConfig(NowConfig):
    """NowConfig without the cost key: apted computes the costs per node"""

    def cost_key(self, node):
        return None


def run_apted(root1, root2, config):
    """The distance, the mapping as pairs of indexes, and whether apted's
    fast path computed them"""
    apted = APTED(root1, root2, config)
    distance = apted.compute_edit_distance()
    pairs = [
        (
            None if node1 is None else node1.index,
            None if node2 is None else node2.index,
        )
        for node1, node2 in apted.compute_edit_mapping()
    ]
    return distance, pairs, apted.engine is not None


def test_the_cost_key_changes_neither_the_distance_nor_the_mapping():
    """``NowConfig.cost_key`` lets apted compute the costs once per name
    and root instead of once per node (#487). On random trees shaped like
    the trial graph's, with few names so that keys repeat and roots that
    differ, the distance and the mapping are the ones apted gives without
    the key, and the fast path computes both"""
    rng = random.Random(487)
    for _ in range(200):
        text1 = random_tree(rng, rng.randint(1, 30), "abc")
        text2 = random_tree(rng, rng.randint(1, 30), "abc")
        root1, _ = parse(text1, "trial 1")
        root2, _ = parse(text2, "trial 2")
        with_key = run_apted(root1, root2, CONFIG)
        without_key = run_apted(root1, root2, NoKeyConfig())
        assert with_key == without_key, (text1, text2)
        assert with_key[2], "apted's general code ran for {} {}".format(text1, text2)
