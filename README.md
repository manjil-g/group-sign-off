# Group sign-off

Getting a group to agree to a plan is easy to get wrong. Someone says yes, the plan changes, and nobody’s sure whether that yes still counts.

This gives everyone their own private link to the same plan. Each person agrees or asks for a change, and the page shows who’s still to reply. It’s finished when everyone has agreed to the same version.

The club, the plan and everyone in it are made up.

![Ana’s page. The heading says it’s waiting for Ana, Ben, Chloe and Dev. The plan has moved to Riverside park, with Village hall crossed out beside it, so Ana needs to look again.](./screenshot.png)

## Try it

You’ll need Python 3.11 or later, and nothing else.

```text
$ python3 app.py
Everyone has their own private link:
- Sam (organiser): http://127.0.0.1:8000/…
- Ana: http://127.0.0.1:8000/…
- Ben: http://127.0.0.1:8000/…
- Chloe: http://127.0.0.1:8000/…
- Dev: http://127.0.0.1:8000/…
Press Ctrl+C to stop.
```

1. Open Ana’s link and agree.
2. Open Ben’s link and leave it open.
3. Open Sam’s link and change where it’s happening.
4. Go back to Ben’s page and press “I agree”. It’s refused, and Ben sees what changed.
5. Reload Ana’s page. Ana needs to look again too.

## How it works

1. **You agree to a version, not just a plan.** Every change makes a new version, and replies to older ones stop counting. This part is in [`signoff.py`](./signoff.py).
2. **Nobody can agree to something they haven’t seen.** Each page remembers which version it showed. If that’s out of date, the reply is refused and the page shows what’s different.
3. **Opening a link doesn’t count as a reply.** Some email programs open links to check they’re safe, so only pressing a button does.
4. **Two people can act at once.** If the last person agrees just as the organiser changes the plan, only one of them goes through. The [tests](./tests/test_signoff.py) try this 40 times.
5. **Links stay private.** The database only holds a scrambled copy of each one, so reading it doesn’t let you reply as someone else. They’re also kept out of the server’s log.

The pages have no JavaScript. They work with a keyboard, on small screens, and in light or dark mode.

## Run the tests

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

## What it leaves out

- **Sending the links.** It prints them for you to try. It doesn’t send emails or reminders.
- **Replacing a lost link.** Links are only shown once. To start again, delete `signoff.db`.
- **Dates.** It keeps who agreed to which version, but not when.
- **More than one plan.** Each database holds one, and you can’t add or remove people later.
- **Being online.** It only runs on your own computer. To share it, you’d need a proper web server with HTTPS.
