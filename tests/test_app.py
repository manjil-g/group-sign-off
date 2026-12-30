import io
import re
import sqlite3
import subprocess
import sys
import urllib.request
from base64 import b64encode
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

import pytest

import signoff
from app import make_app
from conftest import DETAILS
from signoff import AGAIN, AGREED, CHANGE, WAITING


class Response:
    def __init__(self, app, method, path, body=b"", **extra):
        environ = {
            "REQUEST_METHOD": method, "SCRIPT_NAME": "", "PATH_INFO": path, "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body), **extra,
        }
        setup_testing_defaults(environ)
        if not extra:
            app = validator(app)  # Checks the app follows the rules every Python web server expects.
        parts = app(environ, self.start)
        self.text = b"".join(parts).decode()
        if not extra:
            parts.close()

    def start(self, status, headers, error=None):
        self.status, self.headers = int(status[:3]), dict(headers)


@pytest.fixture
def visit(group):
    app = make_app(group.database)

    def visit(name, method="GET", **form):
        return Response(app, method, "/" + group.links[name], urlencode(form).encode() if form else b"")

    visit.app = app
    return visit


def heading(page):
    return re.search("<h1>(.*?)</h1>", page.text)[1]


def test_the_page_says_who_is_still_to_reply(group, visit):
    assert heading(visit("Ana")) == "Waiting for Ana, Ben and Chloe"
    group.agree("Ana")
    page = visit("Sam")
    assert heading(page) == "Waiting for Ben and Chloe"
    assert page.text.count("Still to reply") == 2 and page.text.count("Agreed") == 1
    group.agree("Ben")
    assert heading(visit("Ana")) == "Waiting for Chloe"
    assert "Your reply" in visit("Ana").text and "Your reply" not in visit("Sam").text


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_opening_a_link_never_counts_as_agreeing(group, visit, method):
    """Email programs open links to check they're safe."""
    for name in group.links:
        assert visit(name, method).status == 200
    assert set(group.status().values()) == {WAITING}


def test_head_sends_no_page(visit):
    assert visit("Ana", "HEAD").text == ""


def test_agreeing(group, visit):
    page = visit("Ana", "POST", version=1, answer="agree", comment="Looks good")
    assert (page.status, page.headers["Location"], page.text) == (303, "/" + group.links["Ana"], "")
    assert group.status()["Ana"] == AGREED
    assert "Looks good" in visit("Ben").text


def test_asking_for_a_change(group, visit):
    assert visit("Ben", "POST", version=1, answer="change", comment="Can we start later?").status == 303
    assert group.status()["Ben"] == CHANGE
    assert heading(visit("Sam")) == "Ben would like a change"


def test_a_missing_reason_is_explained(group, visit):
    page = visit("Ben", "POST", version=1, answer="change", comment="")
    assert page.status == 422
    assert "Say what you’d like changed" in page.text and "<title>Not saved" in page.text
    assert group.status()["Ben"] == WAITING


def test_a_reply_from_an_old_page_is_refused_and_kept(group, visit):
    group.change(Where="Riverside park")
    page = visit("Ana", "POST", version=1, answer="agree", comment="See you there")
    assert page.status == 409
    assert "The plan changed while you had this page open" in page.text
    assert "Village hall" in page.text and "Riverside park" in page.text  # What it was, and what it is now.
    assert ">\nSee you there</textarea>" in page.text  # Browsers skip that first new line.
    assert 'name="version" value="2"' in page.text
    assert group.status()["Ana"] == WAITING


def test_people_see_what_changed_since_they_replied(group, visit):
    group.agree("Ana")
    assert "Village hall" in visit("Ben").text
    group.change(Where="Riverside park")
    assert group.status()["Ana"] == AGAIN
    assert re.findall("<del>(.*?)</del>", visit("Ana").text) == ["Village hall"]
    assert "<del>" not in visit("Ben").text  # Ben hasn't replied, so nothing has changed for him.


def test_a_request_stays_visible_after_the_plan_changes(group, visit):
    signoff.reply(group.database, group.id("Ben"), 1, False, "Can we start later?")
    group.change(Where="Riverside park")
    assert "Last time: <q>Can we start later?</q>" in visit("Sam").text


def test_the_organiser_can_change_the_plan(group, visit):
    page = visit("Sam", "POST", version=1, detail0="Club open day", detail1="  Riverside   park ", detail2="£1,500")
    assert page.status == 303
    assert group.plan().details == {**DETAILS, "Where": "Riverside park"}


def test_the_organiser_is_told_what_changing_it_does(group, visit):
    assert "start again" not in visit("Sam").text
    group.agree("Ana")
    assert "start again" in visit("Sam").text


def test_an_empty_detail_is_explained(group, visit):
    page = visit("Sam", "POST", version=1, detail0="Club open day", detail1="", detail2="£2,000")
    assert page.status == 422
    assert "“Where” can’t be empty." in page.text and 'value="£2,000"' in page.text
    assert group.plan().details == DETAILS


def test_an_old_organiser_page_cant_overwrite(group, visit):
    group.change(Where="Riverside park")
    page = visit("Sam", "POST", version=1, detail0="Club open day", detail1="School field", detail2="£1,500")
    assert page.status == 409
    assert 'value="School field"' in page.text and "Riverside park" in page.text
    assert group.plan().details["Where"] == "Riverside park"


def test_only_the_organiser_can_change_the_plan(group, visit):
    assert visit("Ana", "POST", version=1, detail0="a", detail1="b", detail2="c").status == 400
    assert visit("Sam", "POST", version=1, answer="agree").status == 422
    assert group.plan().details == DETAILS and set(group.status().values()) == {WAITING}


def test_a_finished_plan_has_no_forms(group, visit):
    group.agree("Ana", "Ben", "Chloe")
    for name in "Ana", "Sam":
        page = visit(name)
        assert heading(page) == "Everyone has agreed"
        assert "<form" not in page.text
    page = visit("Ana", "POST", version=1, answer="change", comment="Wait")
    assert page.status == 409 and "already agreed" in page.text


def test_everything_typed_is_shown_as_text(group, visit):
    nasty = "</textarea><script>alert(1)</script>\"'&"
    group.change(Where=nasty)
    visit("Ana", "POST", version=2, answer="change", comment=nasty)
    group.change(version=2, Where=nasty + "!")
    pages = [visit(name).text for name in group.links]
    pages.append(visit("Ana", "POST", version=1, answer="agree", comment=nasty).text)
    pages.append(visit("Sam", "POST", version=1, detail0=nasty, detail1=nasty, detail2="").text)
    for page in pages:
        assert "<script" not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize("path", ["/", "/nope", "/style.css", "/é"])
def test_other_addresses_give_nothing_away(visit, path):
    page = Response(visit.app, "GET", path.encode().decode("latin-1"))
    assert page.status == 404
    assert "Ana" not in page.text and "Village hall" not in page.text


@pytest.mark.parametrize("body", [
    b"", b"answer=agree", b"version=one&answer=agree", b"version=1", b"version=1&answer=maybe",
    b"version=1&answer=agree&comment=%ff", b"version=1&answer=agree&comment=" + b"x" * 20_000,
])
def test_broken_forms_save_nothing(group, visit, body):
    assert Response(visit.app, "POST", "/" + group.links["Ana"], body).status == 400
    assert group.status()["Ana"] == WAITING


@pytest.mark.parametrize("length", ["", "-1", "lots", "9" * 5000, "60"])
def test_a_form_that_arrives_incomplete_saves_nothing(group, visit, length):
    body = b"version=1&answer=agree&comment=Only if"
    assert Response(visit.app, "POST", "/" + group.links["Ana"], body, CONTENT_LENGTH=length).status == 400
    assert group.status()["Ana"] == WAITING


def test_other_methods_are_refused(visit):
    page = visit("Ana", "DELETE")
    assert (page.status, page.headers["Allow"]) == (405, "GET, HEAD, POST")


def test_links_dont_leak(visit):
    headers = visit("Ana").headers
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_browsers_use_the_style_and_nothing_else(visit):
    page = visit("Ana")
    style = re.search("<style>(.*?)</style>", page.text, re.DOTALL)[1]
    code = b64encode(sha256(style.encode()).digest()).decode()
    assert f"style-src 'sha256-{code}'" in page.headers["Content-Security-Policy"]


def test_browsers_stop_at_the_comment_limit(visit):
    assert f'maxlength="{signoff.LONGEST_COMMENT}"' in visit("Ana").text


def test_a_busy_database_asks_you_to_try_again(group, visit, monkeypatch):
    monkeypatch.setattr(signoff, "PATIENCE", 0.05)
    with closing(sqlite3.connect(group.database, isolation_level=None)) as other:
        other.execute("BEGIN EXCLUSIVE")
        page = visit("Ana", "POST", version=1, answer="agree")
    assert page.status == 503 and "Nothing was saved" in page.text
    assert group.status()["Ana"] == WAITING


@pytest.fixture
def start(tmp_path):
    running = []

    def start(*options):
        command = [sys.executable, "-u", str(Path(__file__).parent.parent / "app.py"), "--database", str(tmp_path / "demo.db"), *options]
        running.append(subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
        return running[-1]

    yield start
    for process in running:
        process.kill()
        process.communicate()


def read_until(process, text):
    lines = []
    while line := process.stdout.readline():
        lines.append(line)
        if text in line:
            return "".join(lines)
    raise AssertionError("It stopped early: " + "".join(lines))


def test_the_whole_thing_for_real(start):
    server = start("--port", "0")
    links = dict(re.findall(r"- (\w+).*?: (http\S+)", read_until(server, "Ctrl+C")))
    assert list(links) == ["Sam", "Ana", "Ben", "Chloe", "Dev"]
    for name in "Ana", "Ben", "Chloe", "Dev":
        with urllib.request.urlopen(links[name], urlencode({"version": 1, "answer": "agree"}).encode(), timeout=5) as page:
            text = page.read().decode()
    assert "<h1>Everyone has agreed</h1>" in text
    server.terminate()
    printed = server.communicate(timeout=5)[0]
    assert not any(link.rsplit("/")[-1] in printed for link in links.values())  # Private links stay out of the log.

    again = start("--port", "0")
    assert "Carrying on" in read_until(again, "Ctrl+C")
    port = re.search(r"127\.0\.0\.1:(\d+)", links["Ana"])[1]
    assert port != "0"


def test_a_port_in_use_doesnt_lose_the_links(start, tmp_path):
    port = re.search(r"127\.0\.0\.1:(\d+)", read_until(start("--port", "0", "--database", str(tmp_path / "first.db")), "Ctrl+C"))[1]
    second = start("--port", port)
    assert "port" in second.communicate(timeout=10)[0]
    assert second.returncode == 1
    assert not (tmp_path / "demo.db").exists()  # So the links are still shown next time.


def test_a_file_that_isnt_a_plan_is_explained(start, tmp_path):
    (tmp_path / "demo.db").write_text("Shopping list: eggs, flour, and enough sugar for everybody" * 20)
    process = start("--port", "0")
    printed = process.communicate(timeout=10)[0]
    assert process.returncode == 1 and "demo.db" in printed and "Traceback" not in printed
