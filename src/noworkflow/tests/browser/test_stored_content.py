# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""A stored file opened from the vis, in a browser (#220)

The vis links every file a trial read or wrote to
``/trials/files/<hash>/<name>`` (``nowvis`` ``info/file_accesses_info.ts``,
``trial`` ``graph.ts``), which serves the stored bytes with the media type
of the name. A page a traced script read (a scraped page, a file of a trial
pulled from a collaborator) is then a page of the vis's own origin: its
script would request the ``/commands/*`` routes as the vis page does,
``Sec-Fetch-Site: same-origin`` included, and start ``now``, push among
them. Here a traced script reads such a page, ``now vis`` serves the store
on a port, and Chrome opens the link: the page shows, and its script asks
the vis for the PROV of the trial (tagged ``1.1.1``), writing the status
into the title.

Needs what ``test_vis.py`` needs: the ``browser`` group, Google Chrome and
a port (refused inside the Claude Code sandbox).
"""

import pytest

from noworkflow.tests.e2e.harness import NowProject

pytestmark = pytest.mark.browser

UNTOUCHED = "stored page"
STORED_PAGE = """<!doctype html>
<html><head><title>{}</title></head>
<body>
<p id="content">stored content</p>
<noscript><p id="no-script">scripts are off</p></noscript>
<script>
fetch("/commands/prov/1.1.1").then(
  function (answer) {{ document.title = "answered " + answer.status; }},
  function () {{ document.title = "fetch failed"; }}
);
</script>
</body></html>
""".format(UNTOUCHED)
READ_PAGE = 'with open("page.html") as page:\n    page.read()\n'
# The page has settled: its script changed the title, or scripting is off
# and the <noscript> element is part of the document.
SETTLED = "document.title !== {!r} || document.getElementById('no-script') !== null"


def test_a_stored_page_opened_from_the_vis_runs_no_command(tmp_path, chrome):
    """The page shows, and no script of it gets a command run: either no
    script runs, or the request is refused"""
    project = NowProject(tmp_path / "project")
    project.write("page.html", STORED_PAGE)
    project.write("read_page.py", READ_PAGE)
    project.run("run", "read_page.py")
    rows = project.query(
        "SELECT content_hash_before FROM file_access "
        "WHERE name LIKE ? AND content_hash_before IS NOT NULL LIMIT 1",
        "%page.html",
    )
    assert rows, "the trial did not read page.html"
    with project.serve() as server:
        page = chrome.new_page()
        page.goto(
            "{}/trials/files/{}/page.html".format(
                server.url, rows[0]["content_hash_before"]
            )
        )
        page.wait_for_function(SETTLED.format(UNTOUCHED), timeout=30000, polling=200)
        title = page.title()
        shown = page.text_content("#content")
    assert shown == "stored content", "the stored page is not shown"
    assert title in (UNTOUCHED, "answered 403"), "the page's script: " + title
