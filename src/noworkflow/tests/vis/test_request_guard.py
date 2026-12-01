# Copyright (c) 2026 Universidade Federal Fluminense (UFF)
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""The request guard of ``now vis`` (#220): which requests reach a route

``now vis`` has no authentication, and any web page open in the user's
browser can send it requests. ``refuse_foreign_requests`` (``views.py``)
runs before every route, for every method, and answers 403 unless:

- the Host names this server: a loopback name or address, or the address
  ``now vis --host`` binds to; bound to every interface (``0.0.0.0``,
  ``::``), also any IP address. A page that rebinds its DNS name to this
  machine sends that name (DNS rebinding);
- an Origin and a Referer, when present, are the server's own origin, and a
  Sec-Fetch-Site, when present, says the vis page or the user sent it.

The routes that start ``now``, and the routes that change the store that
only the vis page calls (the remotes, ``vis_page_only``), also need a
request that shows the vis page sent it (``from_the_vis_page``):
``Sec-Fetch-Site: same-origin``, or, without that header, an Origin or a
Referer of the server. The remotes tests write, so they run on a store of
the module's own.

A request accepted on the push route runs ``now`` once; one refused answers
403 and runs nothing (``subprocess.run`` is the ``commands`` recorder). The
Host goes in the WSGI environ (``HTTP_HOST``), so that a malformed or
missing one reaches the guard as a server would pass it. The store is the
shared two-trial one, read-only: the write the tests send creates an
experiment without a name, which the route refuses with 400 even when the
guard lets it through, so it never writes.
"""

import functools
import types
import uuid

import pytest

from noworkflow.now.cmd import cmd_vis
from noworkflow.now.persistence.models import Remote
from noworkflow.now.vis.views import app
from noworkflow.tests.e2e.harness import NowProject, build_weather

PUSH = "/commands/push/http://127.0.0.1:5001/experiments/remote-experiment"
# A route that starts nothing and answers 200 (the remotes of the store).
REMOTES = "/collab/remotes/getall"
# A write that the route itself refuses (an experiment needs a name).
NAMELESS_EXPERIMENT = {"name": "", "description": ""}
SERVER = "localhost:5000"
OWN = "http://" + SERVER
SAME_ORIGIN = {"Sec-Fetch-Site": "same-origin"}

# (the --host of now vis, the Host of the request): accepted.
ACCEPTED_HOSTS = {
    "localhost": ("localhost", "localhost"),
    "localhost-port": ("localhost", "localhost:5000"),
    "localhost-upper-case": ("localhost", "LocalHost:5000"),
    "ipv4-loopback": ("localhost", "127.0.0.1:5000"),
    "ipv4-loopback-no-port": ("localhost", "127.0.0.1"),
    "ipv4-loopback-range": ("localhost", "127.10.0.1:8080"),
    "ipv6-loopback": ("localhost", "[::1]:5000"),
    "ipv6-loopback-no-port": ("localhost", "[::1]"),
    "ipv6-loopback-long": ("localhost", "[0:0:0:0:0:0:0:1]:5000"),
    "ipv4-mapped-loopback": ("localhost", "[::ffff:127.0.0.1]:5000"),
    "another-port": ("localhost", "localhost:9999"),
    "bound-name": ("myhost.lan", "myhost.lan:5000"),
    "bound-name-upper-case": ("myhost.lan", "MyHost.LAN:5000"),
    "bound-name-loopback-too": ("myhost.lan", "localhost:5000"),
    "bound-address": ("192.168.1.10", "192.168.1.10:5000"),
    "bound-ipv6": ("fe80::1", "[fe80::1]:5000"),
    "wildcard-lan-address": ("0.0.0.0", "192.168.1.10:5000"),
    "wildcard-ipv6-address": ("0.0.0.0", "[fe80::1]:5000"),
    "wildcard-its-own-literal": ("0.0.0.0", "0.0.0.0:5000"),
    "ipv6-wildcard-lan-address": ("::", "10.0.0.1:5000"),
    "empty-wildcard-lan-address": ("", "10.0.0.1:5000"),
}
# (the --host of now vis, the Host of the request): refused.
REFUSED_HOSTS = {
    "foreign-name": ("localhost", "evil.example"),
    "foreign-name-port": ("localhost", "evil.example:5000"),
    "loopback-subdomain": ("localhost", "localhost.evil.example:5000"),
    "localhost-subdomain": ("localhost", "evil.localhost:5000"),
    "name-that-resolves-to-loopback": ("localhost", "127.0.0.1.nip.io:5000"),
    "localhost-trailing-dot": ("localhost", "localhost.:5000"),
    "lan-address": ("localhost", "192.168.1.10:5000"),
    "unspecified-address": ("localhost", "0.0.0.0:5000"),
    "credentials-then-loopback": ("localhost", "evil.example@localhost:5000"),
    "loopback-then-credentials": ("localhost", "localhost:5000@evil.example"),
    "path": ("localhost", "localhost/evil"),
    "space": ("localhost", "localhost evil.example"),
    "bad-port": ("localhost", "localhost:http"),
    "empty-port": ("localhost", "localhost:"),
    "unclosed-bracket": ("localhost", "[::1:5000"),
    "empty": ("localhost", ""),
    "missing": ("localhost", None),
    "another-name-than-bound": ("myhost.lan", "otherhost.lan:5000"),
    "address-of-a-bound-name": ("myhost.lan", "192.168.1.10:5000"),
    "another-address-than-bound": ("192.168.1.10", "192.168.1.11:5000"),
    "name-of-a-bound-address": ("192.168.1.10", "myhost.lan:5000"),
    "wildcard-name": ("0.0.0.0", "myhost.lan:5000"),
    "wildcard-foreign-name": ("0.0.0.0", "evil.example:5000"),
    "ipv6-wildcard-foreign-name": ("::", "evil.example:5000"),
}

# Headers of a request to http://localhost:5000: accepted on every route,
# and they show the vis page sent it.
FROM_THE_PAGE = {
    "fetch": {"Sec-Fetch-Site": "same-origin"},
    "fetch-with-referer": {"Sec-Fetch-Site": "same-origin", "Referer": OWN + "/"},
    "post-fetch": {"Sec-Fetch-Site": "same-origin", "Origin": OWN},
    "older-browser-referer": {"Referer": OWN + "/experiments/x/?tab=1"},
    "older-browser-origin": {"Origin": OWN},
    "upper-case-origin": {"Origin": "HTTP://LOCALHOST:5000"},
}
# Headers of a request to http://localhost:5000 that another page may have
# sent: refused on every route.
FOREIGN = {
    "origin": {"Origin": "http://evil.example"},
    "origin-null": {"Origin": "null"},
    "origin-another-port": {"Origin": "http://localhost:5001"},
    "origin-another-scheme": {"Origin": "https://localhost:5000"},
    "origin-another-loopback-name": {"Origin": "http://127.0.0.1:5000"},
    "origin-credentials": {"Origin": "http://localhost:5000@evil.example"},
    "origin-backslash": {"Origin": "http://evil.example\\@localhost:5000"},
    "origin-malformed": {"Origin": "http://[::1"},
    "referer": {"Referer": "http://evil.example/page"},
    "referer-prefix": {"Referer": "http://localhost:5000.evil.example/"},
    "referer-credentials": {"Referer": "http://localhost:5000@evil.example/"},
    "referer-with-same-origin-site": {
        "Sec-Fetch-Site": "same-origin",
        "Referer": "http://evil.example/",
    },
    "cross-site": {"Sec-Fetch-Site": "cross-site"},
    "same-site": {"Sec-Fetch-Site": "same-site"},
    "cross-site-with-own-referer": {
        "Sec-Fetch-Site": "cross-site",
        "Referer": OWN + "/",
    },
}
# Headers of a request to http://localhost:5000 that passes the guard but
# does not show the vis page sent it: refused where `now` would run.
NO_PAGE = {
    "nothing": {},
    "user-navigation": {"Sec-Fetch-Site": "none"},
    "user-navigation-with-referer": {"Sec-Fetch-Site": "none", "Referer": OWN + "/"},
}


def request(vis, route, host=SERVER, headers=None, method="get"):
    """A request to ``route`` with ``host`` as its Host header (None: none);
    a POST sends ``NAMELESS_EXPERIMENT``"""
    if method == "get":
        send = vis.get
    else:
        send = functools.partial(vis.post, json=NAMELESS_EXPERIMENT)
    return send(route, headers=headers or {}, environ_overrides={"HTTP_HOST": host})


@pytest.mark.parametrize("name", list(ACCEPTED_HOSTS))
def test_accepts_a_host_that_names_the_server(vis, commands, monkeypatch, name):
    """A Host that names the loopback or the --host the server was started
    with reaches the route, and the push runs"""
    bound, host = ACCEPTED_HOSTS[name]
    monkeypatch.setitem(app.config, "NOW_VIS_HOST", bound)
    response = request(vis, PUSH, host=host, headers=SAME_ORIGIN)
    assert response.status_code == 200, "status"
    assert len(commands.calls) == 1, "subprocess.run calls"


@pytest.mark.parametrize("name", list(REFUSED_HOSTS))
def test_rejects_requests_whose_host_is_not_loopback_or_the_bound_host(
    vis, commands, monkeypatch, name
):
    """Any other Host, a malformed or a missing one included, is refused
    with 403 before the route, and nothing runs"""
    bound, host = REFUSED_HOSTS[name]
    monkeypatch.setitem(app.config, "NOW_VIS_HOST", bound)
    response = request(vis, PUSH, host=host, headers=SAME_ORIGIN)
    assert response.status_code == 403, "status"
    assert commands.calls == [], "subprocess.run calls"


def test_rejects_a_rebound_page_that_names_itself_everywhere(vis, commands):
    """DNS rebinding: a page of evil.example rebound to this machine sends
    its own name as Host, Origin and Referer, all consistent, and a
    same-origin Sec-Fetch-Site; the Host alone refuses it"""
    rebound = "http://evil.example:5000"
    headers = {"Sec-Fetch-Site": "same-origin", "Origin": rebound}
    headers["Referer"] = rebound + "/"
    response = request(vis, PUSH, host="evil.example:5000", headers=headers)
    assert response.status_code == 403, "status"
    assert commands.calls == [], "subprocess.run calls"


@pytest.mark.parametrize("name", list(FROM_THE_PAGE))
def test_accepts_the_requests_of_the_vis_page(vis, commands, name):
    """An Origin or a Referer of the server, or a same-origin
    Sec-Fetch-Site, runs the command"""
    response = request(vis, PUSH, headers=FROM_THE_PAGE[name])
    assert response.status_code == 200, "status"
    assert len(commands.calls) == 1, "subprocess.run calls"


@pytest.mark.parametrize("name", list(FOREIGN))
def test_rejects_requests_from_another_origin(vis, commands, name):
    """An Origin or a Referer of another origin, or a Sec-Fetch-Site of
    another site, is refused with 403, and nothing runs"""
    response = request(vis, PUSH, headers=FOREIGN[name])
    assert response.status_code == 403, "status"
    assert commands.calls == [], "subprocess.run calls"


@pytest.mark.parametrize("name", list(FOREIGN))
def test_rejects_requests_from_another_origin_on_routes_that_run_nothing(vis, name):
    """The guard runs before every route, not only the ones that start
    ``now``: the routes that read the store refuse the same requests"""
    response = request(vis, REMOTES, headers=FOREIGN[name])
    assert response.status_code == 403, "status"


@pytest.mark.parametrize("name", list(NO_PAGE))
def test_commands_run_only_for_the_vis_page(vis, commands, name):
    """A request that does not show the vis page sent it (no header that
    names a page, or a navigation the user started) never runs ``now``"""
    response = request(vis, PUSH, headers=NO_PAGE[name])
    assert response.status_code == 403, "status"
    assert commands.calls == [], "subprocess.run calls"


@pytest.mark.parametrize("name", list(NO_PAGE))
def test_routes_that_run_nothing_answer_a_request_that_names_no_page(vis, name):
    """What ``now push`` and ``now pull`` send to a collaboration server,
    and what the user opens in the address bar, names no page: the routes
    that start nothing answer it"""
    response = request(vis, REMOTES, headers=NO_PAGE[name])
    assert response.status_code == 200, "status"


@pytest.mark.parametrize(
    "method, route",
    [("get", "/"), ("get", REMOTES), ("post", "/experiments")],
    ids=["page", "read", "write"],
)
def test_rejects_requests_to_a_foreign_host_on_every_route(vis, method, route):
    """A foreign Host is refused before the page, a read and a write"""
    response = request(
        vis, route, host="evil.example:5000", headers=SAME_ORIGIN, method=method
    )
    assert response.status_code == 403, "status"


def test_rejects_a_cross_site_post(vis):
    """A form another site posts carries its Origin: refused before the
    route"""
    response = request(
        vis,
        "/experiments",
        headers={"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"},
        method="post",
    )
    assert response.status_code == 403, "status"


def test_now_vis_hands_its_host_to_the_guard(monkeypatch, tmp_path):
    """``now vis --host H`` makes H the name the guard accepts besides the
    loopback"""
    monkeypatch.setitem(app.config, "NOW_VIS_HOST", "localhost")
    monkeypatch.setattr(app, "dir", None, raising=False)
    started = []
    monkeypatch.setattr(app, "run", lambda **kwargs: started.append(kwargs))
    cmd_vis.run(path=str(tmp_path), port=5999, host="myhost.lan")
    assert started and started[0]["host"] == "myhost.lan", "the address bound"
    assert app.config["NOW_VIS_HOST"] == "myhost.lan", "the host of the guard"


# Routes that change the store and that only the vis page calls (#220): the
# remotes, two of them by GET. `now push` and `now pull` never call them.

# How each route is sent, and whether the store shows its change, for the
# remote of the test.
REMOTE_ROUTES = {
    "add": (
        "post",
        lambda url: "/collab/remotes/add/added/{}/x".format(url),
        lambda url: remote_names(url + "/x") == ["added"],
    ),
    "edit": (
        "get",
        lambda url: "/collab/remotes/edit/renamed/" + url,
        lambda url: remote_names(url) == ["renamed"],
    ),
    "delete": (
        "get",
        lambda url: "/collab/remotes/delete/" + url,
        lambda url: remote_names(url) == [],
    ),
}
# Requests that pass the guard but do not show the vis page sent them: the
# --host of now vis, the Host and the headers.
NOT_FROM_THE_PAGE = {
    "nothing": ("localhost", SERVER, {}),
    "user-navigation": ("localhost", SERVER, {"Sec-Fetch-Site": "none"}),
    "wildcard-bind-nothing": ("0.0.0.0", "0.0.0.0:5000", {}),
    "lan-address-nothing": ("0.0.0.0", "192.168.1.10:5000", {}),
}


def remote_names(url):
    """The names of the remotes of the store whose URL is ``url``"""
    return [remote.name for remote in Remote.all() if remote.server_url == url]


@pytest.fixture(scope="module")
def _remotes_store(tmp_path_factory):
    return build_weather(NowProject(tmp_path_factory.mktemp("remotes")))


@pytest.fixture
def remote(_remotes_store, vis_for):
    """A store of the module's own, and the URL of a remote added to it for
    the test"""
    vis = vis_for(_remotes_store)
    url = "http://collab.example:5000/experiments/" + uuid.uuid4().hex
    Remote.create(url, "team")
    return types.SimpleNamespace(vis=vis, url=url)


def send_to_remote_route(remote, name, host, headers):
    method, build, _ = REMOTE_ROUTES[name]
    send = remote.vis.get if method == "get" else remote.vis.post
    return send(
        build(remote.url), headers=headers, environ_overrides={"HTTP_HOST": host}
    )


@pytest.mark.parametrize("request_name", list(NOT_FROM_THE_PAGE))
@pytest.mark.parametrize("name", list(REMOTE_ROUTES))
def test_routes_that_change_the_remotes_refuse_a_request_not_from_the_vis_page(
    remote, monkeypatch, name, request_name
):
    """A request that names no page (an image of another site with its
    Referer hidden, a link opened from another application), to the
    loopback or to a server bound to every interface, is refused with 403
    and the remotes stay as they were"""
    bound, host, headers = NOT_FROM_THE_PAGE[request_name]
    monkeypatch.setitem(app.config, "NOW_VIS_HOST", bound)
    response = send_to_remote_route(remote, name, host, headers)
    changed = REMOTE_ROUTES[name][2](remote.url)
    assert response.status_code == 403, "status"
    assert not changed, "the remotes changed"


@pytest.mark.parametrize("name", list(REMOTE_ROUTES))
def test_routes_that_change_the_remotes_answer_the_vis_page(remote, name):
    """The vis page's own request changes the remotes"""
    response = send_to_remote_route(remote, name, SERVER, SAME_ORIGIN)
    assert response.status_code == 200, "status"
    assert REMOTE_ROUTES[name][2](remote.url), "the remotes did not change"
