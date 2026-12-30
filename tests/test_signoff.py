import sqlite3
import threading
from contextlib import closing

import pytest

import signoff
from conftest import DETAILS
from signoff import AGAIN, AGREED, CHANGE, WAITING, Changed, Refused


def test_nobody_has_replied_at_first(group):
    assert group.status() == {"Ana": WAITING, "Ben": WAITING, "Chloe": WAITING}
    assert group.plan().details == DETAILS
    assert not group.plan().finished


def test_it_finishes_only_when_everyone_agrees(group):
    group.agree("Ana", "Ben")
    assert group.status() == {"Ana": AGREED, "Ben": AGREED, "Chloe": WAITING}
    assert not group.plan().finished
    group.agree("Chloe")
    assert group.plan().finished


def test_asking_for_a_change_isnt_agreeing(group):
    group.agree("Ana", "Ben")
    signoff.reply(group.database, group.id("Chloe"), 1, False, "  Can we start later?  ")
    assert group.status()["Chloe"] == CHANGE
    assert group.plan().people[group.id("Chloe")].comment == "Can we start later?"
    assert not group.plan().finished


@pytest.mark.parametrize("comment", ["", "   ", "\r\n"])
def test_asking_for_a_change_needs_a_reason(group, comment):
    with pytest.raises(Refused, match="Say what"):
        signoff.reply(group.database, group.id("Ana"), 1, False, comment)
    assert group.status()["Ana"] == WAITING


def test_long_comments_are_refused_rather_than_cut(group):
    signoff.reply(group.database, group.id("Ana"), 1, True, "x" * 498 + "\r\n" + "y")  # Browsers count a new line as one.
    with pytest.raises(Refused, match="500"):
        signoff.reply(group.database, group.id("Ben"), 1, True, "x" * 501)
    assert group.status() == {"Ana": AGREED, "Ben": WAITING, "Chloe": WAITING}


def test_people_can_change_their_mind_until_it_finishes(group):
    group.agree("Ana")
    signoff.reply(group.database, group.id("Ana"), 1, False, "It’s too expensive")
    assert group.status()["Ana"] == CHANGE
    group.agree("Ana", "Ben", "Chloe")
    with pytest.raises(Refused, match="already agreed"):
        signoff.reply(group.database, group.id("Ana"), 1, False, "Wait")
    assert group.plan().finished


def test_pressing_agree_twice_is_harmless(group):
    group.agree("Ana", "Ben", "Chloe", "Chloe")
    assert group.plan().finished


def test_changing_the_plan_means_everyone_looks_again(group):
    group.agree("Ana", "Ben")
    group.change(Where="Riverside park")
    plan = group.plan()
    assert (plan.version, plan.details["Where"]) == (2, "Riverside park")
    assert group.status() == {"Ana": AGAIN, "Ben": AGAIN, "Chloe": WAITING}
    assert plan.people[group.id("Ana")].saw == DETAILS  # So the page can show what changed.
    group.agree("Chloe", version=2)
    assert not group.plan().finished
    group.agree("Ana", "Ben", version=2)
    assert group.plan().finished


def test_changing_it_back_still_needs_new_replies(group):
    group.agree("Ana")
    group.change(Where="Riverside park")
    group.change(version=2)
    assert group.plan().details == DETAILS
    assert group.status()["Ana"] == AGAIN


def test_saving_without_a_change_keeps_the_replies(group):
    group.agree("Ana")
    group.change()
    assert group.plan().version == 1
    assert group.status()["Ana"] == AGREED


def test_saving_the_same_change_twice_is_harmless(group):
    group.change(Where="Riverside park")
    group.change(Where="Riverside park")
    assert group.plan().version == 2


def test_nobody_can_agree_to_a_plan_they_havent_seen(group):
    group.change(Budget="£9,000")
    for agrees in True, False:
        with pytest.raises(Changed):
            signoff.reply(group.database, group.id("Ana"), 1, agrees, "Fine")
    assert group.status()["Ana"] == WAITING


def test_an_old_page_cant_overwrite_a_newer_plan(group):
    group.change(Where="Riverside park")
    with pytest.raises(Changed):
        group.change(Where="School field")
    assert group.plan().details["Where"] == "Riverside park"


def test_an_agreed_plan_is_locked(group):
    group.agree("Ana", "Ben", "Chloe")
    with pytest.raises(Refused, match="already agreed"):
        group.change(Budget="£9,000")
    assert group.plan().details == DETAILS


def test_details_cant_be_left_empty(group):
    with pytest.raises(Refused, match="Where"):
        group.change(Where="")
    assert group.plan().version == 1


def test_earlier_versions_can_be_looked_up(group):
    group.change(Where="Riverside park")
    assert signoff.details_of(group.database, 1) == DETAILS
    assert signoff.details_of(group.database, 7) is None


def test_links_are_private(group):
    assert len(set(group.links.values())) == 4
    assert signoff.find(group.database, group.links["Sam"]).organiser
    assert not signoff.find(group.database, group.links["Ana"]).organiser
    for wrong in "", "Ana", "1", group.links["Ana"][:-1], group.links["Ana"].swapcase():
        assert signoff.find(group.database, wrong) is None


def test_the_database_doesnt_hold_the_links(group):
    group.agree("Ana")
    saved = group.database.read_bytes()
    assert b"Ana" in saved
    for link in group.links.values():
        assert link.encode() not in saved


def test_someone_has_to_agree(tmp_path):
    with pytest.raises(ValueError):
        signoff.create(tmp_path / "empty.db", DETAILS, "Sam", [])


@pytest.mark.parametrize("people", [["Ana", "Ana"], ["Ana", "Sam"]])
def test_names_cant_be_shared(tmp_path, people):
    with pytest.raises(ValueError, match="different name"):
        signoff.create(tmp_path / "names.db", DETAILS, "Sam", people)


def test_only_people_in_the_group_can_reply(group):
    with pytest.raises(sqlite3.IntegrityError):
        signoff.reply(group.database, 99, 1, True)


def at_once(*jobs):
    """Run every job at the same moment, and return what each one raised."""
    start, results = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i, job):
        start.wait()
        try:
            job()
        except Exception as error:
            results[i] = error

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_a_reply_waits_for_a_change_that_has_started(group):
    group.agree("Ana", "Ben")
    errors = []

    def last_reply():
        try:
            group.agree("Chloe")
        except Exception as error:
            errors.append(error)

    with closing(sqlite3.connect(group.database, isolation_level=None)) as organiser:
        organiser.execute("BEGIN IMMEDIATE")
        thread = threading.Thread(target=last_reply)
        thread.start()
        thread.join(0.3)
        assert thread.is_alive()  # It's waiting, not reading the old plan.
        organiser.execute("INSERT INTO versions VALUES (2, '{\"Where\": \"Riverside park\"}')")
        organiser.execute("COMMIT")
    thread.join()
    assert [type(error) for error in errors] == [Changed]
    assert not group.plan().finished


@pytest.mark.parametrize("round", range(40))
def test_the_last_reply_and_a_change_cant_both_win(group, round):
    group.agree("Ana", "Ben")
    replied, changed = at_once(lambda: group.agree("Chloe"), lambda: group.change(Budget="£9,000"))
    plan = group.plan()
    if plan.finished:
        assert (replied, type(changed), plan.details) == (None, Refused, DETAILS)
    else:
        assert (type(replied), changed, plan.details["Budget"]) == (Changed, None, "£9,000")


@pytest.mark.parametrize("round", range(10))
def test_replies_at_the_same_moment_all_count(group, round):
    assert at_once(*(lambda name=name: group.agree(name) for name in ("Ana", "Ben", "Chloe"))) == [None] * 3
    assert group.plan().finished
