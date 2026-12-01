# Copyright (c) 2016 Universidade Federal Fluminense (UFF)
# Copyright (c) 2016 Polytechnic Institute of New York University.
# This file is part of noWorkflow.
# Please, consult the license terms in the LICENSE file.
"""'now vis' command"""

from __future__ import absolute_import, division, print_function, unicode_literals

import os
import threading
import webbrowser

from ..persistence import persistence_config
from .command import Command


def run(path=None, browser=False, port=5000, debug=False, host="localhost"):
    """Open Flask server"""
    if browser:
        url = "http://127.0.0.1:{0}".format(port)
        print(url)
        threading.Timer(1.25, lambda: webbrowser.open(url)).start()
    from ..vis.views import app

    # Where the /commands/* routes run `now`: the store this server serves
    # (#356), whatever directory the server works in later
    app.dir = os.path.abspath(path or os.getcwd())
    # The request guard accepts this name as the server's, besides the
    # loopback (#220)
    app.config["NOW_VIS_HOST"] = host
    app.run(port=port, debug=debug, threaded=True, host=host)


class Vis(Command):
    """Open visualization tool"""

    def add_arguments(self):
        add_arg = self.add_argument
        add_arg(
            "-p", "--port", nargs="?", type=int, default=5000, help="sets server port"
        )
        add_arg("-d", "--debug", action="store_true", help="debug mode")
        add_arg("-b", "--browser", action="store_true", help="opens browser")
        add_arg("--host", type=str, default="localhost", help="host")
        add_arg(
            "--dir",
            type=str,
            help="set project path where is the database. Default to current directory",
        )
        add_arg(
            "--force",
            type=str,
            default="false",
            help="If force is set to true, it creates provenance database if not exists.",
        )
        add_arg("--content-engine", type=str, help="set the content database engine")

    def execute(self, args):
        persistence_config.content_engine = args.content_engine
        if args.force == "true":
            persistence_config.connect(args.dir or os.getcwd())
        else:
            persistence_config.connect_existing(args.dir or os.getcwd())
        run(
            path=args.dir,
            browser=args.browser,
            port=args.port,
            debug=args.debug,
            host=args.host,
        )
