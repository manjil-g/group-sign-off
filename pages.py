"""The pages people see. There's no JavaScript, so they work anywhere."""
from base64 import b64encode
from hashlib import sha256
from html import escape

from signoff import AGAIN, AGREED, CHANGE, LONGEST_COMMENT, WAITING

STYLE = """
:root{color-scheme:light dark;--page:#f6f7f4;--card:#fff;--text:#1d2a24;--soft:#52625a;--line:#c9d2cc;--main:#14624a;--on-main:#fff;--warn:#9a3412}
@media(prefers-color-scheme:dark){:root{--page:#111a16;--card:#1a2620;--text:#eaf1ed;--soft:#a9bab1;--line:#3a4b43;--main:#7fd8b4;--on-main:#0d1f18;--warn:#fdba8c}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--text);font:1.0625rem/1.6 system-ui,sans-serif}
main{max-width:40rem;margin:auto;padding:2.5rem 1.25rem 4rem}
h1{font-size:1.9rem;line-height:1.2;margin:.25rem 0 1.5rem}
h2{font-size:1.2rem;margin:0 0 .75rem}
p{margin:0 0 1rem}
section{background:var(--card);border:1px solid var(--line);border-radius:.75rem;padding:1.25rem;margin:0 0 1.25rem}
section>:last-child,form>:last-child{margin-bottom:0}
dl,ul{margin:0;padding:0;list-style:none}
dl>div,li{display:flex;flex-wrap:wrap;gap:0 1rem;padding:.6rem 0;border-top:1px solid var(--line)}
dl>div:first-child,li:first-child{border:0}
dt{flex:0 0 6rem;color:var(--soft)}
dd{flex:1 1 12rem;margin:0}
dd,li,h1{overflow-wrap:anywhere}
del{color:var(--soft)}
li strong{flex:1 1 6rem}
li .comment{flex-basis:100%}
q{white-space:pre-line}
label{display:block;font-weight:600;margin:0 0 .3rem}
input,textarea{display:block;width:100%;margin:0 0 1rem;padding:.6rem .7rem;border:1px solid var(--soft);border-radius:.4rem;background:var(--page);color:inherit;font:inherit}
button{margin:0 .5rem .5rem 0;padding:.65rem 1.1rem;border:2px solid var(--main);border-radius:.4rem;background:var(--main);color:var(--on-main);font:inherit;font-weight:600;cursor:pointer}
button.second{background:none;color:var(--main)}
:focus-visible{outline:3px solid var(--main);outline-offset:3px}
.soft{color:var(--soft)}
.problem{border:2px solid var(--warn)}
.agreed{color:var(--main)}
.change{color:var(--warn)}
"""
# Browsers will only use this exact style, and won't run any scripts at all.
STYLE_CODE = "sha256-" + b64encode(sha256(STYLE.encode()).digest()).decode()

LABELS = {
    AGREED: '<span class="agreed"><span aria-hidden="true">✓ </span>Agreed</span>',
    CHANGE: '<span class="change">Would like a change</span>',
    WAITING: '<span class="soft">Still to reply</span>',
    AGAIN: '<span class="soft">Needs to look again</span>',
}


def page(title, body):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(title)} – Group sign-off</title>
<style>{STYLE}</style>
</head>
<body>
<main>
{body}
</main>
</body>
</html>
"""


def message(title, text):
    return page(title, f"<h1>{escape(title)}</h1>\n<p>{escape(text)}</p>")


def names(people):
    *others, last = [person.name for person in people]
    return f"{', '.join(others)} and {last}" if others else last


def headline(plan):
    people = plan.people.values()
    if plan.finished:
        return "Everyone has agreed"
    if asking := [person for person in people if person.status == CHANGE]:
        return f"{names(asking)} would like a change"
    return f"Waiting for {names([person for person in people if person.status != AGREED])}"


def show_details(plan, before):
    """The plan, with anything that's different from the one they saw before."""
    rows = []
    for label, value in plan.details.items():
        old = before.get(label, value) if before else value
        was = f' <span class="soft">(was <del>{escape(old)}</del>)</span>' if old != value else ""
        rows.append(f"<div><dt>{escape(label)}</dt><dd>{escape(value)}{was}</dd></div>")
    return "<dl>\n" + "\n".join(rows) + "\n</dl>"


def show_people(plan):
    rows = []
    for person in plan.people.values():
        when = "Last time: " if person.status == AGAIN else ""
        comment = f'<span class="comment">{when}<q>{escape(person.comment)}</q></span>' if person.comment else ""
        rows.append(f"<li><strong>{escape(person.name)}</strong> {LABELS[person.status]} {comment}</li>")
    return "<ul>\n" + "\n".join(rows) + "\n</ul>"


def reply_form(plan, person, typed):
    comment = person.comment if typed is None and person.status in (AGREED, CHANGE) else typed or ""
    note = {
        AGREED: "You’ve agreed. You can still change your mind until everyone has.",
        CHANGE: "You’ve asked for a change. You can still agree if you’re happy now.",
        WAITING: "Have a look at the plan, then say what you think.",
        AGAIN: "The plan has changed since you replied, so please have another look.",
    }[person.status]
    return f"""<section aria-labelledby="reply">
<h2 id="reply">Your reply</h2>
<p>{note}</p>
<form method="post">
<input type="hidden" name="version" value="{plan.version}">
<label for="comment">Comment (needed if you’d like a change)</label>
<textarea id="comment" name="comment" rows="3" maxlength="{LONGEST_COMMENT}">
{escape(comment)}</textarea>
<button name="answer" value="agree">I agree</button>
<button name="answer" value="change" class="second">I’d like a change</button>
</form>
</section>"""


def change_form(plan, typed):
    fields = "\n".join(
        f'<label for="detail{i}">{escape(label)}</label>\n'
        f'<input id="detail{i}" name="detail{i}" value="{escape((typed or plan.details)[label])}" required autocomplete="off">'
        for i, label in enumerate(plan.details)
    )
    replied = any(person.status in (AGREED, CHANGE) for person in plan.people.values())
    note = "<p>If you change anything, the replies you’ve had so far start again.</p>\n" if replied else ""
    return f"""<section aria-labelledby="change">
<h2 id="change">Change the plan</h2>
{note}<form method="post">
<input type="hidden" name="version" value="{plan.version}">
{fields}
<button>Save changes</button>
</form>
</section>"""


def plan_page(plan, visitor, problem="", typed=None, before=None):
    """The plan as this visitor should see it. `typed` keeps their words if something went wrong."""
    person = plan.people.get(visitor.id)
    if person and not plan.finished:
        form = reply_form(plan, person, typed)
    elif not plan.finished:
        form = change_form(plan, typed)
    else:
        form = ""
    if person and person.saw and not before:
        before = person.saw
    warning = f'<section class="problem" role="alert"><p>{escape(problem)}</p></section>\n' if problem else ""
    title = headline(plan)
    return page(f"Not saved: {title}" if problem else title, f"""<p class="soft">Hello {escape(visitor.name)}</p>
<h1>{escape(title)}</h1>
{warning}<section aria-labelledby="plan">
<h2 id="plan">The plan</h2>
{show_details(plan, before)}
</section>
<section aria-labelledby="people">
<h2 id="people">Who’s agreed</h2>
{show_people(plan)}
</section>
{form}""")
