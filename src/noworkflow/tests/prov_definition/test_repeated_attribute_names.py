# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The span of an attribute whose name repeats the name before the dot

The collector names each code component after the source text of the
node's span, which comes from pyposast. pyposast's ``visit_Attribute``
looks for the attribute's name from the end of the value, and finds the
value's own token when the two names are the same: ``copy.copy`` ends at
its first ``copy``, ``a.a`` at its first ``a``, and the outer node of
``self.x.x`` at ``self.x``. The store records those names and spans
(#491, which waits for a pyposast release with the fix). An attribute
whose name differs from the name before the dot is recorded right.

The characterization pins today's records and its ``_desired`` twin, in
``TestRepeatedAttributeNamesDesired``, states the records the issue asks
for, marked with ``known_defects``.
"""

from ..collection_testcase import CollectionTestCase
from ..helpers.defects import Defect, known_defects

REPEATED_NAME = Defect(
    "#491: pyposast's visit_Attribute finds the next token named like the "
    "attribute from the end of the value, inclusive, so an attribute whose "
    "name repeats the value's last name ends at the value",
    signature="('copy', 2, 0, 2, 4)",
)

# One attribute per line; the last two have names that differ from the
# name before the dot.
SCRIPT = "# script.py\ncopy.copy\na.a\nself.x.x\ncopy.deepcopy\nos.path.join\n"


class RepeatedAttributeNameCase(CollectionTestCase):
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


class TestRepeatedAttributeNames(RepeatedAttributeNameCase):
    """What the collector records today"""

    def test_an_attribute_named_like_its_value_ends_at_the_value(self):
        """``copy.copy``, ``a.a`` and the outer ``self.x.x`` are recorded
        with the text and the end of their value (#491);
        ``copy.deepcopy`` and ``os.path.join`` are right"""
        self.assertEqual(
            self.attributes(),
            [
                ("copy", 2, 0, 2, 4),
                ("a", 3, 0, 3, 1),
                ("self.x", 4, 0, 4, 6),
                ("self.x", 4, 0, 4, 6),
                ("copy.deepcopy", 5, 0, 5, 13),
                ("os.path", 6, 0, 6, 7),
                ("os.path.join", 6, 0, 6, 12),
            ],
        )


class TestRepeatedAttributeNamesDesired(RepeatedAttributeNameCase):
    """What the collector should record once #491 is fixed"""

    @known_defects(REPEATED_NAME)
    def test_an_attribute_named_like_its_value_ends_at_its_name(self):
        """Each attribute is recorded with its whole text and the end of
        its name"""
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
