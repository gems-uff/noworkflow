# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The project page of the vis: the experiment list and its pull command

When the store has an experiment (or no trial), ``/`` opens the project
page instead of the history: its "Experiment Selection" tab lists each
experiment with its URL and the ``now pull --url`` command that clones it,
which a copy icon puts on the clipboard for the user to run in a shell.
The page answers at any address of the server: a query, a fragment, a path
of the ``/<tid>-<graph_mode>`` route, chosen by whatever link sent the
browser there. None of it may reach the link or the command, and the
command must hand the link to ``now`` as one argument whatever it holds,
the id of an experiment included (#402).

The clipboard is replaced in the page by a stub that keeps what the icon
wrote (``CLIPBOARD`` in ``conftest.py``), so the command asserted is the
one the user would paste.
"""

import json
import shlex
import sqlite3
from contextlib import closing
from urllib.parse import quote

import pytest

pytestmark = pytest.mark.browser

# Addresses of the project page that another page can send the browser to,
# each carrying characters a shell treats specially.
HOSTILE = (
    "/?$(touch${IFS}INJECTED)",
    "/#$(touch${IFS}INJECTED)",
    "/a-$(touch$IFS'INJECTED');",
)


def expected(origin, experiment):
    """The link of an experiment and the command that pulls it

    ``quote`` with these safe characters is ``encodeURIComponent``; the
    command quotes the link for a POSIX shell, ``'`` as ``'\\''``.
    """
    link = origin + "/experiments/" + quote(experiment, safe="!*'()")
    return link, "now pull --url '" + link.replace("'", "'\\''") + "'"


def row(vis, experiment):
    """The url column of the experiment's row and the command shown next to it"""
    return vis.js(
        """(id) => {
            const row = __vis.experimentRow(id);
            const anchor = row.querySelector('a');
            return {
                href: anchor.getAttribute('href'),
                text: anchor.textContent,
                command: row.lastElementChild.textContent.trim(),
            };
        }""",
        experiment,
    )


def copied(vis, experiment):
    """What the copy icon of the experiment's row puts on the clipboard"""
    vis.click(
        "__vis.experimentRow({}).querySelector('i.fa-clone')".format(
            json.dumps(experiment)
        )
    )
    vis.wait("window.__copied !== undefined", "the copied command")
    return vis.js("window.__copied")


def assert_link_and_command(vis, origin, experiment, where):
    link, command = expected(origin, experiment)
    assert row(vis, experiment) == {
        "href": link,
        "text": link,
        "command": command,
    }, where
    assert copied(vis, experiment) == command, where
    assert shlex.split(command) == ["now", "pull", "--url", link], where
    assert vis.unexpected_problems() == [], where


def test_the_experiment_link_and_pull_command_ignore_the_page_address(
    experiment_server, project_page
):
    for address in ("/",) + HOSTILE:
        vis = project_page(address, experiment_server.experiment)
        assert_link_and_command(
            vis, experiment_server.url, experiment_server.experiment, address
        )


def test_an_experiment_id_with_shell_characters_reaches_now_as_one_argument(
    experiment_server, project_page
):
    # A store edited by hand, or received from someone, can hold any id;
    # noWorkflow itself only ever writes a uuid4.
    experiment = "x'$(touch INJECTED);\"#?/ y"
    with closing(
        sqlite3.connect(experiment_server.project.store / "db.sqlite")
    ) as connection:
        with connection:
            connection.execute(
                "INSERT INTO experiment (id, name, description) VALUES (?, ?, ?)",
                (experiment, "by hand", "browser"),
            )
    vis = project_page("/", experiment)
    assert_link_and_command(vis, experiment_server.url, experiment, "/")
