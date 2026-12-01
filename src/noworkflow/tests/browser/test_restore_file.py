# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The "restore file" command of the vis, in a browser (#365)

A traced script reads ``in/data.txt``; the file changes afterwards; ``now
vis`` serves the store on a port, and Chrome runs the command from the
trial's context menu: it picks the file in the modal's select and submits.
The page sends the fields in the query string, so the name reaches ``now
restore -f`` whole, and the file holds the trial's content again. Before
#365 the name went in the path, the ``/`` split it, and the modal answered
``File version not found!``.

Needs what ``test_vis.py`` needs: the ``browser`` group, Google Chrome and
a port (refused inside the Claude Code sandbox).
"""

import pytest

from noworkflow.tests.e2e.harness import NowProject

from .conftest import new_vis

pytestmark = pytest.mark.browser

NAME = "in/data.txt"
ORIGINAL = "original\n"
CHANGED = "changed\n"
ALERT = "[...document.querySelectorAll('.modal .alert')].find(__vis.visible)"


def test_the_restore_file_command_restores_a_file_in_a_subdirectory(tmp_path, chrome):
    project = NowProject(tmp_path / "project")
    project.write(NAME, ORIGINAL)
    project.write(
        "reader.py", "with open({!r}) as handle:\n    handle.read()\n".format(NAME)
    )
    project.run("run", "reader.py")
    project.write(NAME, CHANGED)

    with project.serve() as server:
        vis = new_vis(chrome)
        vis.page.goto(server.url + "/")
        vis.wait("__vis.historyNodes().length >= 1", "the history graph")
        vis.settle()
        vis.menu("restore-file-option")
        vis.wait(
            "__vis.visible(document.getElementById('restoreFile'))"
            " && [...document.getElementById('restoreFile').options]"
            ".some((o) => o.value === {!r})".format(NAME),
            "the file in the select of the modal",
        )
        vis.page.select_option("#restoreFile", NAME)
        vis.click("__vis.button('restore trial')")
        vis.wait("!!{}".format(ALERT), "the answer of the restore", timeout=60000)
        alert = vis.js("{}.textContent".format(ALERT))
        problems = vis.unexpected_problems()

    assert "Success!" in alert and "[now] File {} restored".format(NAME) in alert, alert
    assert (project.path / NAME).read_text(encoding="utf-8") == ORIGINAL
    assert problems == []
