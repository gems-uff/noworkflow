# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The span of an attribute whose name repeats the name before the dot

The collector names each code component after the source text of the
node's span, which comes from pyposast. Before pyposast 1.8,
``visit_Attribute`` looked for the attribute's name from the end of the
value, and found the value's own token when the two names were the same:
``copy.copy`` ended at its first ``copy``, ``a.a`` at its first ``a``, and
the outer node of ``self.x.x`` at ``self.x`` (#491). pyposast 1.8 looks for
the name after the dot, which is the floor ``pyproject.toml`` declares.
"""

from ..collection_testcase import CollectionTestCase

# One attribute per line; the last two have names that differ from the
# name before the dot.
SCRIPT = "# script.py\ncopy.copy\na.a\nself.x.x\ncopy.deepcopy\nos.path.join\n"


class TestRepeatedAttributeNames(CollectionTestCase):
    """Read the attributes the collector records for SCRIPT"""

    def attributes(self):
        """``[(name, first line, first column, last line, last column)]``
        of the attribute components, in source order"""
        self.script(SCRIPT)
        self.compile()
        return sorted(
            (
                (
                    component.name,
                    component.first_char_line,
                    component.first_char_column,
                    component.last_char_line,
                    component.last_char_column,
                )
                for component in self.metascript.code_components_store.store.values()
                if component.type == "attribute"
            ),
            key=lambda row: (row[1], row[2], row[4]),
        )

    def test_an_attribute_named_like_its_value_ends_at_its_name(self):
        """Each attribute is recorded with its whole text and the end of
        its name, also when its name repeats the name before the dot"""
        self.assertEqual(
            self.attributes(),
            [
                ("copy.copy", 2, 0, 2, 9),
                ("a.a", 3, 0, 3, 3),
                ("self.x", 4, 0, 4, 6),
                ("self.x.x", 4, 0, 4, 8),
                ("copy.deepcopy", 5, 0, 5, 13),
                ("os.path", 6, 0, 6, 7),
                ("os.path.join", 6, 0, 6, 12),
            ],
        )
