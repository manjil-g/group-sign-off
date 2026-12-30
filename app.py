"""Ask a group to agree to a plan, and see who's still to reply."""
import argparse
import sqlite3
import sys
from http import HTTPStatus
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

import signoff
from pages import STYLE_CODE, message, plan_page

LARGEST_FORM = 10_000  # Bytes.
HEADERS = [
    ("Content-Type", "text/html; charset=utf-8"),
    # The address is what lets someone in, so keep it out of caches and away from other sites.
    ("Cache-Control", "no-store"),
    ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy", f"default-src 'none'; style-src '{STYLE_CODE}'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
]

# The club and everyone in it are made up.
PLAN = {"What": "Club open day", "When": "Saturday 12 June 2027, 10am to 3pm", "Where": "Village hall", "Budget": "£1,500"}
ORGANISER, PEOPLE = "Sam", ["Ana", "Ben", "Chloe", "Dev"]


def read_form(environ):
    """Read a form, or raise ValueError unless all of it arrived."""
    length = int(environ.get("CONTENT_LENGTH") or 0)
    if not 0 < length <= LARGEST_FORM:
        raise ValueError("That isn’t a size this expects.")
    body = environ["wsgi.input"].read(length)
    if len(body) < length:
        raise ValueError("The end is missing.")
    fields = parse_qs(body.decode("ascii"), keep_blank_values=True, errors="strict")
    return {name: values[0] for name, values in fields.items()}


def save(database, visitor, environ):
    """Save what they sent. Returns a page only if something was wrong with it."""
    broken = HTTPStatus.BAD_REQUEST, message("That didn’t arrive properly", "Nothing was saved. Go back, reload the page and try again.")
    try:
        form = read_form(environ)
        version = int(form["version"])
    except (KeyError, ValueError):
        return broken

    typed = None
    try:
        if visitor.organiser:
            labels = signoff.look(database).details
            typed = {label: " ".join(form.get(f"detail{i}", "").split()) for i, label in enumerate(labels)}
            signoff.change(database, version, typed)
        elif form.get("answer") in ("agree", "change"):
            typed = form.get("comment", "")
            signoff.reply(database, visitor.id, version, form["answer"] == "agree", typed)
        else:
            return broken
    except signoff.Refused as problem:
        plan = signoff.look(database)
        moved_on = isinstance(problem, signoff.Changed) or plan.finished
        before = signoff.details_of(database, version) if moved_on else None
        return HTTPStatus.CONFLICT if moved_on else HTTPStatus.UNPROCESSABLE_ENTITY, plan_page(plan, visitor, str(problem), typed, before)


def respond(database, environ):
    """Work out the status, any extra headers and the page."""
    method, link = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "").removeprefix("/")
    if method not in ("GET", "HEAD", "POST"):
        return HTTPStatus.METHOD_NOT_ALLOWED, [("Allow", "GET, HEAD, POST")], message("That won’t work here", "Open your link in a browser instead.")
    try:
        visitor = signoff.find(database, link)
        if not visitor:
            return HTTPStatus.NOT_FOUND, [], message("Check your link", "Everyone in the group has their own private link. This isn’t one of them.")
        # Only pressing a button replies. Email programs open links by themselves to check they're safe.
        if method == "POST":
            if problem := save(database, visitor, environ):
                return problem[0], [], problem[1]
            return HTTPStatus.SEE_OTHER, [("Location", f"/{link}")], ""
        return HTTPStatus.OK, [], plan_page(signoff.look(database), visitor)
    except sqlite3.OperationalError:
        return HTTPStatus.SERVICE_UNAVAILABLE, [], message("Try again in a moment", "Nothing was saved, because too much was happening at once.")


def make_app(database):
    def app(environ, start_response):
        status, extra, text = respond(database, environ)
        start_response(f"{status.value} {status.phrase}", HEADERS + extra)
        return [] if environ["REQUEST_METHOD"] == "HEAD" else [text.encode()]

    return app


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Handler(WSGIRequestHandler):
    def log_message(self, *details):
        """Log nothing, because the address is someone's private link."""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("signoff.db"), help="where to keep the plan (signoff.db)")
    parser.add_argument("--port", type=int, default=8000, help="where to serve it (8000)")
    options = parser.parse_args(argv)

    # Start listening first. The links are only shown once, so nothing should go wrong after they're made.
    try:
        server = Server(("127.0.0.1", options.port), Handler)
    except (OSError, OverflowError):
        print(f"Couldn’t use port {options.port}. Try another with --port.", file=sys.stderr)
        return 1
    with server:
        server.set_app(make_app(options.database))
        try:
            if signoff.exists(options.database):
                print(f"Carrying on with {options.database.name}. Everyone’s link still works.")
                print("Links are only shown once. If you’ve lost them, delete that file to start again.")
            else:
                print("Everyone has their own private link:")
                for name, link in signoff.create(options.database, PLAN, ORGANISER, PEOPLE).items():
                    print(f"- {name}{' (organiser)' if name == ORGANISER else ''}: http://127.0.0.1:{server.server_port}/{link}")
        except sqlite3.Error as error:
            print(f"Couldn’t use {options.database.name}: {error}.", file=sys.stderr)
            return 1
        print("Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
