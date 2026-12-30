"""The rules for getting a whole group to agree to a plan."""
import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from typing import NamedTuple

LONGEST_COMMENT = 500
PATIENCE = 5  # Seconds to wait for someone else’s change to finish.
AGREED, CHANGE, WAITING, AGAIN = "agreed", "wants a change", "still to reply", "needs to look again"

TABLES = [
    """CREATE TABLE people (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        organiser INTEGER NOT NULL,
        link TEXT NOT NULL UNIQUE
    )""",
    """CREATE TABLE versions (
        version INTEGER PRIMARY KEY,
        details TEXT NOT NULL
    )""",
    """CREATE TABLE replies (
        person INTEGER NOT NULL REFERENCES people,
        version INTEGER NOT NULL REFERENCES versions,
        agrees INTEGER NOT NULL,
        comment TEXT NOT NULL,
        PRIMARY KEY (person, version)
    )""",
]


class Refused(Exception):
    """Nothing was saved. The message says why."""


class Changed(Refused):
    """The plan isn't the one this person was looking at."""


class Visitor(NamedTuple):
    id: int
    name: str
    organiser: bool


class Person(NamedTuple):
    name: str
    status: str
    comment: str
    saw: dict | None  # The plan as it was when they last replied.


class Plan(NamedTuple):
    version: int
    details: dict
    people: dict[int, Person]

    @property
    def finished(self):
        return all(person.status == AGREED for person in self.people.values())


@contextmanager
def transaction(database, begin="BEGIN"):
    connection = sqlite3.connect(database, timeout=PATIENCE, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(begin)
        with connection:
            yield connection
    finally:
        connection.close()


def writing(database):
    """Lock the plan before reading it, so it can't change between the check and the save."""
    return transaction(database, "BEGIN IMMEDIATE")


def scramble(link):
    """Only this is saved, so a copy of the database can't be used to reply as someone else."""
    return hashlib.sha256(link.encode()).hexdigest()


def exists(database):
    with transaction(database) as connection:
        return bool(connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'people'").fetchone())


def create(database, details, organiser, people):
    """Save a new plan, and return everyone's private link. They can't be read back later."""
    if not people:
        raise ValueError("Someone has to agree to the plan.")
    links = {name: secrets.token_urlsafe(24) for name in [organiser, *people]}
    if len(links) <= len(people):
        raise ValueError("Everyone needs a different name.")
    with writing(database) as connection:
        for table in TABLES:
            connection.execute(table)
        connection.executemany(
            "INSERT INTO people (name, organiser, link) VALUES (?, ?, ?)",
            [(name, name == organiser, scramble(link)) for name, link in links.items()],
        )
        connection.execute("INSERT INTO versions VALUES (1, ?)", (json.dumps(details),))
    return links


def find(database, link):
    """Whose link is this?"""
    with transaction(database) as connection:
        row = connection.execute("SELECT id, name, organiser FROM people WHERE link = ?", (scramble(link),)).fetchone()
    return Visitor(row[0], row[1], bool(row[2])) if row else None


def read(connection):
    current, details = connection.execute("SELECT version, details FROM versions ORDER BY version DESC").fetchone()
    people = {}
    for person, name, version, agrees, comment, saw in connection.execute(
        """SELECT id, name, replies.version, agrees, comment, details
        FROM people LEFT JOIN replies ON person = id LEFT JOIN versions ON versions.version = replies.version
        WHERE NOT organiser ORDER BY id, replies.version"""
    ):
        # Later replies replace earlier ones, but only a reply to the current version counts.
        if version is None:
            status = WAITING
        elif version != current:
            status = AGAIN
        else:
            status = AGREED if agrees else CHANGE
        people[person] = Person(name, status, comment or "", saw and json.loads(saw))
    return Plan(current, json.loads(details), people)


def look(database):
    with transaction(database) as connection:
        return read(connection)


def details_of(database, version):
    with transaction(database) as connection:
        row = connection.execute("SELECT details FROM versions WHERE version = ?", (version,)).fetchone()
    return json.loads(row[0]) if row else None


def reply(database, person, version, agrees, comment=""):
    """Save one person's reply to the version they were looking at."""
    comment = comment.replace("\r\n", "\n").strip()
    if not agrees and not comment:
        raise Refused("Say what you’d like changed, then send it again.")
    if len(comment) > LONGEST_COMMENT:
        raise Refused(f"Keep your comment to {LONGEST_COMMENT} characters.")

    with writing(database) as connection:
        plan = read(connection)
        if version != plan.version:
            raise Changed("The plan changed while you had this page open, so your reply wasn’t saved.")
        if plan.finished:
            if agrees:
                return  # They pressed the button twice.
            raise Refused("Everyone has already agreed, so replies can’t be changed.")
        connection.execute(
            """INSERT INTO replies (person, version, agrees, comment) VALUES (?, ?, ?, ?)
            ON CONFLICT (person, version) DO UPDATE SET agrees = excluded.agrees, comment = excluded.comment""",
            (person, version, agrees, comment),
        )


def change(database, version, details):
    """Save a new version of the plan. Replies to the old one stop counting."""
    for label, value in details.items():
        if not value:
            raise Refused(f"“{label}” can’t be empty.")

    with writing(database) as connection:
        plan = read(connection)
        if details == plan.details:
            return  # Nothing is different, so everyone's reply still counts.
        if version != plan.version:
            raise Changed("The plan changed while you had this page open, so yours wasn’t saved.")
        if plan.finished:
            raise Refused("Everyone has already agreed, so the plan can’t be changed.")
        connection.execute("INSERT INTO versions VALUES (?, ?)", (version + 1, json.dumps(details)))
