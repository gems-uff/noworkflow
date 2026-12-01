# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The ``/commands/*`` routes of ``now vis`` that start ``now``

Covered, on the shared two-trial weather store (``vis``, read-only), with
``subprocess.run`` replaced by the ``commands`` recorder (nothing runs, so
nothing is written): push and pull
(``/commands/<collab_command>/<path:serverUrl>``), ``prov``, ``export``
(Prolog), ``dataflow``, and the restore of a trial and of a file. Each URL
is built the way ``history_graph.ts`` (``nowvis``) builds it, and requested
the way the vis page requests it: a same-origin ``fetch`` (``FROM_THE_PAGE``;
a route that starts ``now`` refuses any other request, #220). The tests
check that ``now`` is called once, with the subcommand, the trial id and
the flag each segment of the URL turns into, and the shape of the response:
its status, its JSON key and the fake output decoded. They find the
subcommand in the argv and check from there; ``now`` itself is the
server's interpreter running ``-P -m noworkflow``, one argument per value.
Trial ids, evaluation ids and file names come from the store.

What a route refuses (#220), with a 4xx and without starting ``now``: a
collab command other than push and pull (the collab route also catches
every ``/commands/`` URL no other route matches: a dataflow with an emptied
number field, which the frontend builds, and the restore of a file in path
segments, which it built before #365), a trial reference that names no
trial of the store (it reaches ``now`` as the id it resolves to), a value
``now`` would read as an option, a restore of a file that names no file, a
server URL that is not http(s), a number of the dataflow form that is not
an integer, and a request that does not come from the vis page.
``test_request_guard.py`` covers the guard that every route runs first
(the Host, the Origin and the Referer).

``now`` runs in the directory of the store ``now vis`` serves (``app.dir``,
#356), wherever the server was started; one test checks it with the real
``now``.

The restore of a file takes the file's name, its identifier and the
target in the query string (#365): a name the store holds may contain any
character, and path segments split it at a ``/`` (Werkzeug decodes ``%2F``
before matching) and a browser turns a ``\\`` of a path into ``/``. With
the real ``now``, files whose stored names hold a separator come back
under those names: a file in a subdirectory, a name with a backslash, an
absolute path, and a name whose ``%2F`` the old URL decoded into ``../``,
which now names one file of the project.

Characterized only: an unknown graph mode becomes ``prospective`` (which
``now export dataflow -m`` rejects; the form's select never sends one).

The two restore routes answer from the exit status of ``now restore``: 200
when it is 0, 400 otherwise, with what it wrote on both streams as the
text, whatever that text says (#357 was the route reading the text for
``"not"``). Nothing here depends on the Python version. The names with a
separator are written and read back with the name the script gave, so on
Windows the backslash case is a file in a subdirectory, and elsewhere a
file whose name holds a backslash.
"""

import dataclasses
import os
import sys
import types
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest

from noworkflow.now.cmd import cmd_vis
from noworkflow.now.cmd.cmd_pull import Pull
from noworkflow.now.cmd.cmd_push import Push
from noworkflow.now.persistence.models import Trial
from noworkflow.now.vis.views import app
from noworkflow.tests.e2e.harness import NowProject, build_weather, same_path

# A remote as `now push` records it: the server and the experiment.
SERVER = "http://127.0.0.1:5001"
REMOTE = SERVER + "/experiments/remote-experiment"
FOREIGN_HOST = "evil.example"
FOREIGN_ORIGIN = "http://" + FOREIGN_HOST
# What a browser adds to a fetch of the vis page to its own server (the
# test client's server is http://localhost).
FROM_THE_PAGE = {"Sec-Fetch-Site": "same-origin", "Referer": "http://localhost/"}
# How `now` starts: the server's interpreter, running noWorkflow without the
# working directory on sys.path.
NOW = [sys.executable, "-P", "-m", "noworkflow"]

# What the fake `now` prints; the non-ASCII letter shows the decoding.
PRINTED = "[now] Pushed successfully: água\n"
PROV = "document\nentity(script:água)\nendDocument\n"
PROLOG = "trial('água').\n"
DIGRAPH = 'digraph dataflow {\n  "água";\n}\n'
# What `now` prints in a directory without a store (persistence/config.py).
NO_STORE = "[now] there is no provenance store in the informed directory\n"
# What `now push` and `now pull` print when the server does not know the
# experiment (cmd_push.py, cmd_pull.py).
INVALID_EXPERIMENT = {
    "push": "{} {}\n".format(
        Push.text_exporting_trials_failed, Push.text_invalid_experiment_id
    ),
    "pull": "{} {}\n".format(
        Pull.text_importing_trials_failed, Pull.text_invalid_experiment_id
    ),
}

# The checkboxes of the "Generate dataflow" form, in the order of the URL.
CHECKBOX_FLAGS = ("-T", "-t", "-H", "-hnc", "-an", "-hf")
# history_graph.ts reads the "Hide timestamps" checkbox from the mode
# select (`dataflowMode`), whose `checked` is undefined.
FRONTEND_HIDE_TIMESTAMPS = "undefined"
# The defaults of the form, as the route passes them to `now`.
DATAFLOW_DEFAULTS = {
    "-a": "1",
    "-e": "1",
    "-g": "0",
    "-d": "0",
    "--value-length": "0",
    "-n": "55",
    "-m": "coarseGrain",
}
MODES = ("activation", "coarseGrain", "looplessCoarseGrain", "fineGrain", "all")
# appendDataflowCommandWithParameters: out of range -> the default.
CLAMPS = [
    ("accesses", 4, "-a", "4"),
    ("accesses", 5, "-a", "1"),
    ("accesses", -1, "-a", "1"),
    ("evaluations", 2, "-e", "2"),
    ("evaluations", 3, "-e", "1"),
    ("group", 2, "-g", "2"),
    ("group", 3, "-g", "0"),
    ("depth", 9, "-d", "9"),
    ("depth", -1, "-d", "0"),
    ("value_length", 55, "--value-length", "55"),
    ("value_length", -1, "--value-length", "0"),
    ("name", 0, "-n", "0"),
    ("name", -1, "-n", "55"),
]
# The checkboxes of the "Restore trial" form, in the order of the URL.
SKIP_FLAGS = ("-s", "-l", "-a")
# Targets of a file restore whose path contains "not".
NOT_TARGETS = ("notes.dat", "annotated/data1.dat")


@pytest.fixture
def vis(vis):
    """The vis of the shared two-trial store, requested as the vis page
    requests it"""
    return dataclasses.replace(vis, headers=FROM_THE_PAGE)


def tail(args, word):
    """The argv from ``word`` on: the subcommand and what follows it"""
    assert word in args, "{!r} is not in the argv {}".format(word, args)
    return args[args.index(word) :]


def value_of(args, option):
    """The argument that follows ``option`` in the argv"""
    assert option in args, "{} is not in the argv {}".format(option, args)
    index = args.index(option)
    assert index + 1 < len(args), "{} ends the argv {}".format(option, args)
    return args[index + 1]


def dir_option(args):
    """The ``--dir`` of an argv (the last one, as argparse reads it), or None"""
    args = list(args)
    found = None
    for index, arg in enumerate(args):
        if arg.startswith("--dir="):
            found = arg[len("--dir=") :]
        elif arg == "--dir" and index + 1 < len(args):
            found = args[index + 1]
    return found


def runs_on(call, path):
    """Whether a recorded call runs ``now`` on the store of ``path``

    Either its working directory is ``path`` or its argv names it with
    ``--dir``.
    """
    cwd = call.kwargs.get("cwd")
    if cwd is not None and same_path(cwd, path):
        return True
    option = dir_option(call.args)
    return option is not None and same_path(option, path)


def outcome(response, commands):
    """The status and the number of ``now`` runs, for the twins' messages"""
    return "{} after {} call(s)".format(response.status_code, len(commands.calls))


def first_trial(vis):
    """The id of the store's first trial"""
    return vis.trial_ids[0]


def read_file(vis, trial_id):
    """A file the trial read, as ``/files/<trial_id>`` lists it"""
    rows = vis.project.query(
        "SELECT name FROM file_access WHERE trial_id = ? AND mode = 'r' "
        "ORDER BY id LIMIT 1",
        trial_id,
    )
    assert rows, "the trial read no file"
    return rows[0]["name"]


def an_evaluation(vis, trial_id):
    """The id of an evaluation of the trial (its last one)"""
    rows = vis.project.query(
        "SELECT id FROM evaluation WHERE trial_id = ? ORDER BY id DESC LIMIT 1",
        trial_id,
    )
    assert rows, "the trial has no evaluation"
    return rows[0]["id"]


def collab_url(command, server=REMOTE):
    return "/commands/{}/{}".format(command, server)


def export_url(trial_id, rules="false", hide_timestamps="false"):
    return "/commands/export/{}/{}/{}".format(trial_id, rules, hide_timestamps)


def dataflow_url(
    trial_id,
    checkboxes=None,
    accesses=1,
    evaluations=1,
    group=0,
    depth=0,
    value_length=0,
    name=55,
    mode="coarseGrain",
    evaluation_id=None,
):
    """The URL of the "Generate dataflow" form (history_graph.ts)

    ``checkboxes`` maps a flag of CHECKBOX_FLAGS to the text the URL
    carries for it; unchecked boxes are ``false``, and the hide-timestamps
    box is what the frontend sends today. The defaults are the form's.
    """
    checkboxes = dict(checkboxes or {})
    checkboxes.setdefault("-t", FRONTEND_HIDE_TIMESTAMPS)
    segments = [trial_id]
    segments += [checkboxes.get(flag, "false") for flag in CHECKBOX_FLAGS]
    segments += [accesses, evaluations, group, depth, value_length, name, mode]
    if evaluation_id is None:
        segments += ["false", 0]
    else:
        segments += ["true", evaluation_id]
    return "/commands/dataflow/" + "/".join(str(part) for part in segments)


def restore_trial_url(trial_id, skip=()):
    """The URL of the "Restore trial" form; ``skip`` holds SKIP_FLAGS"""
    checks = ["true" if flag in skip else "false" for flag in SKIP_FLAGS]
    return "/commands/restore/trial/{}/{}".format(trial_id, "/".join(checks))


def restore_file_url(trial_id, name, file_id=None, target=None):
    """The URL of the "Restore file" form (#365): the fields in the query
    string, as ``URLSearchParams`` encodes them, an empty one left out"""
    fields = {"file": name, "id": file_id, "target": target}
    query = urlencode({key: value for key, value in fields.items() if value})
    return "/commands/restore/file/{}?{}".format(trial_id, query)


def restore_file_url_in_segments(trial_id, name, file_id="false", target="false"):
    """The URL the "Restore file" form built before #365: each field a path
    segment, an empty one ``false``"""
    return "/commands/restore/file/{}/{}/{}/{}".format(trial_id, name, file_id, target)


def restored(path):
    """What ``now restore -f`` prints after restoring ``path``"""
    return "[now] File {} restored\n".format(path)


# The URLs of each command route, for the tests that run them all.
COMMAND_ROUTES = {
    "prov": lambda vis: "/commands/prov/" + first_trial(vis),
    "export": lambda vis: export_url(first_trial(vis)),
    "dataflow": lambda vis: dataflow_url(first_trial(vis)),
    "restore-trial": lambda vis: restore_trial_url(first_trial(vis)),
    "restore-file": lambda vis: restore_file_url(
        first_trial(vis), read_file(vis, first_trial(vis))
    ),
    "push": lambda vis: collab_url("push"),
    "pull": lambda vis: collab_url("pull"),
}
# The subcommand of `now` each of them runs.
SUBCOMMANDS = {
    "prov": "export",
    "export": "export",
    "dataflow": "export",
    "restore-trial": "restore",
    "restore-file": "restore",
    "push": "push",
    "pull": "pull",
}

# Requests that reach the collab route with a command other than push or
# pull. Before #220 each ran as a subcommand of `now`: "run" and "debug"
# take the segment after --url as the script to trace, and "demo" takes
# --dir and starts by erasing that directory. "dot-dot" is a raw path that
# browsers normalize away and other clients need not. The restore of a file
# in path segments is the URL the frontend built before #365, which no
# route takes any more; the dataflow whose "Visualization depth" was
# emptied is one it builds (the number input leaves "").
UNKNOWN_COMMANDS = {
    "gc": lambda vis: collab_url("gc"),
    "restore": lambda vis: collab_url("restore"),
    "export": lambda vis: collab_url("export"),
    "run": lambda vis: collab_url("run"),
    "debug": lambda vis: collab_url("debug"),
    "demo": lambda vis: collab_url("demo"),
    "dot-dot": lambda vis: collab_url(".."),
    "restore-file-in-path-segments": lambda vis: restore_file_url_in_segments(
        first_trial(vis), read_file(vis, first_trial(vis))
    ),
    "dataflow-with-an-emptied-number": lambda vis: dataflow_url(
        first_trial(vis), depth=""
    ),
}
# Words that differ from push or pull by a letter, the case, or a character
# around them, as the path segment carries them.
LOOKALIKES = {
    "upper-case": "PUSH",
    "capitalized": "Pull",
    "a-letter-more": "pushx",
    "a-letter-less": "pul",
    "a-trailing-space": quote("push "),
    "a-leading-tab": quote("\tpull"),
    "a-trailing-newline": quote("push\n"),
    "a-semicolon": quote("push;gc"),
    "an-encoded-nul": quote("push\x00"),
}
# Server URLs that are not the http(s) URL of a server: options of `now`,
# other schemes, no scheme, no host.
NOT_SERVER_URLS = {
    "dir-option": "--dir=elsewhere",
    "help-option": "-h",
    "file-scheme": "file:///etc/hosts",
    "ftp-scheme": "ftp://127.0.0.1:5001/experiments/x",
    "no-scheme": "127.0.0.1:5001/experiments/x",
    "no-host": "http:///experiments/x",
}

# The routes the guard tests send a request to.
GUARDED_ROUTES = {
    "push": lambda vis: collab_url("push"),
    "restore-trial": lambda vis: restore_trial_url(first_trial(vis)),
}

# The routes that take a trial, built for any reference to it.
TRIAL_ROUTES = {
    "prov": lambda vis, ref: "/commands/prov/" + ref,
    "export": lambda vis, ref: export_url(ref),
    "dataflow": lambda vis, ref: dataflow_url(ref),
    "restore-trial": lambda vis, ref: restore_trial_url(ref),
    "restore-file": lambda vis, ref: restore_file_url(
        ref, read_file(vis, first_trial(vis))
    ),
}
# References that name no trial: an id followed by options of `now`, an
# option alone, and an id with a character around it. Each one either
# reached `now` split into several arguments or would be read as an option.
NOT_TRIALS = {
    "id-then-dir": lambda tid: tid + " --dir elsewhere",
    "dir-option": lambda tid: "--dir=elsewhere",
    "help-option": lambda tid: "-h",
    "id-then-tab": lambda tid: tid + "\t-h",
    "id-then-newline": lambda tid: tid + "\n--dir=elsewhere",
}
# The forms of a trial reference `now` accepts besides the id
# (Trial.load_trial): a tag and the sequence key.
TRIAL_FORMS = {
    "tag": lambda vis, tid: vis.project.tags(tid)[0]["name"],
    "sequence-key": lambda vis, tid: str(vis.project.trial(tid)["sequence_key"]),
}


def refused(response, commands):
    """Whether a request was refused with a 4xx before ``now`` ran"""
    return 400 <= response.status_code < 500 and not commands.calls


# Push and pull: /commands/<collab_command>/<path:serverUrl>


@pytest.mark.parametrize("encoded", [False, True], ids=["plain", "percent-encoded"])
@pytest.mark.parametrize("remote", [SERVER, REMOTE], ids=["server", "experiment"])
@pytest.mark.parametrize("command", ["push", "pull"])
def test_collab_route_runs_the_command_with_the_server_url(
    vis, commands, command, remote, encoded
):
    """push and pull run ``now <command> --url <remote>``, the URL whole

    The frontend puts the remote's URL unencoded after the command; encoded,
    it reaches ``now`` decoded, slashes and port included.
    """
    server = quote(remote, safe="") if encoded else remote
    commands.completed.stdout = PRINTED.encode("utf-8")
    answer = vis.json(collab_url(command, server))
    args = commands.only_call.args
    assert value_of(args, "--url") == remote, "the URL that reached now"
    assert command in args[: args.index("--url")], "no {} before --url".format(command)
    assert answer == {"terminal_text": PRINTED}, "the answer of the route"


@pytest.mark.parametrize("command", ["push", "pull"])
def test_collab_route_answers_400_when_now_writes_to_stderr(vis, commands, command):
    """Anything on the stderr of ``now`` is answered as a bad address"""
    commands.completed.stdout = PRINTED.encode("utf-8")
    commands.completed.stderr = b"Traceback (most recent call last):\n"
    answer = vis.json(collab_url(command), status=400)
    assert len(commands.calls) == 1, "subprocess.run calls"
    assert answer == {"terminal_text": "Invalid server address"}, (
        "the answer of the route"
    )


@pytest.mark.parametrize("command", list(INVALID_EXPERIMENT))
def test_collab_route_answers_400_on_an_invalid_experiment(vis, commands, command):
    """The line push or pull prints for an unknown experiment gives 400"""
    printed = INVALID_EXPERIMENT[command]
    commands.completed.stdout = printed.encode("utf-8")
    answer = vis.json(collab_url(command), status=400)
    assert len(commands.calls) == 1, "subprocess.run calls"
    assert answer == {"terminal_text": printed}, "the answer of the route"


@pytest.mark.parametrize("name", list(UNKNOWN_COMMANDS))
def test_collab_route_answers_404_for_another_command(vis, commands, name):
    """Another word after ``/commands/`` is no route: 404, as the text"""
    response = vis.get(UNKNOWN_COMMANDS[name](vis))
    assert commands.calls == [], "subprocess.run calls"
    assert response.status_code == 404, "status"
    assert response.get_json() == {"terminal_text": "Unknown command"}, (
        "the answer of the route"
    )


@pytest.mark.parametrize("name", list(UNKNOWN_COMMANDS))
def test_collab_route_refuses_commands_other_than_push_and_pull(vis, commands, name):
    """A collab command other than push or pull is refused, nothing runs"""
    route = UNKNOWN_COMMANDS[name](vis)
    response = vis.get(route)
    assert refused(response, commands), (
        "ran now for a collab command other than push or pull: {}, GET {}".format(
            outcome(response, commands), route
        )
    )


@pytest.mark.parametrize("name", list(LOOKALIKES))
def test_collab_route_refuses_lookalikes_of_push_and_pull(vis, commands, name):
    """Only the words push and pull, as they are, run a collab command"""
    route = collab_url(LOOKALIKES[name])
    response = vis.get(route)
    assert refused(response, commands), "GET {}: {}".format(
        route, outcome(response, commands)
    )


@pytest.mark.parametrize("command", ["push", "pull"])
@pytest.mark.parametrize("name", list(NOT_SERVER_URLS))
def test_collab_route_refuses_a_server_url_that_is_not_http(
    vis, commands, name, command
):
    """push and pull take the http(s) URL of a server, nothing else: an
    option of ``now``, another scheme or no host is refused with 400"""
    route = collab_url(command, NOT_SERVER_URLS[name])
    response = vis.get(route)
    assert refused(response, commands), "GET {}: {}".format(
        route, outcome(response, commands)
    )
    assert response.get_json() == {"terminal_text": "Invalid server address"}, (
        "the answer of the route"
    )


def test_collab_route_refuses_a_command_with_spaces(vis, commands):
    """A collab command with spaces is refused, and nothing runs"""
    route = collab_url(quote("push --dir x"))
    response = vis.get(route)
    assert refused(response, commands), (
        "ran now for a collab command with spaces: {}, GET {}".format(
            outcome(response, commands), route
        )
    )


@pytest.mark.parametrize("name", list(COMMAND_ROUTES))
def test_command_route_runs_the_servers_own_noworkflow(vis, commands, name):
    """``now`` is this interpreter running ``-P -m noworkflow``, whatever
    ``now`` the PATH would find, with the subcommand right after it"""
    vis.get(COMMAND_ROUTES[name](vis))
    args = commands.only_call.args
    assert isinstance(args, list), "the argv is a list"
    assert args[: len(NOW)] == NOW, "how now starts"
    assert args[len(NOW)] == SUBCOMMANDS[name], "the subcommand"


@pytest.mark.parametrize("name", list(GUARDED_ROUTES))
def test_command_route_refuses_a_foreign_host(vis, commands, name):
    """A request whose Host is not the server's is refused, nothing runs"""
    route = GUARDED_ROUTES[name](vis)
    response = vis.get(route, base_url="http://" + FOREIGN_HOST)
    assert response.request.host == FOREIGN_HOST, "the Host that was sent"
    assert refused(response, commands), (
        "ran now for a request to a foreign Host: {}, GET {}".format(
            outcome(response, commands), route
        )
    )


@pytest.mark.parametrize("name", list(GUARDED_ROUTES))
def test_command_route_refuses_a_foreign_origin(vis, commands, name):
    """A request from another Origin is refused, and nothing runs"""
    route = GUARDED_ROUTES[name](vis)
    response = vis.get(route, headers={"Origin": FOREIGN_ORIGIN})
    assert refused(response, commands), (
        "ran now for a request from a foreign Origin: {}, GET {}".format(
            outcome(response, commands), route
        )
    )


@pytest.mark.parametrize("name", list(GUARDED_ROUTES))
def test_command_route_refuses_a_request_that_names_no_page(vis, commands, name):
    """A request with no Origin, no Referer and no Sec-Fetch-Site may come
    from another site that hid its Referer (an image with
    ``referrerpolicy="no-referrer"``): it never runs ``now``"""
    bare = dataclasses.replace(vis, headers=None)
    route = GUARDED_ROUTES[name](vis)
    response = bare.get(route)
    assert response.status_code == 403, "status"
    assert commands.calls == [], "subprocess.run calls"


@pytest.mark.parametrize("name", list(GUARDED_ROUTES))
def test_command_route_refuses_a_navigation_from_outside_the_vis(vis, commands, name):
    """``Sec-Fetch-Site: none`` is a request the user started outside any
    page (a link opened from another application, the address bar): the
    vis page never sends it, so it never runs ``now``"""
    bare = dataclasses.replace(vis, headers=None)
    route = GUARDED_ROUTES[name](vis)
    response = bare.get(route, headers={"Sec-Fetch-Site": "none"})
    assert response.status_code == 403, "status"
    assert commands.calls == [], "subprocess.run calls"


# now export prov: /commands/prov/<trial_id>


def test_prov_route_exports_the_trial_as_prov(vis, commands):
    """``now export prov <trial>``, answered as ``prov``"""
    trial_id = first_trial(vis)
    commands.completed.stdout = PROV.encode("utf-8")
    answer = vis.json("/commands/prov/" + trial_id)
    command = tail(commands.only_call.args, "export")
    assert command[:2] == ["export", "prov"], "the subcommand"
    assert trial_id in command, "the trial id"
    assert answer == {"prov": PROV}, "the answer of the route"


@pytest.mark.parametrize("printed", ["", NO_STORE], ids=["nothing", "no-store"])
def test_prov_route_answers_400_without_a_parenthesis(vis, commands, printed):
    """An output without ``(`` is no PROV: 400 and a fixed message"""
    commands.completed.stdout = printed.encode("utf-8")
    answer = vis.json("/commands/prov/" + first_trial(vis), status=400)
    assert len(commands.calls) == 1, "subprocess.run calls"
    assert answer == {"prov": "No prov to export"}, "the answer of the route"


@pytest.mark.parametrize("reference", list(NOT_TRIALS))
@pytest.mark.parametrize("name", list(TRIAL_ROUTES))
def test_a_trial_id_never_reaches_now_as_more_than_one_argument(
    vis, commands, name, reference
):
    """A reference that names no trial of the store, options of ``now``
    around an id included, is refused with 404 under the route's key, and
    nothing runs"""
    whole = NOT_TRIALS[reference](first_trial(vis))
    route = TRIAL_ROUTES[name](vis, quote(whole, safe=""))
    response = vis.get(route)
    assert refused(response, commands), "GET {}: {}".format(
        route, outcome(response, commands)
    )
    assert response.status_code == 404, "status"
    assert list(response.get_json().values()) == ["Trial not found"], (
        "the answer of the route"
    )


@pytest.mark.parametrize("form", list(TRIAL_FORMS))
@pytest.mark.parametrize("name", list(TRIAL_ROUTES))
def test_command_route_runs_now_on_the_id_of_the_trial_it_names(
    vis, commands, name, form
):
    """A tag or a sequence key, the other forms ``now`` accepts, names the
    trial, and ``now`` gets its id"""
    trial_id = vis.trial_ids[-1]
    reference = TRIAL_FORMS[form](vis, trial_id)
    assert reference != trial_id, "the form differs from the id"
    vis.get(TRIAL_ROUTES[name](vis, reference))
    args = commands.only_call.args
    assert trial_id in args, "the id of the trial"
    assert reference not in args, "the reference itself"


def test_command_route_refuses_a_trial_whose_id_is_not_a_uuid(
    vis, commands, monkeypatch
):
    """A store imported from elsewhere may hold any trial id: one that is
    not the id noWorkflow creates is refused, so it never reaches ``now``
    as an option"""
    forged = types.SimpleNamespace(id="--dir=elsewhere")
    monkeypatch.setattr(Trial, "load_trial", classmethod(lambda cls, ref: forged))
    response = vis.get("/commands/prov/" + first_trial(vis))
    assert refused(response, commands), outcome(response, commands)


def test_prov_route_refuses_a_trial_id_with_spaces(vis, commands):
    """A trial id with spaces is refused or reaches now as one argument"""
    whole = first_trial(vis) + " --dir elsewhere"
    route = "/commands/prov/" + quote(whole)
    commands.completed.stdout = PROV.encode("utf-8")
    response = vis.get(route)
    kept = len(commands.calls) == 1 and whole in commands.calls[0].args
    ends = (
        list(commands.calls[0].args[-2:])
        if len(commands.calls) == 1
        else "{} calls".format(len(commands.calls))
    )
    assert refused(response, commands) or kept, (
        "split the trial id into arguments of now: the argv ends with {}; "
        "GET {} answered {}".format(ends, route, response.status_code)
    )


# now export prolog: /commands/export/<trial_id>/<rules>/<hide_timestamps>


@pytest.mark.parametrize("hide_timestamps", ["false", "true"])
@pytest.mark.parametrize("rules", ["false", "true"])
def test_export_route_turns_its_checkboxes_into_flags(
    vis, commands, rules, hide_timestamps
):
    """``now export prolog <trial>``, -r for the rules, -t for timestamps"""
    trial_id = first_trial(vis)
    commands.completed.stdout = PROLOG.encode("utf-8")
    answer = vis.json(export_url(trial_id, rules, hide_timestamps))
    command = tail(commands.only_call.args, "export")
    assert command[:2] == ["export", "prolog"], "the subcommand"
    assert trial_id in command, "the trial id"
    assert ("-r" in command) == (rules == "true"), "-r"
    assert ("-t" in command) == (hide_timestamps == "true"), "-t"
    assert answer == {"export": PROLOG}, "the answer of the route"


# now export dataflow: /commands/dataflow/<trial_id>/<16 segments>


def test_dataflow_route_with_the_defaults_of_the_form(vis, commands):
    """The untouched form: ``now export dataflow`` with the form's values

    No checkbox flag, not even -t: the frontend sends ``undefined`` for
    "Hide timestamps", and only ``true`` adds a flag. No -w either.
    """
    trial_id = first_trial(vis)
    commands.completed.stdout = DIGRAPH.encode("utf-8")
    answer = vis.json(dataflow_url(trial_id))
    command = tail(commands.only_call.args, "export")
    assert command[:2] == ["export", "dataflow"], "the subcommand"
    assert trial_id in command, "the trial id"
    for option, value in DATAFLOW_DEFAULTS.items():
        assert value_of(command, option) == value, option
    present = [flag for flag in CHECKBOX_FLAGS + ("-w",) if flag in command]
    assert present == [], "flags of unchecked boxes"
    assert answer == {"dataflow": DIGRAPH}, "the answer of the route"


@pytest.mark.parametrize("flag", CHECKBOX_FLAGS)
def test_dataflow_route_turns_each_checkbox_into_its_flag(vis, commands, flag):
    """A checked box (``true``) adds its flag, and only its flag"""
    vis.json(dataflow_url(first_trial(vis), checkboxes={flag: "true"}))
    command = tail(commands.only_call.args, "export")
    present = [other for other in CHECKBOX_FLAGS if other in command]
    assert present == [flag], "the checkbox flags"


def test_dataflow_route_with_an_evaluation_filter(vis, commands):
    """The "Evaluation was derived from" field sends its id: -w <id>"""
    trial_id = first_trial(vis)
    evaluation_id = an_evaluation(vis, trial_id)
    vis.json(dataflow_url(trial_id, evaluation_id=evaluation_id))
    command = tail(commands.only_call.args, "export")
    assert value_of(command, "-w") == str(evaluation_id), "-w"


@pytest.mark.parametrize(
    "field, value, option, expected",
    CLAMPS,
    ids=["{}={}".format(field, value) for field, value, _, _ in CLAMPS],
)
def test_dataflow_route_replaces_a_number_out_of_range_by_its_default(
    vis, commands, field, value, option, expected
):
    """A number outside its range becomes the default; inside, it stays"""
    vis.json(dataflow_url(first_trial(vis), **{field: value}))
    command = tail(commands.only_call.args, "export")
    assert value_of(command, option) == expected, option


@pytest.mark.parametrize("mode", MODES)
def test_dataflow_route_passes_each_graph_mode(vis, commands, mode):
    """The five modes of the form's select reach ``-m`` as they are"""
    vis.json(dataflow_url(first_trial(vis), mode=mode))
    command = tail(commands.only_call.args, "export")
    assert value_of(command, "-m") == mode, "-m"


def test_dataflow_route_with_an_unknown_mode(vis, commands):
    """Characterization: an unknown mode becomes ``prospective``

    ``now export dataflow -m`` does not accept ``prospective`` (argparse
    rejects it, and the route answers an empty dataflow); the form's
    select only sends the five modes.
    """
    vis.json(dataflow_url(first_trial(vis), mode="nonsense"))
    command = tail(commands.only_call.args, "export")
    assert value_of(command, "-m") == "prospective", "-m"


@pytest.mark.parametrize("depth", ["1.5", "1.0"])
def test_dataflow_route_refuses_a_number_that_is_not_an_integer(vis, commands, depth):
    """A number segment that is not an integer is refused with 400, and
    nothing runs

    The form's number inputs (min 0, step 1) clear a value that fails HTML
    validation, such as ``1.5``; a whole number written ``1.0`` passes it
    (read from the HTML rules, not run in a browser).
    """
    response = vis.get(dataflow_url(first_trial(vis), depth=depth))
    assert refused(response, commands), outcome(response, commands)
    assert response.get_json() == {"dataflow": "Invalid number"}, (
        "the answer of the route"
    )


@pytest.mark.parametrize("evaluation_id", ["--dir=elsewhere", "-1", "1.5", "x"])
def test_dataflow_route_refuses_an_evaluation_id_that_is_not_a_number(
    vis, commands, evaluation_id
):
    """The id after ``-w`` is a non-negative integer, or the request is
    refused with 400 and nothing runs"""
    route = dataflow_url(first_trial(vis), evaluation_id=quote(evaluation_id))
    response = vis.get(route)
    assert refused(response, commands), "GET {}: {}".format(
        route, outcome(response, commands)
    )


# now restore: /commands/restore/trial/<trial_id>/<skip_script>/...


@pytest.mark.parametrize(
    "skip",
    [(), ("-s",), ("-l",), ("-a",), SKIP_FLAGS],
    ids=["none", "script", "modules", "accesses", "all"],
)
def test_restore_trial_route_turns_its_checkboxes_into_flags(vis, commands, skip):
    """``now restore <trial>``, -s, -l and -a for the checked boxes"""
    trial_id = first_trial(vis)
    commands.completed.stdout = PRINTED.encode("utf-8")
    answer = vis.json(restore_trial_url(trial_id, skip))
    command = tail(commands.only_call.args, "restore")
    assert command[:2] == ["restore", trial_id], "the trial to restore"
    present = tuple(flag for flag in SKIP_FLAGS if flag in command)
    assert present == tuple(skip), "the skip flags"
    assert answer == {"terminal_text": PRINTED}, "the answer of the route"


def test_restore_trial_route_answers_400_when_now_fails(vis, commands):
    """A ``now restore`` that exits with 1 answers 400, with both streams
    as the text, whatever the stdout says"""
    commands.completed.stdout = PRINTED.encode("utf-8")
    commands.completed.stderr = NO_STORE.encode("utf-8")
    commands.completed.returncode = 1
    answer = vis.json(restore_trial_url(first_trial(vis)), status=400)
    assert len(commands.calls) == 1, "subprocess.run calls"
    assert answer == {"terminal_text": PRINTED + NO_STORE}, "the answer of the route"


# now restore -f: /commands/restore/file/<trial_id>?file=...&id=...&target=...


@pytest.mark.parametrize(
    "target",
    [None, "", "restored/data1.dat", "/restored/data1.dat"],
    ids=["no-target", "empty-target", "target", "absolute-target"],
)
@pytest.mark.parametrize("file_id", [None, "", "2"], ids=["no-id", "empty-id", "id"])
def test_restore_file_route_runs_restore_of_the_file(vis, commands, file_id, target):
    """``now restore <trial> -f <file>``, -i and -t for the filled fields,
    each one argument; an absent or empty field adds nothing (an absolute
    target fell to the collab route while the fields were path segments)"""
    trial_id = first_trial(vis)
    name = read_file(vis, trial_id)
    printed = restored(target or name)
    commands.completed.stdout = printed.encode("utf-8")
    fields = {"file": name, "id": file_id, "target": target}
    query = urlencode(
        {key: value for key, value in fields.items() if value is not None}
    )
    answer = vis.json("/commands/restore/file/{}?{}".format(trial_id, query))
    command = tail(commands.only_call.args, "restore")
    assert command[:2] == ["restore", trial_id], "the trial"
    assert value_of(command, "-f") == name, "the file after -f"
    after = command[command.index("-f") :]
    if file_id:
        assert value_of(after, "-i") == file_id, "-i after -f"
    else:
        assert "-i" not in command, "-i without an id"
    if target:
        assert value_of(after, "-t") == target, "-t after -f"
    else:
        assert "-t" not in command, "-t without a target"
    assert answer == {"terminal_text": printed}, "the answer of the route"


@pytest.mark.parametrize(
    "target", [None, "restored/data1.dat"], ids=["no-target", "target"]
)
def test_restore_file_route_answers_400_when_now_fails(vis, commands, target):
    """A ``now restore -f`` that exits with 1 answers 400, with what it
    wrote on stderr as the text, with or without a target"""
    trial_id = first_trial(vis)
    commands.completed.stderr = b"Traceback (most recent call last):\n"
    commands.completed.returncode = 1
    answer = vis.json(
        restore_file_url(trial_id, read_file(vis, trial_id), target=target), status=400
    )
    assert len(commands.calls) == 1, "subprocess.run calls"
    expected = "Traceback (most recent call last):\n"
    assert answer == {"terminal_text": expected}, "the answer of the route"


@pytest.mark.parametrize(
    "stdout, stderr, returncode, status",
    [
        (restored("data1.dat"), "", 0, 200),
        ("", "[now] File version not found!\n", 1, 400),
        ("[now] File has not changed!\n", "", 0, 200),
        (
            "",
            "[now] Unable to restore file data1.dat due to [Errno 20] Not a "
            "directory: 'data1.dat'. Skipping it\n",
            1,
            400,
        ),
    ],
    ids=["restored", "not-found", "unchanged", "unable"],
)
def test_restore_file_route_status_follows_the_exit_status(
    vis, commands, stdout, stderr, returncode, status
):
    """The outcomes of ``now restore -f``, as it reports them: a restore
    and a file that already had the content (``File has not changed!``,
    #357) answer 200; a version not found and a file it could not write,
    which exit with 1, answer 400. The text is what ``now`` wrote.
    """
    trial_id = first_trial(vis)
    commands.completed.stdout = stdout.encode("utf-8")
    commands.completed.stderr = stderr.encode("utf-8")
    commands.completed.returncode = returncode
    answer = vis.json(
        restore_file_url(trial_id, read_file(vis, trial_id)), status=status
    )
    assert answer == {"terminal_text": stdout + stderr}, "the answer of the route"


@pytest.mark.parametrize("target", NOT_TARGETS)
def test_restore_file_into_a_path_containing_not(vis, commands, target):
    """A successful restore answers 200, whatever the path it names (#357)"""
    trial_id = first_trial(vis)
    commands.completed.stdout = restored(target).encode("utf-8")
    answer = vis.json(
        restore_file_url(trial_id, read_file(vis, trial_id), target=target)
    )
    assert answer == {"terminal_text": restored(target)}, "the answer of the route"


@pytest.mark.parametrize(
    "value",
    ["-h", "--target=elsewhere", "data1.dat\x00"],
    ids=["help-option", "target-option", "nul"],
)
@pytest.mark.parametrize("field", ["name", "file_id", "target"])
def test_restore_file_route_refuses_a_value_now_cannot_take_as_one_argument(
    vis, commands, field, value
):
    """A field of the "Restore file" form that ``now restore -f`` would read
    as an option, or that holds a NUL, is refused with 400, and nothing
    runs"""
    trial_id = first_trial(vis)
    fields = {"name": read_file(vis, trial_id), "file_id": None, "target": None}
    fields[field] = value
    route = restore_file_url(trial_id, **fields)
    response = vis.get(route)
    assert refused(response, commands), "GET {}: {}".format(
        route, outcome(response, commands)
    )
    assert response.get_json() == {"terminal_text": "Invalid argument"}, (
        "the answer of the route"
    )


@pytest.mark.parametrize(
    "query", ["", "?file=", "?id=2&target=x"], ids=["no-query", "empty", "no-file"]
)
def test_restore_file_route_refuses_a_request_that_names_no_file(vis, commands, query):
    """Without a file's name there is nothing to restore: 400, and nothing
    runs (``now restore`` without ``-f`` would restore the whole trial)"""
    route = "/commands/restore/file/{}{}".format(first_trial(vis), query)
    response = vis.get(route)
    assert refused(response, commands), "GET {}: {}".format(
        route, outcome(response, commands)
    )
    assert response.get_json() == {"terminal_text": "No file to restore"}, (
        "the answer of the route"
    )


# Restoring from the vis with the real `now` (#365): names a script gives
# `open`, as the store records them and /files/<trial> lists them. A
# backslash is a separator on Windows and a character elsewhere; a browser
# turned one in a path segment into "/". The absolute path, of a file
# outside the project, is filled in by the test.
SEPARATED_NAMES = {
    "subdirectory": "in/data.txt",
    "backslash": "in\\data.txt",
    "absolute": None,
}
# A stored name whose "%2F" Werkzeug decoded in a path segment, so the old
# URL ran `now restore <trial> -f a -i 1 -t ../../x/false/false`, which
# wrote the stored content two directories above the project.
ENCODED_DOTS = "a%2F1%2F..%2F..%2Fx"
ORIGINAL = "original\n"
CHANGED = "changed\n"


def reader_project(root, name):
    """A store of one trial whose script read ``name``, which held
    ORIGINAL: the project and the path of the file"""
    project = NowProject(root)
    path = Path(name) if os.path.isabs(name) else project.path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(ORIGINAL, encoding="utf-8")
    project.write(
        "reader.py", "with open({!r}) as handle:\n    handle.read()\n".format(name)
    )
    project.run("run", "reader.py")
    return project, path


def restore_from_the_vis(vis_for, monkeypatch, project, name):
    """Request the restore of ``name`` as the vis page does, on the store
    of ``project``, with the real ``now``"""
    vis = dataclasses.replace(vis_for(project), headers=FROM_THE_PAGE)
    monkeypatch.setattr(app, "dir", str(project.path))
    (trial_id,) = vis.trial_ids
    listed = vis.json("/files/" + trial_id)["files"]
    assert name in listed, "/files does not list the name the script gave"
    return vis.get(restore_file_url(trial_id, name))


@pytest.mark.parametrize("case", list(SEPARATED_NAMES))
def test_restore_file_route_restores_a_file_whose_name_has_a_separator(
    vis_for, monkeypatch, tmp_path, case
):
    """A file the script opened by a name with a ``/`` or a ``\\``, or by
    an absolute path, is restored under that name from the vis: 200, the
    line of ``now restore`` and the content of the trial back"""
    name = SEPARATED_NAMES[case]
    if name is None:
        name = str(tmp_path / "outside" / "input.txt")
    project, path = reader_project(tmp_path / "root", name)
    path.write_text(CHANGED, encoding="utf-8")
    response = restore_from_the_vis(vis_for, monkeypatch, project, name)
    assert response.status_code == 200, "status"
    # The first line: the text is both streams of the real `now`, with the
    # system's line ends, and a leg that warns on the default encoding
    # adds its warnings after it.
    lines = response.get_json()["terminal_text"].splitlines()
    assert lines[:1] == [restored(name).rstrip("\n")], "the answer"
    assert path.read_text(encoding="utf-8") == ORIGINAL, "the restored content"


def test_restore_file_route_restores_a_stored_name_in_place(
    vis_for, monkeypatch, tmp_path
):
    """A stored name with ``%2F`` and ``..`` in it is one file of the
    project: the restore rewrites it under its literal name and creates
    nothing outside the store (which keeps the content it replaced)"""
    project, path = reader_project(tmp_path / "a" / "b", ENCODED_DOTS)
    path.write_text(CHANGED, encoding="utf-8")

    def files():
        return {p for p in tmp_path.rglob("*") if project.store not in p.parents}

    before = files()
    response = restore_from_the_vis(vis_for, monkeypatch, project, ENCODED_DOTS)
    created = sorted(str(p.relative_to(tmp_path)) for p in files() - before)
    assert created == [], "files the restore created"
    assert response.status_code == 200, "status"
    assert path.read_text(encoding="utf-8") == ORIGINAL, "the restored content"


# The `now` of a command: noWorkflow, never a module of the served project

# Modules of the standard library that `now` imports, as a project may name
# its own files; each one writes a marker when it is imported.
SHADOWING = ("json", "random", "logging")


def test_a_vis_command_runs_noworkflow_never_a_module_of_the_served_project(
    vis_for, tmp_path, monkeypatch
):
    """With the real ``now``, in a project that holds ``json.py``,
    ``random.py`` and ``logging.py``: the export answers the PROV document
    and none of them runs

    ``python -m`` puts its working directory first on ``sys.path``, and the
    command runs in the project; ``-P`` leaves it out.
    """
    project = build_weather(NowProject(tmp_path / "shadowed"))
    markers = {name: project.path / (name + ".imported") for name in SHADOWING}
    for name, marker in markers.items():
        project.write(name + ".py", "open({!r}, 'w').close()\n".format(str(marker)))
    vis = dataclasses.replace(vis_for(project), headers=FROM_THE_PAGE)
    monkeypatch.setattr(app, "dir", str(project.path), raising=False)
    monkeypatch.chdir(project.path)
    response = vis.get("/commands/prov/" + vis.trial_ids[-1])
    imported = sorted(name for name, marker in markers.items() if marker.exists())
    assert imported == [], "modules of the project that now imported"
    assert response.status_code == 200, "status"
    # A boolean: a PROV document names the user and the hostname.
    exported = "(" in response.get_json()["prov"]
    assert exported, "no PROV"


# now vis --dir: which store the commands run on


def test_prov_route_exports_the_served_store_wherever_the_server_runs(
    vis, tmp_path, monkeypatch
):
    """With the real ``now``: the vis serves the project's store, as ``now
    vis --dir <project>`` does, and the export reads that store from an
    empty working directory as from the project's own"""
    route = "/commands/prov/" + vis.trial_ids[-1]
    monkeypatch.setattr(app, "dir", str(vis.project.path))
    for where, cwd in (("elsewhere", tmp_path), ("the project", vis.project.path)):
        monkeypatch.chdir(cwd)
        answer = vis.json(route)
        # A boolean: a PROV document names the user and the hostname.
        exported = "(" in answer["prov"]
        assert exported, "no PROV from " + where


@pytest.mark.parametrize("name", list(COMMAND_ROUTES))
def test_command_route_runs_now_in_the_served_project(
    vis, commands, monkeypatch, tmp_path, name
):
    """``now`` runs in the directory of the served store, not in the
    server's working directory: push and pull take no ``--dir``, and a
    restore writes into the directory it runs in (#245)"""
    monkeypatch.setattr(app, "dir", str(vis.project.path))
    monkeypatch.chdir(tmp_path)
    vis.get(COMMAND_ROUTES[name](vis))
    cwd = commands.only_call.kwargs.get("cwd")
    assert cwd is not None and same_path(cwd, vis.project.path), "the cwd of now"


@pytest.mark.parametrize("given", ["relative-dir", "no-dir"])
def test_now_vis_runs_the_commands_in_the_directory_of_its_store(
    monkeypatch, tmp_path, given
):
    """``now vis`` keeps the absolute directory of the store it serves,
    from ``--dir`` or from where it starts, for the commands to run in"""
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(tmp_path if given == "relative-dir" else project)
    monkeypatch.setattr(app, "dir", None)
    monkeypatch.setitem(app.config, "NOW_VIS_HOST", "localhost")
    monkeypatch.setattr(app, "run", lambda **kwargs: None)
    cmd_vis.run(path="project" if given == "relative-dir" else None)
    assert os.path.isabs(app.dir), "an absolute directory"
    assert same_path(app.dir, project), "the directory of the store"


@pytest.mark.parametrize("name", list(COMMAND_ROUTES))
def test_command_route_runs_now_on_the_served_store(vis, commands, monkeypatch, name):
    """Every command runs on the store ``now vis`` serves (cwd or --dir)"""
    monkeypatch.setattr(app, "dir", str(vis.project.path))
    route = COMMAND_ROUTES[name](vis)
    vis.get(route)
    call = commands.only_call
    option = dir_option(call.args)
    assert runs_on(call, vis.project.path), (
        "ran now outside the served project: cwd {!r}, {}; GET {}, argv {}".format(
            call.kwargs.get("cwd"),
            "no --dir" if option is None else "--dir " + option,
            route,
            call.args,
        )
    )
