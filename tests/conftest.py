import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import signoff

DETAILS = {"What": "Club open day", "Where": "Village hall", "Budget": "£1,500"}


class Group:
    """A plan with an organiser and three people who need to agree."""

    def __init__(self, database):
        self.database = database
        self.links = signoff.create(database, DETAILS, "Sam", ["Ana", "Ben", "Chloe"])

    def id(self, name):
        return signoff.find(self.database, self.links[name]).id

    def plan(self):
        return signoff.look(self.database)

    def status(self):
        return {person.name: person.status for person in self.plan().people.values()}

    def agree(self, *names, version=1):
        for name in names:
            signoff.reply(self.database, self.id(name), version, True)

    def change(self, version=1, **details):
        signoff.change(self.database, version, {**DETAILS, **details})


@pytest.fixture
def group(tmp_path):
    return Group(tmp_path / "test.db")
