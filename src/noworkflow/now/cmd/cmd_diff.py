# Copyright (c) 2016 Universidade Federal Fluminense (UFF)
# Copyright (c) 2016 Polytechnic Institute of New York University.
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""'now diff' module"""

from __future__ import absolute_import, division, print_function, unicode_literals

import difflib
import os

from apted import APTED
from future.utils import viewitems, viewkeys
from sqlalchemy import or_, true

from ..models.cleaning.merge import lcs
from ..models.diff import Diff as DiffModel
from ..models.diff import diff_set, in_diff_order, unified_text_diff
from ..models.graphs.diff_graph import CONFIG
from ..models.prov.export import OPERATIONS
from ..persistence import content, persistence_config, relational
from ..persistence.models import (
    Activation,
    CodeComponent,
    Dependency,
    Evaluation,
    FileAccess,
)
from ..persistence.models.base import proxy_gen
from ..utils.cross_version import zip_longest
from ..utils.io import print_msg
from .cmd_show import print_trial_relationship
from .command import Command


def print_diff_trials(diff, skip=None):
    """Print diff of basic trial information"""
    skip = skip or set()
    for key, values in viewitems(diff.trial):
        if key not in skip:
            print(
                "  {} changed from {} to {}".format(
                    key.capitalize().replace("_", " "),
                    values[0] or "<None>",
                    values[1] or "<None>",
                )
            )
    print()


def print_replaced_attributes(
    replaced, ignore=("id",), extra=tuple(), names=None, details=None
):
    """Print attributes diff

    ``details(removed, added)``, when given, returns lines printed after
    the attributes of each pair.
    """
    names = names or {}
    for removed, added in replaced:
        print("  Name: {}".format(removed.name))
        output = []
        for key in viewkeys(removed.to_dict(ignore=ignore, extra=extra)):
            removed_attr = getattr(removed, key)
            added_attr = getattr(added, key)
            if removed_attr != added_attr:
                output.append(
                    "    {} changed from {} to {}".format(
                        names.get(key, key.capitalize().replace("_", " ")),
                        removed_attr or "<None>",
                        added_attr or "<None>",
                    )
                )
        if details is not None:
            output.extend(details(removed, added))
        print("\n".join(output))
        print()


def stored_content(content_hash):
    """The bytes the content database keeps under ``content_hash``, None
    for no hash (no file), or the error that kept them from being read"""
    if content_hash is None:
        return None
    try:
        return content.get(content_hash)
    except (OSError, KeyError, ValueError) as error:
        return error


def content_diff(label1, label2):
    """``details`` for ``print_replaced_attributes``: the unified diff of
    the contents of two replaced file accesses (``--content``)

    A read keeps one content, before and after the access, and gets one
    diff; a write gets a diff of the contents before it and one of the
    contents after it, for the moments whose hashes differ. ``label1``
    and ``label2`` name the trials in the headers. A side with no file
    gets a line instead of the whole content of the other, and a change
    already shown for another access (a file one process writes and
    another reads) a line that points to it.
    """
    shown = {}

    def details(removed, added):
        name = removed.name
        before = (removed.content_hash_before, added.content_hash_before)
        after = (removed.content_hash_after, added.content_hash_after)
        if before == after:
            moments = [(None, before)]
        else:
            moments = [("before", before), ("after", after)]
        lines = []
        for moment, hashes in moments:
            hash1, hash2 = hashes
            if hash1 == hash2:
                continue
            content_moment = " " + moment if moment else ""
            if hash1 is None or hash2 is None:
                lines.append(
                    "No file{} the access in trial {}".format(
                        content_moment or " at",
                        label1 if hash1 is None else label2,
                    )
                )
                continue
            if hashes in shown:
                lines.append(
                    "Content{} changed as shown above for {}".format(
                        content_moment, shown[hashes]
                    )
                )
                continue
            data1, data2 = stored_content(hash1), stored_content(hash2)
            missing = [
                content_hash
                for content_hash, data in ((hash1, data1), (hash2, data2))
                if isinstance(data, Exception)
            ]
            if missing:
                lines.append(
                    "Content not found in the content database: {}".format(
                        ", ".join(missing)
                    )
                )
                continue
            suffix = ", {}".format(moment) if moment else ""
            diff = unified_text_diff(
                name,
                "trial {}{}".format(label1, suffix),
                data1,
                "trial {}{}".format(label2, suffix),
                data2,
            )
            if diff is None:
                diff = [
                    "Binary content{} differs ({} vs {})".format(
                        content_moment, hash1, hash2
                    )
                ]
            shown[hashes] = name
            lines.extend(diff)
        return lines

    return details


def print_replaced_environment(replaced):
    """Print environment diff"""
    for attr_removed, attr_added in replaced:
        print(
            "  Environment attribute {} changed from {} to {}".format(
                attr_removed.name,
                attr_removed.value or "<None>",
                attr_added.value or "<None>",
            )
        )


def print_brief(added, removed, replaced):
    """Print brief diff"""
    added_names = [access.brief for access in added]
    removed_names = [access.brief for access in removed]
    replaced_names = [rem.brief for rem, add in replaced]
    order = added_names, removed_names, replaced_names
    for column in order:
        column.sort()
    added_names.insert(0, "[Additions]")
    removed_names.insert(0, "[Removals]")
    replaced_names.insert(0, "[Changes]")
    max_column_len = [max(len(text) for text in column) for column in order]

    # max_len = max(len(column) for column in order)
    for add, rem, cha in zip_longest(*order):
        add = add or ""
        rem = rem or ""
        cha = cha or ""
        print(
            "{0: <{3}} | {1: <{4}} | {2: <{5}}".format(add, rem, cha, *max_column_len)
        )


def print_ted(diff, mode):
    if mode == "definition":
        root1 = diff.trial1.graph.definition_tree()[1]["root"]
        root2 = diff.trial2.graph.definition_tree()[1]["root"]
    else:
        root1 = diff.trial1.graph.no_match()[1]["root"]
        root2 = diff.trial2.graph.no_match()[1]["root"]
    apted = APTED(root1, root2, CONFIG)
    # The plain mode of apted gives an int here; ``now diff`` has always
    # printed a float (``18.0``).
    ted = float(apted.compute_edit_distance())
    print(f"{mode.capitalize()} TED:", ted)


def accesses_under(trial_id, activation_id):
    """The file accesses of a trial made by an activation or below it

    The collector gives an access to the activation of the ``open()`` call
    that made it, or of the call that launched the process that exchanged
    the file (#202), and the caller of an activation is the activation of
    its evaluation. An access is under ``activation_id`` when that chain of
    callers, from its own activation up to the script's, passes through it
    (#361).
    """
    callers = dict(
        relational.session.query(Evaluation.m.id, Evaluation.m.activation_id).filter(
            Evaluation.m.trial_id == trial_id,
            Activation.m.trial_id == trial_id,
            Activation.m.id == Evaluation.m.id,
        )
    )
    result = set()
    accesses = relational.session.query(FileAccess.m).filter(
        FileAccess.m.trial_id == trial_id
    )
    for access in proxy_gen(accesses):
        current = access.activation_id
        while current is not None and current != activation_id:
            current = callers.get(current)
        if current is not None:
            result.add(access)
    return result


def hide_timestamp(elements):
    """Set hide_timestamp of elements"""
    for element in elements:
        element.hide_timestamp = True


class Diff(Command):
    """Compare the collected provenance of two trials"""

    def add_arguments(self):
        add_arg = self.add_argument
        add_arg("trial1", type=str, help="first trial id to be compared")
        add_arg("trial2", type=str, help="second trial id to be compared")
        add_arg(
            "-m", "--modules", action="store_true", help="compare module dependencies"
        )
        add_arg(
            "-e",
            "--environment",
            action="store_true",
            help="compare environment conditions",
        )
        add_arg(
            "-f",
            "--file-accesses",
            action="store_true",
            help="compare read/write access to files",
        )
        add_arg(
            "--content",
            action="store_true",
            help="with -f or -fa: print the unified diff of the content of "
            "each replaced file access",
        )
        add_arg("-a", "--activations", action="store_true", help="compare activations")
        add_arg("-d", "--definition", action="store_true", help="compare definitions")
        add_arg("-t", "--hide-timestamps", action="store_true", help="hide timestamps")
        add_arg(
            "-fa",
            "--function-activations",
            type=str,
            nargs="+",
            help="R|Compare two function activations. The first one must be from trial1 and the second one must be from trial2.\n"
            "After the functions' ids, you can specify which type of variables you want to see.\n"
            "Leave it blank: 'name', 'attribute', 'access'\n"
            "op: shows the above plus "
            + str(OPERATIONS).replace(")", "").replace("(", "")
            + "\n"
            "all: everything",
        )
        add_arg(
            "--brief", action="store_true", help="display a concise version of diff"
        )
        add_arg(
            "--dir",
            type=str,
            help="set project path where is the database. Default to current directory",
        )
        add_arg("--content-engine", type=str, help="set the content database engine")

    def execute(self, args):
        if args.content and not (args.file_accesses or args.function_activations):
            # A usage error, before anything is printed or read
            self.parser.error(
                "argument --content: requires -f/--file-accesses or "
                "-fa/--function-activations"
            )
        if args.content and args.brief:
            self.parser.error("argument --content: not allowed with argument --brief")
        if args.function_activations and len(args.function_activations) >= 2:
            # A usage error, before anything is printed or read
            try:
                args.function_activations[0], args.function_activations[1] = (
                    int(args.function_activations[0]),
                    int(args.function_activations[1]),
                )
            except ValueError:
                self.parser.error(
                    "argument -fa/--function-activations: the first two values, "
                    "the functions' ids, must be integers"
                )
        persistence_config.content_engine = args.content_engine
        persistence_config.connect_existing(args.dir or os.getcwd())
        if args.hide_timestamps:
            skip_in_trial = {"start", "finish", "duration_text"}
            access_extra = (
                "mode",
                "buffering",
                "content_hash_before",
                "content_hash_after",
                "stack",
            )
        else:
            skip_in_trial = set()
            access_extra = (
                "mode",
                "buffering",
                "content_hash_before",
                "content_hash_after",
                "timestamp",
                "stack",
            )

        diff = DiffModel(args.trial1, args.trial2)

        functions_info = None
        if args.function_activations and len(args.function_activations) >= 2:
            variable_types_to_show = (
                None
                if len(args.function_activations) < 3
                or (
                    args.function_activations[2] != "op"
                    and args.function_activations[2] != "all"
                )
                else args.function_activations[2]
            )
            # Looked up before anything is printed: an id that names no
            # function of its trial is a usage error
            try:
                functions_info = self.get_diff_function_info(
                    diff.trial1.id,
                    diff.trial2.id,
                    args.function_activations[0],
                    args.function_activations[1],
                    variable_types_to_show,
                )
            except IndexError as e:
                self.parser.error("argument -fa/--function-activations: {}".format(e))

        print_msg("trial diff:", True)
        print_diff_trials(diff, skip=skip_in_trial)

        if args.modules:
            (added, removed, replaced) = in_diff_order(*diff.modules)
            if args.brief:
                print_msg("Brief modules diff", True)
                print_brief(added, removed, replaced)
            else:
                print_msg("{} modules added:".format(len(added)), True)
                print_trial_relationship(added)
                print()

                print_msg("{} modules removed:".format(len(removed)), True)
                print_trial_relationship(removed)
                print()

                print_msg("{} modules replaced:".format(len(replaced)), True)
                print_replaced_attributes(
                    replaced,
                    ignore=("id", "trial_id", "code_block_id", "transformed"),
                    extra=("code_hash",),
                )
            print()

        if args.environment:
            (added, removed, replaced) = in_diff_order(*diff.environment)
            if args.brief:
                print_msg("Brief environment attributes diff", True)
                print_brief(added, removed, replaced)
            else:
                print_msg("{} environment attributes added:".format(len(added)), True)
                print_trial_relationship(added, breakline="\n", other="\n  ")
                print()

                print_msg(
                    "{} environment attributes removed:".format(len(removed)), True
                )
                print_trial_relationship(removed, breakline="\n", other="\n  ")
                print()

                print_msg(
                    "{} environment attributes replaced:".format(len(replaced)), True
                )
                print_replaced_environment(replaced)
            print()

        if args.file_accesses:
            (added, removed, replaced) = diff.file_accesses
            self.print_file_accesses(args, access_extra, added, removed, replaced)

        if args.activations:
            print_ted(diff, "activations")
            print()

        if args.definition:
            print_ted(diff, "definition")
            print()

        if functions_info is not None:
            differ = difflib.Differ()

            (
                trial1_variables_that_changed,
                trial2_variables_added,
                trial1_variables_removed,
            ) = self.build_variables_lcs(
                functions_info["variables_function_trial1"],
                functions_info["variables_function_trial2"],
                differ,
            )

            print_msg("Function output", True)
            for property in ["output", "arguments", "duration", "variables"]:
                didnt_change = (
                    functions_info[property + "_function_trial1"]
                    == functions_info[property + "_function_trial2"]
                )
                change = "didn't change" if didnt_change else "changed:"
                print_msg("The " + property + " " + change + "\n", True)
                if not didnt_change:
                    if property == "duration":
                        functions_info[property + "_function_trial1"] = (
                            str(round(functions_info[property + "_function_trial1"], 2))
                            + " microseconds"
                        )
                        functions_info[property + "_function_trial2"] = (
                            str(round(functions_info[property + "_function_trial2"], 2))
                            + " microseconds"
                        )
                    if property == "variables":
                        [
                            print("\n".join(list(diff_var)))
                            for diff_var in trial1_variables_that_changed
                        ]
                        if len(trial2_variables_added) > 0:
                            print_msg("The " + property + " added:\n", True)
                            [print(str(var) + "\n") for var in trial2_variables_added]
                        if len(trial1_variables_removed) > 0:
                            print_msg("The " + property + " removed:\n", True)
                            [print(str(var) + "\n") for var in trial1_variables_removed]
                    else:
                        diff = differ.compare(
                            str(
                                functions_info[property + "_function_trial1"]
                            ).splitlines(keepends=True),
                            str(
                                functions_info[property + "_function_trial2"]
                            ).splitlines(keepends=True),
                        )
                        print("\n".join(list(diff)))
                    print("\n")

            self.print_file_accesses(
                args,
                access_extra,
                functions_info["file_accesses_added"],
                functions_info["file_accesses_removed"],
                functions_info["file_accesses_replaced"],
            )

    def build_variables_lcs(self, variables_list_trial1, variables_list_trial2, differ):
        lcs_variables_result_trial1, lcs_variables_result_trial2 = lcs(
            variables_list_trial1,
            variables_list_trial2,
            lambda x, y: (
                (x["name"] == y["name"])
                or (
                    difflib.SequenceMatcher(None, x["name"], y["name"]).ratio() > 0.6
                    and x["code_line"] == y["code_line"]
                )
            ),
        )
        trial1_variables_that_changed = []
        trial1_variables_removed = []
        trial2_variables_added = []
        for i in range(len(variables_list_trial1)):
            if i in lcs_variables_result_trial1 and (
                str(variables_list_trial1[i])
                != str(variables_list_trial2[lcs_variables_result_trial1[i]])
            ):
                diff = differ.compare(
                    str(variables_list_trial1[i]).splitlines(keepends=True),
                    str(
                        variables_list_trial2[lcs_variables_result_trial1[i]]
                    ).splitlines(keepends=True),
                )
                trial1_variables_that_changed.append(diff)
            if i not in lcs_variables_result_trial1:
                trial1_variables_removed.append(variables_list_trial1[i])

        for j in range(len(variables_list_trial2)):
            if j not in lcs_variables_result_trial2:
                trial2_variables_added.append(variables_list_trial2[j])

        return (
            trial1_variables_that_changed,
            trial2_variables_added,
            trial1_variables_removed,
        )

    def print_file_accesses(self, args, access_extra, added, removed, replaced):
        added, removed, replaced = in_diff_order(added, removed, replaced)
        if args.brief:
            print_msg("Brief file access diff", True)
            print_brief(added, removed, replaced)
        else:
            if args.hide_timestamps:
                hide_timestamp(added)
                hide_timestamp(removed)
            print_msg("{} file accesses added:".format(len(added)), True)
            print_trial_relationship(added)
            print()

            print_msg("{} file accesses removed:".format(len(removed)), True)
            print_trial_relationship(removed)
            print()

            print_msg("{} file accesses replaced:".format(len(replaced)), True)
            print_replaced_attributes(
                replaced,
                extra=access_extra,
                ignore=("id", "trial_id", "activation_id", "checkpoint"),
                names={"stack": "Function"},
                details=(
                    content_diff(args.trial1, args.trial2) if args.content else None
                ),
            )

    def get_diff_function_info(
        self,
        trial1_id,
        trial2_id,
        function1_id,
        function2_id,
        variable_types_to_show,
    ):

        function_as_evaluation_trial1 = (
            relational.session.query(Evaluation.m)
            .filter(Evaluation.m.trial_id == trial1_id, Evaluation.m.id == function1_id)
            .all()
        )
        function_as_activation_trial1 = (
            relational.session.query(Activation.m)
            .filter(Activation.m.trial_id == trial1_id, Activation.m.id == function1_id)
            .all()
        )

        if (len(function_as_activation_trial1) <= 0) or (
            len(function_as_evaluation_trial1) <= 0
        ):
            raise IndexError(
                "Wrong input. There isn't a function with the id: " + str(function1_id)
            )
        else:
            function_as_evaluation_trial1 = function_as_evaluation_trial1[0]
            function_as_activation_trial1 = function_as_activation_trial1[0]

        function_as_evaluation_trial2 = (
            relational.session.query(Evaluation.m)
            .filter(Evaluation.m.trial_id == trial2_id, Evaluation.m.id == function2_id)
            .all()
        )
        function_as_activation_trial2 = (
            relational.session.query(Activation.m)
            .filter(Activation.m.trial_id == trial2_id, Activation.m.id == function2_id)
            .all()
        )

        if (len(function_as_activation_trial2) <= 0) or (
            len(function_as_evaluation_trial2) <= 0
        ):
            raise IndexError(
                "Wrong input. There isn't a function with the id: " + str(function2_id)
            )
        else:
            function_as_evaluation_trial2 = function_as_evaluation_trial2[0]
            function_as_activation_trial2 = function_as_activation_trial2[0]

        function_trial1_arguments = (
            relational.session.query(Dependency.m)
            .filter(
                Dependency.m.trial_id == trial1_id,
                Dependency.m.dependent_id == function_as_evaluation_trial1.id,
                Dependency.m.type == "argument",
            )
            .all()
        )
        function_trial2_arguments = (
            relational.session.query(Dependency.m)
            .filter(
                Dependency.m.trial_id == trial2_id,
                Dependency.m.dependent_id == function_as_evaluation_trial2.id,
                Dependency.m.type == "argument",
            )
            .all()
        )

        variable_types = [
            CodeComponent.m.type == "name",
            CodeComponent.m.type == "attribute",
            CodeComponent.m.type == "access",
        ]
        if (
            variable_types_to_show is not None
            and variable_types_to_show.lower() == "op"
        ):
            [
                variable_types.append(CodeComponent.m.type == operation)
                for operation in OPERATIONS
            ]
        variable_types = (
            or_(true())
            if variable_types_to_show is not None
            and variable_types_to_show.lower() == "all"
            else or_(*variable_types)
        )

        function_trial1_variables = (
            relational.session.query(
                Evaluation.m.id,
                CodeComponent.m.name,
                Evaluation.m.repr,
                CodeComponent.m.type,
                CodeComponent.m.first_char_line,
                CodeComponent.m.first_char_column,
            )
            .filter(
                Evaluation.m.trial_id == trial1_id,
                Evaluation.m.activation_id == function_as_activation_trial1.id,
                CodeComponent.m.trial_id == trial1_id,
                CodeComponent.m.id == Evaluation.m.code_component_id,
                variable_types,
            )
            .all()
        )

        function_trial2_variables = (
            relational.session.query(
                Evaluation.m.id,
                CodeComponent.m.name,
                Evaluation.m.repr,
                CodeComponent.m.type,
                CodeComponent.m.first_char_line,
                CodeComponent.m.first_char_column,
            )
            .filter(
                Evaluation.m.trial_id == trial2_id,
                Evaluation.m.activation_id == function_as_activation_trial2.id,
                CodeComponent.m.trial_id == trial2_id,
                CodeComponent.m.id == Evaluation.m.code_component_id,
                variable_types,
            )
            .all()
        )

        # The accesses made under each activation, compared as the trial
        # diff compares the accesses of two trials. Filtering the trial
        # diff instead would miss two calls of one trial and an access
        # that moved from one function to another
        (new_added, new_removed, new_replaced) = diff_set(
            accesses_under(trial1_id, function_as_activation_trial1.id),
            accesses_under(trial2_id, function_as_activation_trial2.id),
        )

        functions_info = {
            "output_function_trial1": function_as_evaluation_trial1.repr,
            "output_function_trial2": function_as_evaluation_trial2.repr,
            "arguments_function_trial1": [
                relational.session.query(Evaluation.m)
                .filter(
                    Evaluation.m.id == argument.dependency_id,
                    Evaluation.m.trial_id == trial1_id,
                )
                .all()[0]
                .repr
                for argument in function_trial1_arguments
            ],
            "arguments_function_trial2": [
                relational.session.query(Evaluation.m)
                .filter(
                    Evaluation.m.id == argument.dependency_id,
                    Evaluation.m.trial_id == trial2_id,
                )
                .all()[0]
                .repr
                for argument in function_trial2_arguments
            ],
            "duration_function_trial1": (
                function_as_evaluation_trial1.checkpoint
                - function_as_activation_trial1.start_checkpoint
            )
            * 1000000,  # microseconds
            "duration_function_trial2": (
                function_as_evaluation_trial2.checkpoint
                - function_as_activation_trial2.start_checkpoint
            )
            * 1000000,  # microseconds
            "variables_function_trial1": [
                {
                    "evaluation_id": variable[0],
                    "name": variable[1],
                    "value": variable[2],
                    "type": variable[3],
                    "code_line": variable[4],
                    "code_column": variable[5],
                }
                for variable in function_trial1_variables
            ],
            "variables_function_trial2": [
                {
                    "evaluation_id": variable[0],
                    "name": variable[1],
                    "value": variable[2],
                    "type": variable[3],
                    "code_line": variable[4],
                    "code_column": variable[5],
                }
                for variable in function_trial2_variables
            ],
            "file_accesses_added": new_added,
            "file_accesses_removed": new_removed,
            "file_accesses_replaced": new_replaced,
        }

        return functions_info
