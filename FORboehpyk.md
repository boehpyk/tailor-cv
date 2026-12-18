# FOR boehpyk — The TailorCraft Story (So Far)

A plain-language companion to TailorCraft: what we're building, how the pieces fit, why we chose what
we chose, and the lessons hiding in those choices. Written to be read, not filed. It grows with the
project — right now it's the story of **day one: the harness**, because that's where the most
consequential decisions get made and the least code exists to distract from them.

---

## What TailorCraft actually is

Alex has just lost his job. He wants to apply to ten roles this week, and every single application
wants a slightly different CV and a cover letter that sounds like he read the posting. So he spends
thirty to forty-five minutes per application moving bullet points around, and by Thursday he's applying
to fewer jobs — not because there are fewer jobs, but because he's tired.

TailorCraft is a machine for deleting that thirty minutes. Drop in your CV. Paste the job posting (or
a link to it). Fifteen seconds later you have a tailored CV and a cover letter you can edit in the
browser and download as a PDF or a Word file. No account needed. If you want one, it remembers your
base CV so the next nine applications start from "paste the posting."

That's the product in one sentence: **one base CV in, one tailored application out, fast enough that a
person applies to ten jobs in an evening.**

There's a second product here, and the PRD is unusually honest about it: **this codebase is a school.**
FR-7 doesn't say "the code should be nice," it says the architecture must be good enough to *learn
Python and React from*. That's a requirement with teeth. It means a shortcut here doesn't just cost
maintenance later — it teaches the wrong lesson to the only person who will ever read it.

## The shape of the thing (architecture)

We're using a **hexagonal architecture** — Ports and Adapters. If that sounds fancy, here's the kitchen
analogy:

- The **domain** is the *recipe*. Pure ideas about the business, written so any cook in any kitchen
  could follow them. It knows nothing about your oven. In code: pure Python describing base CVs,
  postings, tailoring runs and their rules, with **zero** mention of FastAPI, SQLAlchemy, or even
  Pydantic.
- The **application** layer is the *cook*. It follows a recipe step by step ("tailor this CV to this
  posting"), and still doesn't care whether the oven is gas or electric.
- The **infrastructure** layer is the *actual kitchen*. The specific oven, the Postgres database, the
  Gemini API, the PDF renderer. Swappable appliances.

The trick that keeps this honest is a **port**: an interface the domain defines — "I need *something*
that can take a CV and a posting and give me back tailored documents," `LlmPort` — without knowing what
fulfills it. Today a Gemini adapter plugs in. Tomorrow, if Google triples the price or something better
appears, a different adapter plugs into the *same* port and the recipe doesn't change. Appliances
change; recipes don't.

For this product specifically, the port earns its keep on day one rather than in some hypothetical
future — and for a reason you might not expect. **It's what makes the failure paths testable.** The
real Gemini API is slow, non-deterministic, costs money per call, and refuses things occasionally. You
cannot write a test that says "when the model rate-limits us, the user sees a retry prompt" against the
real API — you'd have to *get yourself rate-limited on purpose*. With the port, you write a
five-line fake that raises `LlmRateLimited` and you're done. The abstraction people usually justify with
"what if we switch vendors" pays for itself immediately with "what if it breaks."

## Three decisions worth remembering (because you almost went the other way)

This is the part to reread in six months, because it's where the *thinking* lives.

### 1. Pydantic is banned from the domain, and that felt wrong for about ten minutes

Pydantic is *great*. It validates, it's fast, it can be frozen, and every FastAPI tutorial on earth
puts it everywhere. The obvious move is to make your domain objects Pydantic models and get validation
for free.

We didn't. Domain value objects are frozen `@dataclass`es that validate in `__post_init__`.

Why? Because the moment `BaseCv` is a `BaseModel`, your business rules live in the same class as your
JSON field aliases, your serialization config, and a validation error type designed for HTTP responses.
The domain starts making decisions about wire formats. And a Pydantic major-version bump — v1 to v2 was
effectively a rewrite — becomes a change to your *business model*.

The cost is real: you write the mapping from Pydantic request schema → domain object by hand. That's
friction in week one. It's also the exact reason the design survives to month six. **The layer where
meaning lives should not also be the layer where the wire format lives.**

### 2. SQLAlchemy is used in a way almost nobody blogs about

Every SQLAlchemy tutorial shows you *declarative* mapping: `class BaseCv(Base)`, with `mapped_column()`
on each field. It's clean, it's popular, and it's an ORM import sitting inside your domain class. The
design would be over before it started.

So we use **imperative mapping** instead — a mode SQLAlchemy has supported forever and mentions almost
in passing. You define a plain Python class in `domain/`. Separately, in `infrastructure/`, you define a
`Table` and call `registry.map_imperatively(BaseCv, base_cv_table)`. SQLAlchemy wires them together at
startup. The domain class never learns it's persisted.

This is the single most likely place for the architecture to quietly collapse, precisely *because* the
wrong way is the well-known way. Which is why it isn't left to memory — see below.

### 3. Willpower is not a boundary; tools are

The layer rules are enforced by **import-linter**, which fails the build if `domain/` imports anything
third-party. Good engineers don't trust themselves to remember rules at 1 a.m.; they make the rules
mechanical.

But we went one step further than the previous project did, and the reason is instructive. Muzbar's
tooling doc listed a Claude Code hook — a guard that would block a bad import *at write time* rather
than at commit time — as a Phase 0 item. Four features later, it still wasn't built. Nothing terrible
happened; the commit-time gate caught things. But "we'll wire the fast guard later" is how you end up
running on the slow guard forever.

So here, `.claude/hooks/domain-purity-guard.sh` was written on day one and it works: try to write
`from pydantic import BaseModel` into a domain file and the edit is **refused**, with a message telling
you where that import actually belongs. Ten minutes of shell scripting, and a whole category of mistake
stops being possible.

## What we inherited from muzbar — and what we deliberately changed

This harness is a port of the SDLC from your muzbar.com project: the Constitution, the ADR discipline,
the `/plan → /implement → /verify` loop, the small roster of sharp agents, the read-only reviewer, the
tracked git hooks. That machinery is good and it transferred almost unchanged.

But four things were changed *because muzbar wrote down what went wrong*, and this is the real payoff
of keeping a file like this one:

**1. The Claude Code hooks are wired now, not listed.** See above.

**2. Sentry is in Phase 0, not deferred.** Muzbar deferred error tracking as "cheap insurance, later,"
then spent an entire session debugging a crash-looping background worker while `make check` and the
health endpoint both reported green. TailorCraft's *first* slice already has that shape of hazard — an
LLM call that can fail slowly, a background render whose only failure symptom is a download that never
appears. Deferring it here would be repeating a mistake we have the notes on.

**3. `/health/ready` probes Celery, not just the datastores.** This is muzbar's lesson stated as a
design rule: **a stopped worker looks exactly like a healthy system** if you only check Postgres and
Redis. The API answers. The database answers. And every export queues silently forever. Probe the thing
that can be down.

**4. The deploy verifies the running image of *every* container.** Muzbar's deploy updated the web
container but not the background worker, which therefore ran a stale image **for four releases**. The
only symptom was behaviour that didn't match the source — the worst kind of bug, because you debug the
code in front of you and the code in front of you is fine. Our deploy pulls `api`, `worker` and `beat`,
and then *asserts* each one is running the SHA that was just released, failing loudly if not.

There's a meta-lesson in item 4 that's worth more than the fix. Muzbar's notes record that this bug was
first deferred with sound-sounding reasoning ("nothing in the next phase adds a second daemon"), and
then pulled forward the same day when someone noticed the trigger was simply *wrong* — the danger wasn't
a second daemon, it was any feature touching code the worker runs, which was the very next feature.
**When you defer a known bug, check what the next slice actually does, not what your stated trigger
condition says.** A trigger condition is a guess you made before doing the work that meets it.

## The stack, and why each piece is there

**Backend: Python 3.13 + FastAPI.** Async, because the core operation is one long wait on somebody
else's server. FastAPI's dependency injection is a natural composition root for ports-and-adapters — a
route declares the port it needs, and the wiring hands it an adapter.

There's a trap in that word "async," and it's the most likely performance bug in this codebase: PDF
rendering, PDF parsing and DOCX generation are all **synchronous and CPU-bound**. Call one inside an
async route and you block the event loop for *every* user, not just the one downloading. It works
perfectly with one user and falls apart with five, and it presents as "the app feels slow" rather than
as an error. That's why the reviewer treats it as a critical finding rather than a style note, and why
heavy rendering lives in a Celery worker.

**Celery + Redis** for that worker, plus a scheduler for the 24-hour guest data purge. `BackgroundTasks`
would have been simpler and would have lost the work whenever a container restarted — fine for logging,
wrong for a file someone is waiting on.

**PostgreSQL 16.** Boring on purpose.

**React 19 + TypeScript + Vite + Tailwind + TanStack Query + TipTap.** TanStack Query deserves a
sentence: the most common React mistake in an app like this is caching server data by hand in
`useState` and syncing it with `useEffect`. It produces stale reads and race conditions that only show
up on a slow connection — which is exactly the connection your user is on during a fifteen-second LLM
call. Having the right tool from day one means never learning the wrong habit.

**One VDS, Docker Compose, behind the Traefik you already run.** No Kubernetes, no managed anything, no
second console. The `FileStorePort` is the seam that makes S3 a later adapter rather than a migration,
if it ever needs to be.

## The thing this product has that muzbar didn't: a privacy problem

A CV is *dense* personal data. Name, address, phone number, every employer for a decade — often more
PII per kilobyte than anything else a person will ever upload. And it's handed over by someone who is
unemployed and in a hurry, which is not a person you get to be careless with.

So a few rules are absolute, from the first line of code:

- **Never log CV text, prompt bodies, or model completions.** Log ids, sizes, durations, token counts.
  A debug log is the easiest way to leak a stranger's home address into a file nobody thinks of as a
  database.
- **Never put a CV body in a domain event.** An event payload reaches every listener and every log line
  at once.
- **Guest data dies in 24 hours**, enforced by a scheduled job, not by hope — and the job gets a
  dry-run mode, a `--limit` for a cautious first bite, and a log line on *every* run including the ones
  that delete nothing. Because a job whose only failure symptom is silence needs a signal that a
  do-nothing job can't fake. "No output" must never be ambiguous between "healthy and idle" and "not
  running."
- **A guest session is not a weak login.** Having a session id is not authority over an object that
  merely references it. Check the link, in the use case, every time. The day those two ideas get
  conflated is the day a guest reads someone else's CV.

And the honest one: **the LLM provider sees the CV.** That's unavoidable in this product. So it gets
*said* — plainly, in the UI, at upload time — rather than buried in a privacy policy. Stating it also
turns out to be the natural moment to offer the account: *we don't keep your CV; register if you want
us to.*

## The thing that's hardest to test, and what we do about it

Most of this product's value passes through a dependency that gives a different answer every time. That
breaks the normal testing reflex, so we split the problem in two and are honest about the split:

- **Plumbing is tested.** Does a rate-limited response become a retry prompt? Does unparseable output
  get recorded as a failure instead of saved as content? Does a timeout leave the run in a state the
  user can retry? All of that is deterministic, and all of it is tested against fakes. CI has no Gemini
  key at all — deliberately, so a suite can never silently start spending money the moment someone adds
  one.
- **Quality is *evaluated*, not tested.** Whether the tailored CV is any good — whether it uses the
  posting's real requirements, keeps the candidate's real history, and produces a cover letter a human
  would actually send — is judgement. It gets a committed corpus of real postings, a `make eval` you
  run by hand when the prompt changes, and your own eyes.

The discipline is refusing to blur those two. A green test suite tells you the pipes work. Dressing
judgement up as a passing assertion is how you ship a confident, useless feature.

## Where we are right now

The harness is done, and so is the skeleton. `api/` is a real FastAPI application with the three
hexagonal packages, `uv`-managed dependencies and a health endpoint; `web/` is a real React app that
renders that health endpoint's report. Every gate has been *run*, not just written: Ruff, mypy
`--strict`, import-linter, 27 passing Python tests, TypeScript, ESLint, Prettier, 4 passing Vitest
tests, a production build, and a production API image that boots as a non-root user.

**And there is still no product code.** No aggregate, no use case, no migration. `domain/` contains
a `Clock` protocol, a `DomainEvent` base and an error class — about eighty lines, all of which will
outlive every feature built on top of them.

## Day two: four bugs, and the one thing they have in common

Everything above went from "written" to "verified", and that transition found four real bugs. All
four are worth keeping, because each is a small lesson about where confidence comes from.

**1. The virtualenv was in the wrong place.** The Dockerfile put it at uv's default, `/app/.venv`.
The dev override bind-mounts `./api` over `/app` — so the container's carefully built environment
would have been *shadowed* by whatever the host happened to have at `api/.venv`, which points at a
host interpreter path that does not exist inside the container. The symptom would have been a
missing-interpreter error that reads like a corrupt image. The fix is one environment variable
(`UV_PROJECT_ENVIRONMENT=/opt/venv`), and the general lesson is: **a bind mount does not merge with
the image, it hides it.** Anything the image builds must live somewhere the mount cannot reach.

**2. The test suite passed one test at a time and failed as a suite.** The engine fixture is
session-scoped; pytest-asyncio's default is a fresh event loop *per test*. An asyncpg connection is
bound to the loop it was born on, so tearing down a session-scoped engine on test 27's loop produced
`RuntimeError: got Future attached to a different loop`. Every test passed in isolation. This is
the most dangerous shape a bug can have — **it disappears exactly when you try to reproduce it in
the smallest case** — and no amount of reading the code would have found it. Running it did, in
about four seconds.

**3. A test asserted the wrong thing, confidently.** `test_domain_module_does_not_import_other_layers`
searched the file's raw text for the string `tailorcraft.infrastructure`. It went red — not on an
import, but on a *docstring in `clock.py` that mentions where the adapter lives*. A test that
punishes you for documenting something is worse than no test: it would have taught the lesson
backwards. The fix was to parse the imports instead of grepping the text.

There is a rule in this repo's CLAUDE.md that says a test must encode what the code *should* do,
never what it was observed doing. This was the neighbouring failure: a test encoding what the author
*assumed* the code does. Same cure — go and check.

**4. Ruff wanted to break dependency injection.** The `TC` rules move imports "only used in
annotations" into an `if TYPE_CHECKING:` block, which is excellent advice in most Python and
actively wrong here: FastAPI calls `get_type_hints()` at runtime to decide what to inject, and
Pydantic builds validators from annotations. Following the linter would have produced a `NameError`
at startup. **A lint rule is a heuristic with an author who did not know about your framework** —
when it and the runtime disagree, the runtime is not the one that is wrong.

The common thread: **every one of these four was invisible to reading and obvious to running.**
Three of them would have been discovered by a future me at a much worse moment — the venv one on
first `make up.dev`, the loop one on the first CI run with more than one test, the DI one on the
first deploy. The cheapest possible time to meet a bug is the minute after you write it.

## A note on what got left out, on purpose

Phase 0's roadmap entry mentioned a fake `LlmPort` for tests. It is not there, and that is a
decision rather than an omission: `LlmPort` is *domain* code in the `tailoring` context, and it does
not exist yet. Building a fake for a port with no definition would be guessing at a contract — the
exact speculative work the Constitution's non-goals list exists to prevent. It lands with slice 1.3,
as a task on that slice's list.

Two other things were deliberately declared but not implemented: `make purge.dry` and `make eval`
resolve to real CLI subcommands that print "this arrives with slice 1.6 / 1.3" and exit non-zero.
That is better than a `ModuleNotFoundError`, which reads like a broken install rather than an
honest "not yet".

The temptation in a scaffolding phase is to build the shape of everything and fill it in later. The
trouble is that a shape built before the thing it holds is a guess wearing the costume of a
decision. Empty is more honest than approximately right.

## Day three: teaching the process to distrust itself

The SDLC already had the expensive half of TDD and nobody had noticed. Every feature spec enumerates
measurable acceptance criteria and a failure-contract table before a line of code is written, and a
human signs it off. That *is* "think about the behaviour first" — the part that actually makes TDD
work. What was missing was smaller and meaner: proof that a test can fail.

The gap is easiest to see in the rule that was already written down: *a test encodes what the code
should do — never what it was observed doing.* Good rule. Completely unenforced. It sat in the `qa`
agent's instructions as an appeal to virtue, and the `qa` agent was called **last**, with the fresh
implementation sitting right there in its context window. Asking anything — human or model — to write
an independent test about 200 lines it just read is asking it to un-know something. A human drifts
into it slowly and feels vaguely guilty. A model does it immediately, thoroughly, and reports green
with total confidence. The test then agrees with the code forever, because it was *derived* from the
code, and a test that cannot disagree with the implementation is decoration.

Red-first fixes that structurally rather than morally. You cannot record behaviour that does not
exist yet.

**But the naive version of this is theatre, and it is worth understanding why.** "Write the test
first, watch it fail" sounds complete until you watch what it actually fails *with*:

```
ImportError: cannot import name 'BaseCv' from 'tailorcraft.domain.intake'
```

That is red. It is also worthless. It proves one thing — a file does not exist — and says nothing
about whether the assertion you wrote can tell correct behaviour from incorrect. You could assert
`2 + 2 == 5` and get the same beautiful red. Ship that cycle a hundred times and you have a hundred
tests that were each "proven" by a missing import.

So the cycle here has three steps, not two. The implementer writes a **skeleton** first — real names,
real signatures, real types, `NotImplementedError` in every body. Now `qa` writes the test and it
fails like this instead:

```
Failed: DID NOT RAISE <class 'tailorcraft.domain.intake.errors.EmptyCvText'>
```

*That* is a red worth having: the assertion ran, discriminated, and came back negative. And because
it's worth having, it gets recorded — pasted verbatim into the RED commit body. An unrecorded red
did not happen.

The second thing worth stealing from this: **we deliberately did not apply it everywhere.** The
tempting move was blanket TDD, all layers, no exceptions — it sounds more rigorous and it reads
better in a document. It would have been worse. Writing tests against a SQLAlchemy imperative mapping
or an Alembic migration *before* you have discovered how those libraries actually behave means
writing the test wrong and rewriting it once reality arrives. That is not discipline, it's churn, and
it's especially wasteful in a codebase where learning the library is a stated goal. TDD quietly
assumes you already know the shape of the thing you're driving toward. In `domain/` you do — you
designed it. In `infrastructure/` you often don't yet.

So the line falls on **who owns the contract**. Domain rules, use cases, failure contracts, HTTP
status codes, "the user can tell 'still working' from 'this failed'" — those come from the spec, and
you can write the test first because you already decided the answer. Mappings, migrations, adapters,
DI wiring, markup — those come from the framework, and you find out what they look like by building
them. Red-first for the first list. Test-after, unapologetically, for the second.

Three smaller things fell out of the change, each a small lesson of its own:

**An escape hatch that skips tests will be used to skip tests.** A red commit can't pass `make check`
— its new test is *supposed* to fail — so it needed a way through the pre-commit hook. The lazy
answer is `git commit --no-verify`, and it's wrong twice over: it also drops the secret guard, the
PII guard and the published-port guard, none of which have anything to do with the test being red.
The answer instead was a narrower door: `make check.static` runs every gate except pytest and vitest,
and `TDD_RED=1` only opens it **when a test file is actually staged**. Design the hatch so it can only
be used for the thing it was built for, because otherwise, in six months, tired, you will use it for
everything.

**Enforcement went into the git history, not the diff.** The way this practice really dies isn't
someone skipping the red — it's the implementer, stuck on GREEN, quietly editing the test until it
passes. The end state looks perfect: a test, an implementation, all green. The diff at review time
shows nothing wrong. Only the history shows it — a RED commit, then a GREEN commit that touched the
test file. So the reviewer now runs `git log -p --follow` on test files and treats that signature as
CRITICAL. Some invariants are only visible in the sequence of states, never in the final one.

**And we wrote down what it does *not* cover.** The highest-risk items in this project are the
infrastructure footguns — the Traefik network pin, the worker running a stale image for four
releases, the migration that isn't backward-compatible. Not one of them has a failing test that turns
green. Adding a satisfying ritual is exactly when you're most likely to feel covered in areas the
ritual never touched, so the tier table says so out loud. A green suite is evidence about the things
it tests. It is silent about everything else, and silence is easy to mistake for approval.

## Day four: the first real feature, and five bugs that only running could find

Slice 1.1 shipped. You can open the page, drop a PDF on it, and watch it come back as
"999 characters extracted, stored until 9 Sept 21:45". Thirty-seven commits, 220 backend tests and
32 frontend ones, and the architecture finally carrying weight instead of describing itself.

The interesting part isn't that it worked. It's the five things that were wrong while everything
looked fine.

### 1. The test suite was migrating the wrong database

The rule "never the dev DB" is in CLAUDE.md in bold. The suite obeyed it in spirit and violated it in
fact: `conftest.py` politely set `sqlalchemy.url` to `tailorcraft_test` before calling
`command.upgrade`, and `alembic/env.py` politely overwrote it from the `lru_cache`d settings, which
had been populated with the dev URL long before the test fixture existed. Two pieces of code being
careful in opposite directions.

Nobody noticed for a whole phase, because **the bug had nothing to migrate.** Phase 0 had zero
migrations, so the wrong-database write was a no-op against an empty list. It became real and visible
in the same hour the first migration was written. The proof was embarrassingly simple once suspected:
run the suite, then look in both databases. Dev had the tables. `tailorcraft_test` had none.

The lesson isn't "check your Alembic config". It's that **a safety rule with no observable
consequence is not yet a safety rule** — it's a belief. This one became testable only when it
acquired something to break.

### 2. The streaming upload cap did not stream

`_read_capped` read the upload in 64 KiB chunks and aborted the moment the running total crossed
10 MB. Its docstring said so. The acceptance criterion said so — "aborted **while streaming**, not
buffered and then measured". A reviewer flagged it anyway, and the measurement settled it:

```
curl -F "file=@11mb.pdf" localhost:8000/api/base-cvs
  -> 413, bytes_uploaded=11000202
```

The whole 11 MB went up the wire, and *then* got refused. The cause is one of those framework facts
that is obvious in hindsight and invisible in the code: declaring `file: Annotated[UploadFile, File(...)]`
makes FastAPI call `await request.form()` **during dependency resolution**, before your function
body starts. Starlette's multipart parser drains the entire request into a temp file right there.
The careful chunked loop was reading bytes back out of a file that already held all of them.

The fix is a pure-ASGI middleware that checks `Content-Length` and answers 413 **without ever calling
`receive()`** — because not draining the receive channel is precisely what leaves a client that sent
`Expect: 100-continue` waiting for permission that never arrives. `bytes_uploaded` went 11000202 → 0.

Two things worth keeping. First: **a comment describing a guarantee is not a guarantee**, and this one
had been reviewed, tested and shipped while being false. The test that "covered" it asserted the 413
and honestly said in its own docstring that it could not observe the streaming half — which is how a
green suite and a false claim coexisted peacefully. Second, and more useful: through nginx the fix
changes nothing, because nginx answers `100-continue` itself before it has even opened the upstream
connection. So the honest description is three layers, not one, and the spec now says that instead of
the sentence it could not keep.

### 3. F-15 was unsatisfiable, and the spec had promised it anyway

The failure contract said: if the commit fails after the file is written, answer **503**. Reasonable.
Impossible. FastAPI runs the exit half of a `yield` dependency **after the response has been sent** —
documented behaviour since 0.106 — so `get_session`'s commit fires with the `201` already on the wire.
When it raises, Starlette sees `response_started` and the client keeps the 201 regardless. No
exception handler can fix that, because by then there is no longer a response to change.

The fix was to commit explicitly inside the handler's own error boundary, where a failure can still
become a status code. But the thing worth remembering is the *shape* of the discovery: a test was
written from the spec, it failed, and the failure was not in the code. **The spec was wrong, and the
test found it** — which is the entire argument for writing tests from acceptance criteria rather than
from implementations. A test derived from the code would have cheerfully asserted the 201.

### 4. The harness was lying twice

Both found by chasing that same F-15 test.

`conftest.py` overrode `get_session` — a *yield* dependency — with `lambda: session`. FastAPI calls
the override, sees something that isn't a generator, and uses the return value directly: the whole
`try/yield/except: rollback / else: commit` body never ran during any request in the suite. The
fixture's own docstring claimed "the code behaves exactly as it does in production". For the entire
HTTP path, it didn't. **Replacing a yield dependency with a plain callable silently deletes its
teardown**, and nothing fails — the suite just quietly stops testing something it says it tests.

And the API tests were writing real uploaded files into the shared dev volume: 706 of them, growing
on every `make test`. The database rolls back. The filesystem does not. It's the same lesson as the
Redis one already in CLAUDE.md, in the one volume the docs single out as load-bearing — and the proof
of the fix wasn't a passing test, it was counting files before and after: 706 → 706.

### 5. A date that rendered differently for every visitor

`formatStoredUntil` called `toLocaleString(undefined, {...})`. The spec's example said
`"8 Sep 10:00"`. On an `en-US` default it produced `"Sep 8, 10:00 AM"` — different word order,
different punctuation, different clock. `undefined` means "whatever this browser decides", so the
retention promise read differently depending on who was looking at it, and no test could pin it.

The `qa` agent found it, refused to write the test that recorded the wrong output, left the assertion
red and said so. That refusal is the whole system working: the rule "never write the test that
ratifies the accident" produced a red test and a decision instead of a quiet green.

### The one that got away, and what it cost

The frontend red-first cycle **degenerated**. The implementer was asked for a skeleton — real
signatures, `NotImplementedError` bodies — and delivered a complete, working component instead. So
when `qa` wrote the eight behavioural tests, all eight passed on arrival. No red. Nothing proven.

There is a strong temptation to call that a success (the tests exist! they're green!) and move on.
Instead: mutation testing. Delete the retention sentence — one test dies. Un-disable the upload
control — one test dies. Break pre-validation — two die. Collapse the "unreadable file" notice into
the "upload failed" notice — three die, including the AC-15 assertion that exists specifically to keep
them distinct.

That recovered most of the value and the commit says plainly that it is *not* the same thing: **a
mutation proves the test notices a change you thought of; a red proves the assertion discriminated
before the code existed.** One is a check on your imagination, the other is a check on the test.
Worth knowing which you have.

### The common thread, again

Day two's four bugs were all invisible to reading and obvious to running. Day four's five are worse:
**every one of them was invisible to reading, invisible to a green test suite, and obvious to
measuring.** The migration bug needed a look inside two databases. The upload cap needed
`%{size_upload}` from curl. The event-loop question needed a stopwatch on `/health/live` during four
concurrent uploads — which is how we learned that `asyncio.to_thread` buys liveness but not
throughput, because pypdf is pure Python and the GIL serialises it anyway (four concurrent
extractions came in *slower* than four serial ones).

The suite was green through all of it. It was green because it tested what it tested — which is all a
suite ever does, and is exactly why the tier table in the SDLC says out loud what it does not cover.

### Two places the spec contradicted itself

Both resolved on purpose, both written down, because the rule is "fix one of them and say which won".

**RTF.** F-4 said reject it; AC-3 defined text as anything decoding without a NUL — and RTF markup
decodes perfectly. F-4 won, via a `{\rtf` magic check, on the grounds that accepting it would hand
the model a CV made of `\rtf1\ansi\deff0` control words. An honest 415 naming the three formats
that work beats a successful upload that produces garbage.

**Blank TXT.** The technical plan mapped it to `EmptyExtraction` — which is not a `CvExtractionFailed`
subclass, so it would have escaped the use case's `except` and become exactly the 500-with-nothing-on-disk
that ADR-0004 exists to forbid. The plan lost to its own failure contract, which had already said
`too_short`.

## Day five: the review that found the bug the tests were built to miss

Slice 1.1 arrived at `/verify` looking finished. Every task ticked, 220 tests green, green twice in a
row, every one of the 24 failure-contract rows with a test pointing at it. The gates had nothing to
say. Then the reviewer found two CRITICALs in an hour, and neither of them was the kind of thing a
test suite finds — because both were bugs about the *shape* of the code, not its behaviour on any
input anyone had thought to try.

### The allow-list was a bet, and it was already losing

`CvTextExtractorPort` makes a promise in its docstring: raises a `CvExtractionFailed` subclass on
**every** failure. `UploadBaseCv` believes it — it catches that one type and nothing else. And the
adapter delivered on that promise by listing the exceptions it knew about: `PdfReadError`,
`BadZipFile`, `PackageNotFoundError`, `FileNotDecryptedError`.

Spot the assumption. That list is a claim to have enumerated every way two third-party parsers can
fail on a file a stranger chose. The reviewer tested the claim the only way it can be tested — it
corrupted 300 random copies of the sample CV and ran them all through. Twenty-one escaped:
`KeyError`, `AttributeError`, `ValueError`, `LimitReachedError`. Every one of those became a 500,
with the user's CV already written to disk and no database row pointing at it — the precise outcome
ADR-0004 exists to forbid, in the codebase that wrote ADR-0004.

Here is the part worth carrying to every other project you work on. The comment in the router already
said `EXTRACTOR_ERROR` was "the catch-all for a timeout **or an unexpected library failure**". The
enum member existed. The user-facing message existed. Everything about the design was right, and the
one line that would have made it true had never been written. **A comment describing behaviour no
code path produces is worse than no comment**, because it stops the next reader from checking.

The fix is four lines. The lesson is a habit: when you translate a third-party library's exceptions
into your own, the allow-list goes on top and a catch-all goes underneath. Not defensive
programming — the allow-list *is* the guess, and the floor is what makes the port's promise true by
construction instead of by optimism.

### The privacy bug hiding inside the availability bug

That would have been a MAJOR. What made it CRITICAL was where the escaping exception was going.

We were careful about Sentry. `send_default_pii=False`. `max_request_body_size="never"`. Both set in
Phase 0, both correct, and both entirely beside the point — because `sentry_sdk` also defaults
`include_local_variables=True`, and that is a *different* setting governed by nothing we had
configured. An exception escaping the extractor carries a traceback, a traceback carries frames, and
those frames held `data: bytes` (the whole CV), `raw_text: str` (the extracted text) and the original
filename. On any box with a DSN, one corrupt upload would have shipped a stranger's complete CV and
their name to a third-party service.

Two settings that *sound* like they cover PII, one that actually decides it. This is the anatomy of
most privacy failures: not an absent control, but a control whose name suggested a wider scope than
it had, next to a default nobody read. The next time you write `send_default_pii=False` and feel
covered, go and read what the library does with frame locals.

The fix was `raise CvExtractionFailed(...) from None`. And I checked the mechanism rather than
believing the explanation — `sentry_sdk.utils.walk_exception_chain` genuinely branches on
`__suppress_context__` and stops when `__cause__` is `None`, so the frame holding the CV is
unreachable from the report. Worth noting the reviewer's own footnote on it: with the catch-all in
place nothing escapes the use case anyway, so the `from None` protects a frame that can no longer be
reached. That is the right order to build defence in — the belt does not become pointless because
you also have braces.

### Four hundred milliseconds, and no error anywhere

The second CRITICAL: sniffing ran on the event loop.

Deciding whether an upload is a DOCX means opening it as a zip and reading its namelist, and reading
a zip's namelist means reading its entire central directory. So the cost of that "quick check" is
chosen by whoever uploaded the file. A crafted archive of 100,000 tiny entries — 8.6 MB, comfortably
under our 10 MB cap, not malicious in any way a scanner would notice — stalled the loop for **374
milliseconds**. Not that request. *Every* request, for every concurrent user, including the health
check.

What makes this the most dangerous class of bug in an async codebase is the failure mode: there
isn't one. Nothing errors. Nothing logs. The app is just slow, for everyone, occasionally, and you
will look for that in the database. We had already learned this lesson — extraction and every single
file-store syscall were correctly in `asyncio.to_thread`, and ADR-0009 even has a measurement proving
it. Sniffing sat ten lines earlier in the same function and nobody looked at it, because it "isn't
real work".

One `asyncio.to_thread` later: 374 ms → 50 ms. And the residual 50 ms is itself worth understanding —
that's GIL contention from pure-Python zip parsing, which is the same "threads buy you event-loop
liveness, not throughput" effect ADR-0009 already recorded. Knowing which number is a fix and which
is a known ceiling is the difference between engineering and cargo cult.

I had also argued to myself that the rate limiter made this safe. It doesn't, and the distinction is
worth keeping: **a rate limit bounds how often the loop is stalled, never whether it is stalled.**
Thirty 400 ms stalls per IP per hour are still thirty stalls.

### The agent that found the second instance

Small thing, big signal. I handed the fix to `api-dev` with the extraction bug described. It fixed
that — and then went and found the *same class of bug* in `_is_docx`, which caught only `BadZipFile`
while its own docstring promised "this function never raises". A malformed zip central directory
raises `struct.error`, `NotImplementedError('zip file version 17.2')`, `EOFError` and others
depending on which field the corruption lands in. Each one was a 500 for a file whose only crime was
not being a DOCX — which is a 415.

Being handed one instance of a bug and returning with the class is the behaviour you want from a
colleague, and it is worth naming when you see it.

### The test that could not fail

The most instructive finding of the day was the smallest, and it is about testing rather than code.

AC-12 says nothing in this slice logs CV text. There was a test. It uploaded a clean PDF, grepped the
logs for the fixture's name and email, and passed.

It could not have done anything else. `pypdf` logs through the standard library from inside the
extraction thread, and it only does so on files that are *damaged but still parseable* — and at least
one of those call sites formats `repr()` of a raw line lifted straight out of the document. The test
uploaded a clean file, so it never went near the only code path capable of producing the leak it
claimed to guard. It was green for the same reason a smoke detector in a sealed box is quiet.

The leak is real, and we captured it:
`PdfReadError("Invalid Elementary Object starting with b'\x8a' @223: ...(Alex Rivera) Tj E'")` —
a candidate's name, mid-log-line, from a library we do not control, straight into stdout.

Then it got better. Writing the honest version of that test, `qa` discovered that
`alembic/env.py`'s generated `fileConfig(...)` boilerplate sets `.disabled = True` on **24**
pre-existing loggers — `pypdf`, `docx`, `celery`, `redis`, `sqlalchemy`, `sentry_sdk`, `httpx` —
none of which `alembic.ini` mentions. The migration fixture is session-scoped, so one migration run
silenced those loggers for the entire suite. Which means: *any* test asserting "X never appears in
the logs" could pass because nothing was logging at all, and any future test asserting something
**is** logged would fail for a reason nobody would find quickly.

Two independent silencing mechanisms, one deliberate and one accidental, and the accidental one was
strong enough to make the deliberate one untestable. `qa` caught it, undid both explicitly in the
test, and — this is the part I want to remember — **refused to ship the green version**, saying so in
the report rather than presenting five passing tests. It also volunteered that the extended tests on
the committed corrupt fixtures stayed green even with the guard removed, so the real discrimination
rested on one crafted seed. Nobody would have caught that from the outside.

Fixed at the source: `disable_existing_loggers=False`, with a comment explaining why a line of
generated boilerplate was load-bearing. A trap that every future author has to *remember* is a trap
with a longer fuse.

### The red that wasn't

One process failure, self-reported, and it belongs here precisely because nothing went wrong
visibly.

The frontend behavioural tests (T34) are a red-first tier. They never went red. The "skeleton" from
T33 arrived as a working implementation with the plan's exact sentences already written into it, so
all eight tests passed the moment they were written. A test that has never been observed failing has
not been shown to discriminate — and worse, when the implementation already exists, the
implementation rather than the acceptance criterion quietly becomes the thing the assertion is
copied from.

The commit says all of this in its own message instead of claiming a red it did not get, and
substitutes four documented mutations — delete the retention sentence, un-disable the button, break
each error branch — each confirmed to kill the right tests. That is real evidence, and it is weaker
in one specific way the commit names better than I would have: *a mutation proves the test notices a
change you thought of; a red proves the assertion discriminated before the code existed.*

The correction for 1.2 is one sentence: **a skeleton for a red-first React tier renders the structure
with placeholder copy, never the finished sentences the test is about to assert.**

### The common thread, a third time

Day two's bugs were about state you forgot existed. Day four's were about the harness checking
something other than what it claimed. Day five's are about **promises**.

Every finding was a place where something asserted a guarantee it did not have: a port's docstring
promising to translate every failure, backed by a list of four; a function promising "never raises",
backed by one exception type; a Sentry setting whose name implied it covered PII; a comment
describing a catch-all that didn't exist; a test whose name promised it guarded a privacy rule it
could not reach; a red-first cycle that produced no red. In each case the code and the claim about
the code had drifted apart, and only the claim was visible to a reader.

Which is the argument for the whole apparatus — the reviewer, the mutations, the sweeps. Tests tell
you the code does what it does. Almost nothing except a second pair of eyes tells you the code does
what it *says*.

One habit generalises out of all six: when you write a promise down — in a docstring, a comment, a
test name — ask what would have to be true for it to be false, and then go and check that. That is
the entire method, and it found two CRITICALs in a slice that passed every gate we had.

## Day six: the outbound request, and four claims that measurement destroyed

Slice 1.2 shipped. You can paste a job description or hand the app a link, and when the link does not
work — which for about half the job boards people actually use, it will not — you get a button that
switches you to pasting with the URL still on screen, rather than a sentence suggesting you do that
yourself.

Twenty-nine commits. But the number worth remembering from this slice is **four**: the number of
things I wrote down as fact, in a docstring or a comment, that turned out to be false when I went and
checked. Not typos. Confident, plausible, load-bearing claims — the kind a reviewer nods at.

### The one that mattered: what an IPv4-mapped address actually does

Every SSRF guide tells you to unwrap `::ffff:127.0.0.1` before judging it, and the reason given is
always the same: as an IPv6 address it is not `::1`, so `is_loopback` is False and it sails through.
I wrote that in the docstring. It reads well. It is wrong:

```
IPv6Address("::ffff:127.0.0.1").is_loopback         -> True
IPv6Address("::ffff:10.0.0.1").is_private           -> True
IPv6Address("::ffff:169.254.169.254").is_link_local -> True
```

CPython already resolves mapped addresses for every property the policy uses. So the received wisdom
is not just imprecise, it is backwards — and I had copied it into a security control's documentation.

Then the sharper question: **is the unwrap doing anything at all?** I deleted the line and ran the
suite. All thirty-one tests passed. The line was decoration as far as the tests were concerned, and
the test named `blocks_ipv4_mapped_loopback` passed on CPython's behaviour rather than on ours — a
test whose docstring claimed to guard a regression it structurally could not catch.

It turns out the unwrap *is* load-bearing, for exactly one address, for a reason nobody would guess.
`100.64.0.0/10` — carrier-grade NAT — is the one range `ipaddress` has no property for, so the policy
checks it by hand against an `IPv4Network`, gated by `isinstance(address, IPv4Address)`. Without the
unwrap, `::ffff:100.64.0.1` arrives as an `IPv6Address`, skips that gate, matches nothing, and is
allowed. One address in the whole space. The tests now cover it, and I proved they discriminate by
deleting the line again and watching exactly those two fail.

**The lesson is not "verify your security code".** It is narrower and more useful: *a line that every
tutorial tells you to write is the line least likely to be tested*, because everyone including you
already believes it works.

### The bug the tests could not have found

The fetcher passed everything. Then I pointed it at a stub server that answers
`302 Location: http://169.254.169.254/latest/meta-data/` — the cloud metadata endpoint, the thing
SSRF exists to reach.

It came back `fetcher_error`, after a three-second connect timeout.

Read that again, because the distinction is the entire slice. The guard had **not refused it.** The
socket had simply failed to open, because there is no metadata service on a laptop. On a real cloud
box that socket connects, and the response is credentials.

The cause was in the test seam itself: `allow_private=True` short-circuited to allow *everything*, so
the permissive policy the adapter's own tests use could reach the metadata endpoint — and AC-7, the
criterion that says a redirect to a blocked range must be refused at the hop, was untestable by
construction.

My first fix was also wrong, and wrong in a way I would not have predicted: narrowing the permissive
branch to `is_loopback or is_private` still let it through, because **`IPv4Address.is_private`
includes link-local.** `169.254.169.254` is "private" as far as the standard library is concerned.

So the permissive policy now widens four *named* ranges — loopback and the three RFC 1918 blocks —
and nothing else. Which buys a property worth stating plainly: **no policy this codebase can
construct, strict or permissive, in `src/` or in a test, will connect to a link-local, multicast,
reserved or CGNAT address.** The address SSRF exists to reach is out of reach in every configuration,
including the convenient ones.

### SQLAlchemy quietly removed an invariant

`JobPosting` has two named constructors and no `__init__`, and the absence *is* the mechanism: call
`JobPosting(...)` directly and you fall through to `object.__init__`, which rejects keyword arguments.
That is what makes invariant J-2 — `source == FETCHED` iff `source_url is not None` — unbreakable
rather than merely checked. `BaseCv` and `GuestSession` say the same thing.

It stopped being true the hour the imperative mapping was registered. `registry.map_imperatively`
installs a default constructor on a mapped class *that does not define one*, and that constructor
accepts the mapped attribute names. So this became legal:

```python
JobPosting(_source=PASTED, _source_url=SourceUrl("https://x.com/j"))
```

A third way to build one, setting the two fields independently — precisely the state the design makes
unrepresentable everywhere else.

What makes this a good story rather than an embarrassing one is *how* it was caught. `qa` had written
the guard test three commits earlier, and its docstring read: "Someone adding an `__init__` later —
for a test fixture, **for SQLAlchemy**, for convenience — would dismantle that quietly, and this
assertion is the thing that notices." It named the culprit before the culprit arrived.

Two fixes failed before the right one. A *raising* `__init__` breaks the named constructors, because
a mapped class must be built through `cls()` — SQLAlchemy's instrumentation wrapper is what attaches
`_sa_instance_state`, and `cls.__new__(cls)` dies with `'NoneType' object has no attribute 'set'` on
the first assignment. A private sentinel parameter works and is persistence leaking into the domain.
The answer was an `__init__` that takes nothing and does nothing: the mapper leaves a user-defined
constructor alone, so every argument is a `TypeError` again.

`BaseCv` and `GuestSession` had carried the same hole since 1.1, with comments asserting a guarantee
they had stopped providing. Three hundred and forty-four tests passed before and after the fix —
which is the finding, not a footnote. **Nothing was using the hole. It was simply a promise three
docstrings made and none of them kept.**

### A spec ambiguity, caught by writing the test first

`JobPostingText` caps at 30,000 characters. The feature spec said "characters after normalization";
the technical plan, the error class and my own skeleton docstring all said "**non-whitespace**
characters after normalization". Different numbers for any real posting — six thousand words of
`aaaaa` is 30,000 non-whitespace and 35,999 long.

`qa` found it while writing the boundary test, and — this is the part that matters — **stopped**
rather than picking one and moving on. A test that ratifies whichever reading the implementation
happens to use has no source of truth independent of the code.

The tie-breaker came from a place neither document mentioned: the UI shows a live counter reading
`3,184 / 30,000`, fed by `character_count`. Measure the ceiling in the other unit and we accept text
the counter then renders as **"35,999 / 30,000"** — a limit visibly exceeded by input we just called
fine.

So the two bounds now measure different things, on purpose: the floor counts non-whitespace, because
whitespace is not content and three hundred blank lines must not sneak past a minimum meant to
guarantee some; the ceiling counts what the counter counts. Three sources said one thing, one said
the other, and the one won — so the reasoning went into all four places rather than just the number.

### What the four claims have in common

The `ipv4_mapped` justification. The "injectable resolver" I documented and never built. `is_private`
not covering what its name suggests. A comment from the first commit saying normalization "removes"
whitespace when it *collapses* it — which two commits later made a shared predicate reject
"Senior Python Engineer" for containing a space.

None was a mistake in the code. All four were mistakes in the *description* of the code, and every
one of them survived a review that only read the code. Day five's chapter ended on the observation
that almost nothing except a second pair of eyes tells you the code does what it says. Day six
narrows it: **the second pair of eyes does not have to be a person.** Three of these four fell to a
single move — take the sentence, work out what would be observably true if it were false, and run
that.

The fourth fell to a stub server, which is the same move with a socket.

### The other thing worth keeping: a fixture trap

Seeding rows with `session.flush()` and then making two requests in one test loses the rows. The
first request's exception — including a perfectly legitimate 404 — triggers the test session
override's rollback, which discards flushed-but-uncommitted fixtures before the second request runs.
Use `commit()` in fixtures; under `join_transaction_mode="create_savepoint"` that only releases a
savepoint, so the outer rollback still isolates the test.

It cost twenty minutes and it will cost twenty more in some future slice, which is why it is written
down here rather than in a comment in one test file.

## Day seven: the first slice that spends money (the backend half)

Every failure before this slice cost CPU and disk. Slice 1.3 changes that. A CV and a job posting
go in, a tailored CV and a cover letter come out, and each request can now **cost real money**
and take twelve seconds. Think of a restaurant that starts charging per order: from then on, an
order lost in the kitchen is no longer a shrug, it is a refund.

This chapter covers the backend: the domain, the use cases, persistence, the Gemini adapter, the
queue and the HTTP contract. They are all committed and green, with 707 backend tests. The React
surface, the first real evaluation against the API and the final review are still ahead.

### The question that settled four questions

The biggest decision was whether tailoring runs inside the HTTP request or on a queue the browser
polls. A synchronous call fits the 15-second budget and would have deleted eight tasks. It lost
on one scenario: **the user's connection drops at second eleven.** The model finishes, Google
bills us, and the response goes nowhere. Nothing is recorded, which is exactly the outcome ADR-0004
forbids. The result has to outlive the request that asked for it, so the work goes on a queue.
That added a second rule to ADR-0005's "queue it when it is expensive": **queue it when its result
must outlive the request.**

The same slice exposed an apparent contradiction. In slice 1.1 a failed text extraction became a
row with a failure status; in slice 1.2 a failed fetch left no row at all. Which one does
tailoring copy? Neither. One question decides it: **was anything spent, and is there an artifact
to own?** Before the job is queued, nothing has been spent, so a rejected request leaves no row.
After it is queued, someone is waiting and money is about to be spent, so **every** outcome is a
row, failures included. ADR-0014 records it, and the two earlier slices turn out to be two answers
to the same question.

### A constraint that compared a status to a conjunction

The spec defined a database check: `(status = 'succeeded') = (tailored_cv IS NOT NULL AND
cover_letter IS NOT NULL)`. It reads as "succeeded exactly when both documents exist", and it does
not mean that. A failed run holding exactly **one** document makes both sides false, and
`false = false` passes. Postgres accepted `UPDATE ... SET cover_letter = 'x'` on a failed run
without complaint.

Nobody found that by reading the SQL. The agent building the table tried the bad updates against a
real database, one by one. It also did the more important thing: **it did not quietly strengthen
the constraint.** It reported the gap and asked, because a table that disagrees with its own spec
is worse than either version. The constraint is now written once per document column, and the
feature spec, the technical plan and the task list were changed in the same commit, so the
migration and the tests could not drift from it.

The lesson generalises. **A guard whose only job is to stop hand-written SQL should be tested with
hand-written SQL.**

### The gate the spec asked for could not exist

AC-6 required forbidding imports of `google.genai` outside the adapter, via import-linter.
import-linter rejects that string before analysing any code: *"subpackages of external packages
are not valid."* The string that works is `google`. The agent proved it by planting forbidden
imports in both layers, using both spellings (`import google.genai` and
`from google import genai`), and watching the contracts fail before removing them.

A misconfigured forbidden-imports rule looks exactly like a working one in every passing build. **A
gate you have never seen fail is a smoke detector whose test button nobody pressed.**

### A worker running a virtualenv from two slices ago

`make deps` synced dependencies into the `api` container only. `worker` and `beat` were still
running a virtualenv from **slice 1.2**. Nobody noticed, because the only new library since then
was used by code that runs in the API. The Gemini call runs in the worker, where this would have
surfaced as a missing module in the one process nobody watches. It is the same failure as
muzbar's worker running a stale image for four releases, one level down.

### The worker had never configured its own logging

The logging setup and the Sentry setup were hooked into FastAPI's startup and nowhere else. The
worker, the process that holds a CV in memory for twelve seconds, **never ran either.** It had no
silencing of noisy vendor loggers, and the Gemini SDK is built on `httpx`, the exact logger slice
1.2 caught writing full URLs to the logs.

Sentry also had a gap. `send_default_pii=False` was set, and so was the request-body limit, but
`include_local_variables=False` was not. That third setting is the one that decides whether a
function's local variables, such as a whole CV, reach Sentry. CLAUDE.md's footgun list already
described this ("two settings that sound like they cover PII, one that decides it"), and the code
had the two that sound right. Both gaps are fixed.

### Three bugs the test suite could not see

These are worth studying, because in each case tests were written and would have stayed green.

**The exception that carried the whole document.** When the model returns invalid JSON,
`json.JSONDecodeError`'s message is harmless (`Expecting ',' delimiter`), but the exception object
keeps **the entire response** in its `.doc` attribute. Chain that into our own error and half a
tailored CV rides along to Sentry. The privacy tests only check the error's message and repr, so
they would pass either way. The fix is `raise ... from None`, and it came from reasoning about the
exception object, not from a failing test.

**The clock that would have zeroed the latency metric.** The worker reads the time when a run
starts and again when it succeeds. Reusing the first reading for the second would make every
production run report a duration of zero. Tests use a fixed clock, where both readings are
identical anyway, so no test can tell the difference. It was caught while the line was being
written.

**The test override that never reached the worker.** The spec says no test calls the real Gemini
API, and tests replace dependencies through FastAPI's `dependency_overrides`. No web route calls
the LLM, though: the Celery task does, and it builds its own objects in the worker's composition
root, which that override cannot reach. In CI, where no API key exists, this was safe by accident.
On a laptop with a real key in `.env`, the suite would have spent money while reporting green. The
tests now replace the LLM on the worker's path too, and **assert the fake was called** instead of
assuming it was.

### The comment that overstated its case

The startup guard that refuses to boot production without an API key raises a custom exception
instead of `ValueError`. The agent's justification was that a `ValueError` would print every secret
in the settings. Measured, pydantic does include the settings in the error, but truncates them, and
on the shape tested no secret got through.

The decision was still right, because "no secret got through" depended on how many settings exist
and in what order, and that changes whenever one is added. The comment was not right, though.
**An overstated justification gets tested by the next reader, disproven, and thrown out along with
the real reason.** It now says what was actually measured.

### Tests that pass for the wrong reason

Four of these, and the pattern matters more than any single one.

- **A cause that was never set.** A test checked that "not found" and "not yours" were
  distinguishable through the exception's `__cause__`. The positive check passes even if no cause
  is ever set, so it needed a negative twin. That twin only works if the real repository raises
  `from None`, which is now written into the repository's contract.
- **A privacy test that proved nothing had been captured.** Its only evidence of capture was "at
  least one log record exists", and any database log line satisfies that. It now requires both runs'
  ids and events to appear before checking that no CV text does. It was then **mutation-checked**:
  a temporary line logging CV text turned it red, and the line was removed.
- **A red that could not test Redis.** The API skeleton failed before it reached the rate limiter,
  so "the suite passes twice in a row" said nothing about leftover limiter state until the real
  handlers existed.
- **An ordering test that depended on random ids.** It created runs within the same second, so
  their order came from UUID generation rather than the rule being tested. It now spaces them a
  second apart.

### When the tooling fails mid-task

One test-writing agent hit a usage limit partway through and stopped. It left behind a file whose
last test built a placeholder and then raised `AssertionError("unused")`, and nine of its ten tests
passed on arrival. Before relaunching, two checks came first: nothing else was still writing to the
file, and what did the file actually prove? The answer was nothing, so it was rewritten from the
spec rather than extended. Half-finished work from a crashed process is untrusted input.

### A trap waiting at the real API

`gemini-2.5-flash` "thinks" before answering by default, and those thinking tokens count against
the output cap of 4,096 tokens. The model could spend the whole budget thinking and return
truncated JSON on every request, and nothing in `make check` would show it. You chose to disable
thinking. The first evaluation against the real API will show whether output quality pays for that.

### The common thread, a fourth time

Day four's bugs needed running to find, day five's needed a review, and day six's needed
measurement. **Day seven's worst bugs lived in the gap between two things that each looked
right:** the spec and the import checker, the API's wiring and the worker's, an exception's message
and the exception object, a passing red and a Redis counter that never moved. Every one was found
the same way: ask what would be observably different if the claim were false, then make that
difference happen.

## Day eight: the front end, the production image, and the first real bill

Day seven ended with a backend nobody could click. This chapter covers the rest of slice 1.3's build:
- the React surface;
- a production image that actually runs a tailoring task;
- four passes of a paid evaluation against the real Gemini API.

The last of those is where the slice stopped being a design and started being a product with an invoice.

### A skeleton that deliberately did nothing

Slice 1.1 taught an awkward lesson. Its React "skeleton" was really a working component, so the red tests
written against it passed on arrival and proved nothing. This time the skeleton (`TailorPanel`, T40) was
**inert on purpose.** It rendered the right roles and placeholder text: no copy, no timer, no branching on
the run's status.

Making it inert exposed three ways a test could pass against it for the wrong reason, and each was named
before the tests were written:

- **The panel takes no props.** It reads the CV list, the posting list and the run list itself. A test
  that stubbed only one endpoint would be testing a crash.
- **The skeleton never fetches a run.** So "no request is sent after the run finishes" is trivially true
  against it. The test has to prove the run *was* fetched before it proves polling stopped.
- **Every negative is vacuous against an empty stub.** "The working state shows no failure language" is
  true of a blank screen. Each negative assertion had to follow a positive one proving that state's own
  copy was on screen.

### Two broken tests that the red hid

The red commit recorded 26 failures, all on the right kind of error. Then the implementation stopped at
21 of 26 passing, and the implementer did the right thing: **it did not edit a test to make it pass.** It
reported two assertions it believed were wrong. Both were, and both had been hidden by the red itself,
because each test had failed earlier, on an element the skeleton didn't render. The broken assertions had
never been executed.

- **An impossible count.** The "no request is sent" tests counted *every* call to
  `/api/tailoring-runs`. That included the list request the panel is *required* to make. No correct
  implementation could satisfy `toBe(0)`.
- **A wait that waited for real time.** The polling tests used `findByText` under fake timers. React
  Testing Library only advances its own internal timer when it detects Jest's fake timers, and it detects
  them through a global `jest` object that Vitest doesn't define. So `findByText` waited on a real
  five-second clock that the fake timers never moved.

Both were fixed by the test author, in a separate commit, **before** the implementation was committed.
That commit's red was re-recorded against the skeleton, with the implementation files set aside, so the
green commit touched no test. A shim that defined a global `jest` would have made the second one pass too.
It was rejected, because it would have changed timer behaviour for the whole suite in order to fix one
file.

**A red test proves the assertions it reached. It says nothing about the ones it never got to.**

### Refresh must not cost money

A user who refreshes mid-run shouldn't pay for a second run. The panel therefore finds the run to watch
from the *list* of runs the server returns, not from anything the browser remembered. After a refresh it
reattaches to the run already in flight.

Two smaller decisions came out of the tests:
- The API client now keeps the extra fields of an error body. That lets "you already have a run in
  progress" link to *that* run.
- Polling stops on a 4xx as well as on a finished run. A purged or expired run would otherwise keep a
  one-second timer spinning until the page closed.

### The production image, and a crash that never exits

The production image built, installed the Gemini SDK from wheels, and ran a tailoring task inside itself.
It ran without a key, so the task spent nothing and recorded `llm_unavailable`, as designed. That part was
routine. The surprise was the startup guard.

Production with no API key refuses to boot, which is correct. But the API runs under
`uvicorn --workers 2`. uvicorn's supervisor respawns a worker whose import crashes, forever. The container
never becomes ready and **never exits**, so Docker's restart policy never fires and nothing looks like a
restart loop. On a real server it shows up as one traceback, logged endlessly. It's in CLAUDE.md now.
**"Refuses to start" and "exits" are different claims.**

### Four prompts and ten imaginary job-seekers

ADR-0004 says prompt quality is a judgement, not a unit test, so `make eval` runs the real API over a
committed corpus of ten CV-and-posting pairs, costs money, and prints its results for a human to read. The
CVs are synthetic, because the repository is public. The postings became synthetic too: a real job ad
isn't personal data, but it is someone else's copyrighted text, and a public repository would publish it
permanently.

**Prompt v1** passed on speed: p50 6.1 s, p95 7.4 s. Reading the output found something no speed check
would.
- **A header that implied a job the candidate never held.** A mid-level nurse's tailored CV swapped the
  candidate's own location for the *target hospital's* name, right under their title. A hiring manager
  reads that as current employment there.

**Prompt v2** fixed the nurse, and broke on the longest CV in the corpus.
- **The timeout.** Pair 09, a 14,700-character CV, timed out on eight attempts out of eight.
- **The measurement.** One call with a longer timeout showed why. It succeeded in 14.5 s with 3,595 output
  tokens, and the "tailored" CV came back at 14,648 characters, against a 14,709-character original.
- **The cause.** The model had read a rule about keeping names and dates "exactly as the CV states them"
  as applying to every bullet. It copied the CV. **Output length drives latency**, at about 250 tokens a
  second, so the bug showed up as a timeout.
- **A misspelled name.** Run 2 also spelled the candidate "TOMAZ" when the CV says "TOMASZ". The eval had
  no check for that. It was found by reading, and a name check was added.

**Prompt v3** fixed the copying, and deleted the candidate's early career.
- **Entries gone.** Three employers and both education entries disappeared, against the prompt's own rule
  to shorten old roles rather than remove them.
- **The name check's first catch.** It spelled the same name "TOMMASZ", the opposite mistake to v2's.
- **A deleted-entry check was added**, so a missing employer is caught by the tool instead of by reading.

**Prompt v4** kept every entry and spelled the name right, and pair 09 timed out again.

Across four prompt versions, the longest input sat right at the edge of the 12-second limit per attempt,
and each prompt change moved it without settling it. You accepted it as a known limitation for very long
CVs, to fix in a later slice, and it's written down rather than averaged away. The eval runner helped keep
that honest: when a run timed out, it **refused to print "within budget"** from the runs that finished,
because a budget measured without its slowest case says nothing.

Three lessons to take from the eval:
- **Every prompt fix moved the failure somewhere new.** A prompt is behaviour, and changing behaviour needs
  the same re-measurement as changing code.
- **Checks were added the moment reading found something.** Name spelling and deleted entries now fail the
  run instead of relying on someone noticing next time.
- **A number that leaves out the failures isn't a result.**

## Day nine: verifying a slice that was already green

By the time `/verify` started, every gate was green: 771 backend tests, run twice in a row, 151 frontend
tests, the build, the types and the import rules. It would have been easy to call the slice done. The
review found a critical privacy leak and a design hole instead, and fixing them properly took two days and
eighteen commits before the closing documentation. Almost nothing in this chapter was a missing test. **It was mostly missing rows in
the failure contract**: failure paths nobody had listed, and a recovery mechanism that turned out not to
exist.

### Checking that a green test would actually go red

The red-first audit came out clean. Every red commit recorded its failure, and no green commit edited a
test. One awkward detail: six of the eight recorded reds were `NotImplementedError` from skeleton
functions, not failed assertions. The SDLC document asks for both, "real signatures with
`NotImplementedError` bodies" and "failing on its assertion", and a test that calls a skeleton can't give
you both.

So the question became a practical one: would these tests catch a real regression? Seven regressions were
put back one at a time, and each guarding test went red:
- the error floor catching `BaseException`;
- a refusal being retried;
- the original error chained into the new one;
- a finished run executed a second time;
- the task returning a value into Redis;
- the rate limiter failing open;
- polling that never stops.

**That is the difference between "the suite is green" and "the suite would notice".** It costs a minute per
guard.

### A privacy setting that covered one layer of three

The reviewer's critical finding was that when a database write fails, SQLAlchemy puts the *values* it tried
to write into the error message. In the worker, that write can be a tailored CV. The error travels through
Celery's log line and into Sentry's report.

`hide_parameters=True` seemed to be the answer, and it was only one layer. With the flag set:
- **SQLAlchemy's own `[parameters: …]` line** disappeared.
- **The database driver's message** still quoted the value.
- **Postgres's own complaint**, `DETAIL: Failing row contains (…)`, still carried the entire row.
- **The chained exception**, which Celery and Sentry both print, still carried all of it.
- **Postgres's server log** held a fourth copy.

A test that only checked `str(exc)` would have passed with the one-flag fix. The tests were strengthened
before the fix went in:
- They check the fully rendered chain as well as the message.
- They require the error to still be the same *type*. Otherwise the router's "database unavailable"
  handler stops catching it, and a 503 silently becomes a 500.
- They require the constraint's name to survive, so the error is still useful to whoever is debugging it.

And the worker test first ran on the *test* suite's own database engine, not the production one. **A test
that bypasses the production configuration can't guard it.** The whole suite now runs on the production
engine factory.

The fix is a listener on each engine the app creates. It rebuilds the error with the driver's text withheld
and the chain cut. It was deliberately **not** registered on SQLAlchemy's global engine class, where it
would have quietly rewritten every database error in every process, including migrations. Postgres now
logs errors tersely, so the server's copy of the row is gone too.

One honest limit was found by testing a claim instead of trusting it. The implementer first wrote that a
refused database password keeps its structured error. It checked, and it doesn't: connection errors never
pass through that listener. That message names the database user, and no uploaded data, so it's
acceptable. The docstring now says what was actually measured.

It's the same trap CLAUDE.md already warned about for Sentry: **several settings that sound like they
protect personal data, and one place that actually decides.**

### "Acks late" doesn't mean "tries again"

The design said that if a worker dies mid-run, Celery redelivers the task, and a redelivery arriving after
five minutes marks the run `abandoned`. Every part of that was checked against the running worker, and none
of it held:
- **A killed worker process** has its message acknowledged, not redelivered.
- **A task that raises** is acknowledged too.
- **A lost main process** gets its message back only after an hour.
- **A quick redelivery would have done nothing anyway.** It finds a run still marked `running`, decides a
  worker is busy with it, and skips it.

Every path left a run spinning forever, with a screen promising "we're still working, don't refresh".
Setting the obvious extra option wouldn't have fixed it, because of that last point.

You chose a **stale-run sweep**: a small job, run by Celery beat every minute, that marks any run stuck in
`running` for more than five minutes as `abandoned`. It's the single recovery path, the same reasoning as
day seven's single retry path. The worker also got a 60-second grace period, so a deploy lets a paid call
finish instead of killing it.

### My own mistake, made in a question

When I offered you that sweep, I said it would "follow the existing guest-purge pattern". There was no
guest purge. The command was a placeholder, beat's schedule was empty, and even a comment in the compose
file claimed beat ran the purge. I found that by checking the code before building on my own claim, and I
asked you again with the facts corrected. You gave the same answer, but this time it was based on a true
description.

**Check the premise of a question before you ask it. If you find it was wrong, ask again rather than build
on agreement to something that wasn't true.** A stale comment is how the wrong premise got in.

### A guard that forced a better commit order

Adding the sweep's database query to the repository interface broke type-checking in six files that
belonged to other roles. The adapter and the in-memory fake therefore got the method first. Python's
structural typing accepts an extra method on a class that implements an interface, so the interface could
gain it last.

That created a second problem. The infrastructure code couldn't be committed while the new tests were
deliberately red. The pre-commit hook's red-test bypass (`TDD_RED=1`) only works when a *test* file is part
of the commit, which is exactly so nobody can use it to commit past a failing suite. My first plan pointed
straight at that bypass. The guard was right, and the plan changed:
- Both roles wrote their changes without committing.
- The combined tree had to pass every check.
- Then the pieces were committed in order.

The result is an infrastructure commit where only the recorded reds fail, and a green commit where
everything passes and no test was touched.

### Three things that only showed up in the running system

- **A partial index needs a query that proves it applies.** The index only covers running rows. Postgres
  uses it only if it can prove the query asks for running rows, and a query with `status = $1` proves
  nothing. With the literal `'running'`, the planner picked the index; with a parameter, it scanned the
  table. Switching back would change the query plan without changing a single result, so the guard is a
  test that inspects the SQL.
- **Two queues, one default key.** Both Celery queues had been declared without a routing key, so both were
  bound to the default one. Today's code happened to be safe. One future routing rule would have delivered
  every tailoring run to both queues: two workers, two paid calls. After the fix, the old binding *stayed in
  Redis*. kombu adds bindings and never removes them, so it took a manual one-line cleanup on the broker.
  **A fix to something that creates lasting state has two halves: the code, and whatever the old code left
  behind.**
- **A health check only sees what it pings.** `/health/ready` checks Celery by pinging it, and only
  workers answer pings. With beat stopped, it reported "ready". It's the day-one lesson again ("a stopped
  worker looks healthy"), one container over. It's written down as a gap for slice 1.6, not built now.

### Idempotency written as a state check

"A redelivered task can't make a second paid call, because a run can only start from `queued`" is true when
the redelivery arrives *after* the first delivery recorded `running`. It's false when two deliveries run at
once. Both read `queued`, and nothing locks the row between reading and writing. The domain object enforces
its rules on the copy it holds; it can't see a second copy of itself in another process. The routing-key
bug would have created exactly that pair. Configuration now prevents the known sources of duplicates, and
the broker's own rare duplicates are recorded as an accepted risk. The second review agreed that naming it is enough for this slice, but only for this slice. Today the
cost is one extra paid call. In 1.4 a user can edit a draft, and a second worker's draft would silently
overwrite their edits. So it must be closed before editing ships. The planned fix is a version column that
turns a stale write into a domain error, caught before the model is paid.

### The second review, and a test that broke everyone else's tests

The second review found no critical issue. The one blocker was a test. The migration test downgraded the
database, checked that the index was gone, and restored it in a `finally`. If the regression it guarded
actually happened, the downgrade would commit with the index still there. The restore would then fail on a
duplicate index and leave the version table behind the real schema. **Every later test run would break at
setup**, and the error from the restore would hide the assertion that explained why. The test author had
already hit exactly this while proving the test worked, and had fixed the database by hand without
noticing it was a design flaw rather than bad luck.

**A test that damages shared state when it fails turns one red into a broken suite for everyone who comes
after.** It is the same rule as clearing Redis between tests, applied to the schema. The test also
downgraded by "one step back", which will point at the wrong migration the moment 1.4 adds its own.

Two more findings from that round are worth keeping:

- **A rule enforced by a comment is a suggestion.** The sweep's five-minute window must stay above the
  worker's three-minute hard limit, or it will mark live calls abandoned. That was written down, and the
  test only checked the defaults. But the window is an environment variable that an operator would shorten
  "for faster recovery". It is now a startup refusal, which is the pattern the codebase already uses for a
  missing API key.
- **Proving a test can also cause the problem it tests for.** To show the routing-key test catches a
  regression, the test author broke the queue declaration locally. The dev worker auto-reloaded on that
  edit, re-declared the queues, and put the stale binding back into Redis, where it outlived the revert.
  It was the second time in one day, and this time the cause was an agent that knew about the trap.
  **Mutation-testing something that writes durable state needs its own cleanup step.**

### Smaller lessons, still worth keeping

- **The Gemini SDK's logger decision was reversed.** Day seven measured the SDK's ordinary call path and
  found it safe. But a debug log line on its streaming path writes raw response text, so the SDK's loggers
  are silenced anyway. Silencing them also removed the only log records the logging test could see, so that
  test had to be rewritten around what it could still observe.
- **The Gemini client was never closed.** Its cleanup ran on an event loop that had already shut down.
  Closing it also needed two calls, because the client holds two HTTP clients and each close method closes
  only one.
- **A "not queued" error handler listed only database errors**, so any other failure became a 500 instead
  of the contract's 503. A handler that lists the errors it expects needs a catch-all under it.
- **A handler that could never run was left out.** The brief asked for one, and the implementer showed the
  situation it handled could never happen. An error handler for an impossible case reads like safety and
  is dead code.
- **Alarming logs can be harmless, but prove it.** Nine tracebacks and two "Fatal Python error" lines
  turned out to be the development auto-reloader interrupting its own restarts. Two of them matched a file
  save to the millisecond. It was the matching timestamps that settled it.
- **A test agent stopped mid-task**, twice this slice. Both times the working tree was inspected before
  the agent resumed.

### The third review, and a wrong sentence in the most trusted place

The third and last review passed, with no critical or major issue. Its two minor findings are worth
keeping, less for their size than for how they were framed.

**The first was a question it was asked to grade.** The new stale-window refusal runs when the API imports
the Celery app. So a bad value leaves the API respawning forever instead of exiting. The reviewer accepted
that, for two reasons: it fails closed, and it has exactly the shape of the API-key guard that was already
accepted. But the acceptance came **only once an owner and a trigger were written down somewhere that
lasts.** "Carried to the final report" is not a plan. The item now names `devops`, with the trigger "before
the deploy's SSH secrets are set", recorded in CLAUDE.md, because the roadmap isn't tracked in git.

**The second was four sentences that still said a dead worker's task comes back.** One of them was in the
docstring for `mark_started`, on the domain object itself. A future implementer trusts that place most, so
that's where a wrong explanation does the most damage. The next slice's editing logic would have been built
on the exact misunderstanding that caused the stuck runs. **A false comment does harm in proportion to how
much it's believed.**

### The common thread, a fifth time

Day seven's worst bugs lived between two things that each looked right. Day nine's lived between **a
setting and what it actually does**:
- `hide_parameters` and the driver's own error message;
- `acks_late` and "try again";
- a routing-key default and a second queue;
- a readiness check and a scheduler it never pings.

Each was found the same way as before: say what would be observably different if the reassuring name were
true, then go and look.

## Days ten to twelve: the editor, and the number that belongs to nobody

Slice 1.4 is the first one where a stranger *writes* into a row that holds their own CV. Until now a CV
arrived once, as a file, and left once, to Google. From here on it arrives every 1.5 seconds of typing, as a
JSON body, and lands in a second pair of columns beside the model's draft. The slice took three days,
fifty-odd commits, and three rounds of review before it passed — and the two hardest bugs were in code
that every gate had already called green.

### Who owns the version number?

The design question that shaped everything else was small and looked administrative: when the editor
says "this edit applies to version 7", who decided it was 7?

SQLAlchemy will happily do it for you. Declare `version_id_col` and the mapper increments the column on
every `UPDATE` and adds `WHERE version = :loaded` to the statement; two writers who both loaded 7 can't
both win. It costs nothing and it closes the concurrent-duplicate-delivery hole slice 1.3 left open.
But the number then lives in the ORM, invisible to the domain: a pure unit test can't assert a version,
and the editor's "you are stale" rule has to be checked in a use case against a value the aggregate
never set.

So the aggregate owns it. `TailoringRun` increments `_version` in every named transition —
`mark_started`, `mark_succeeded`, `mark_failed`, and now `revise_cv` and `revise_cover_letter` — and
the mapping declares `version_id_generator=False`, which tells SQLAlchemy "check it, don't touch it".
The domain has a rule about a fact the domain owns; the database enforces it where two processes meet.

**The catch, and it is the whole reason there is a table-driven test:** with the generator off,
SQLAlchemy's check only *detects* a race the application bumped past. Two writers who both leave the
column at 5 both match `WHERE version = 5`. A transition that forgets its `+= 1` has no concurrency
protection at all, and nothing will tell you. That is why "every transition increments by exactly one"
is an invariant with a walk over every legal path rather than a convention in a docstring.

A quieter lesson came with it. The domain change and the mapping change could not be committed
separately: a run loaded from Postgres without a mapped `_version` has nothing to bump, so sixteen
integration tests failed the moment the domain was right and before the mapping was. The honest fix was
one commit for both, saying why — not a `getattr(self, "_version", 1)` fallback, which would have hidden
exactly the missing-mapping hole the invariant exists to expose.

### No HTML, anywhere

The editor is TipTap, which is ProseMirror, which renders a document from a *node tree*, not from a
string. That fact decided the format and the security argument at once.

The stored format is Markdown — the model already writes it, the value objects already validate it, and
1.5's four export formats all derive from it on the server. The client parses Markdown into tokens with
`markdown-it` running `html: false`, so a `<script>` in the model's output is a *text token* by
construction, and `prosemirror-markdown` turns tokens into nodes. No HTML string ever exists on the
client. There is nothing for DOMPurify to purify, and a test greps the source for
`dangerouslySetInnerHTML` to make sure it stays that way.

The argument has exactly one hole, and writing it down was more useful than closing it quietly: a mark
with a URL-valued attribute. `href` on a link is the whole residual risk. It's closed by an allow-list of
three schemes — `http`, `https`, `mailto` — applied at **both entrances**: `markdown-it`'s
`validateLink` on the way in, and the Link mark's `isAllowedUri` on the way out. That second one was
measured rather than assumed, and the measurement mattered: TipTap's `protocols` option is *additive*,
so configuring it alone still let `ftp:`, `tel:`, protocol-relative and bare-host hrefs through. The
schema module now carries an inventory of every attribute it can hold (the Link mark has five, not one)
so the next person who adds an Image node finds the argument they are about to break.

### A serializer and a parser are one grammar only if…

The first review found the bug that most embarrasses me, because every test was green and the fixture
that would have caught it was the most ordinary line in any CV: `[https://github.com/jane](https://github.com/jane)`.

`prosemirror-markdown`'s default link serializer has a shortcut: when a link's text equals its `href`,
it writes CommonMark's autolink form, `<https://github.com/jane>`. Perfectly legal. But our tokenizer
runs a grammar-only preset with `autolink` switched off — ADR-0015 names `[text](href)` as the one link
form — so on the very next parse those angle brackets were read as plain text. The link mark was gone and
the brackets were in the CV. Worse, 1.5's Python renderer *would* have rendered `<url>` as a link, so the
PDF and the editor would have disagreed about the same row.

AC-29's stability test — `serialize(parse(serialize(parse(md)))) === serialize(parse(md))` — passed
throughout, because it compares *strings*, and the string was stable. The loss was structural. The fix was
a link serializer that always writes `[text](href)`; the test that pins it collects the set of link-mark
hrefs from the parsed document before and after a round trip and compares those. **A serializer and a
parser are one grammar only if the parser accepts everything the serializer can emit.** Round-trip
tests should compare the thing you care about, and here it was marks, not characters.

### A rollback is a statement about the whole session

The second review finding was in the beat sweep, and its diagnosis was wrong twice before it was right.

E-20 promised that when the sweep's write loses a race — a worker decided the run between the sweep's
read and its `save` — the sweep counts a conflict and moves on to the next run. Against the in-memory fake
it did. Against Postgres, the tick crashed on the *next* run with `MissingGreenlet`: the async session was
being asked to lazy-load an attribute outside the one place it is allowed to.

The obvious diagnosis: the committing repository calls `rollback()` on a conflict, and a rollback expires
every instance in the identity map — including the remaining candidates the loop still holds. The obvious
fix: wrap each write in a SAVEPOINT with `begin_nested()`, whose rollback expires only what was modified
inside it. Both obvious, both half wrong, and the agent who implemented it measured instead of trusting
me:

- The expiry never came from our `rollback()`. A *failed flush* rolls itself back to the nearest
  transaction boundary before any `except` runs, and at the root boundary that means `dirty_only=False`
  — the whole map. Our `rollback()` was closing a transaction that was already dead.
- `begin_nested()` **flushes on entry**. The port contract is "mutate, then save", so the aggregate was
  already dirty when the wrapper opened the SAVEPOINT — and got flushed *outside* it, un-translated,
  expiring everything again.

The shape that works is `expunge` the aggregate, open the SAVEPOINT, let the inner repository `add` and
flush inside it, commit. On a refused `UPDATE` only that run is expired; the other candidates keep their
state; the tick finishes. The same family of fact had already bitten once that week: the repository read
`run.id` *after* the failed flush to log it, and the read raised `PendingRollbackError` — a
`SQLAlchemyError` — so the 409 the client was owed came out as a 503. Read what you need into a local
before the flush. A rollback, however it happens, is about the session, not the one object that failed.

### A "keep mine" nobody clicked

The third round's finding was mine to own: it came out of a fix from the second.

The autosave hook uses a TanStack Query mutation `scope` so that the two documents of a run save in
order — the letter's `PUT` waits for the CV's and carries the version it returned. That queue was also
letting a *second* save of the *same* document line up behind an in-flight one. Now trace a 409: the
first `PUT` is refused, the handler refetches the run to compare — which puts the fresh version in the
cache — and TanStack runs the queued mutation, whose `mutationFn` reads the version at execution time.
Fresh version, current text, 200. The other writer's edit is overwritten and the two-choice notice AC-33
promised never appears. Optimistic versioning exists so that two writers never silently overwrite each
other; a queue that re-reads the version and retries is *Keep my version* without the click.

The fix removes the queue for a single document: at most one `PUT` in flight per document, and a change
during a save records a *wish* — the variables to send — that the landing decides. A 200 sends the wish
once, if the text still differs from what was saved. A 409 drops it and waits for a human. The scope
stays, because two *documents* should still take turns.

### The type gate that checked nothing

The editor skeleton surfaced something older than the slice. `web/tsconfig.json` is solution-style —
`files: []` plus two project references — and a bare `tsc --noEmit` on that file compiles **zero
files** and exits 0. The Makefile, the `build` script and CI all ran that form. For four slices, the
"types" gate was `vite build`'s transpile and nothing more; it passed a deliberate
`const x: number = "nope"`.

`tsc -b --noEmit` follows the references. Turning it on found seven real errors, one of which was a
version mismatch — vitest 2 nesting its own vite 5 beside the project's vite 6, so the config file's
`test` block never type-checked — fixed by moving to a vitest that peers on vite 6. Slice 1.3's chapter
already had the sentence for this: a gate that checks a different thing than it claims is worse than no
gate, because it also supplies confidence.

### The tests that were wrong, and the discipline that let them be

Every GREEN in this slice exposed a few test defects, and the number is worth saying out loud: about
twenty across the slice. None was a test that had been captured from running the code — the rule the
codebase most fears. They were the ordinary ways a test written *before* the implementation misjudges the
world:

- the in-memory fake hands `get()` the same object the use case just mutated, so "the row is unchanged"
  is unsatisfiable against a fake with no row apart from the object;
- Testing Library computes an accessible name via a spec whose step 2A returns `""` for anything
  `hidden`, so "find the hidden tab panel by name" can never match;
- SQLAlchemy's identity map is *weakly* referencing: a "pre-loaded stale copy" nobody holds is collected
  at once, and the race you meant to stage never happens;
- a `setTimeout` armed under real timers is invisible to a fake clock installed afterwards;
- one test set `document.visibilityState = 'hidden'` and never restored it, and TanStack's focus manager
  paused every later retry in the file — the tests didn't fail, they hung;
- `userEvent.type` clicks a ProseMirror editor before typing, and where the caret lands depends on
  `elementFromPoint`, which jsdom doesn't have, so one run in three the keystrokes landed at the start.

What made this survivable was the rule that a test may not be edited in the commit that makes it pass.
Each fix went into its own test-only commit, *before* the GREEN, saying which of the spec and the test
had won and why. The history shows every RED, every fix, every GREEN, and a reviewer can check in one
`git log` that no implementer ever touched a test to make it green. Five such commits for twenty
defects, and by the end they read as the slice's most honest paragraphs.

### Working with agents that get cut off

Four times during the slice a sub-agent died mid-task on a session limit. Two of them had written nothing;
two had written *most* of their files and run *none* of the gates. The second kind is the dangerous one:
the editor skeleton's docstrings said "measured" about things nobody had run. The successor agent was
told to treat every claim in the inherited files as unverified, and it found one that was wrong
(the `protocols` option being additive). The habit generalises past agents: a file that says "measured"
is a claim about a past that may not have happened.

One agent's probe script did real harm. It called `get_settings()` under `APP_ENV=test`, got the *dev*
database URL — only the test fixtures override that, not the settings object — and its cleanup deleted
every tailoring run and guest session on dev, taking every CV and posting with it through the cascades.
Nothing on the uploads volume, nothing in the test database, nothing anyone could not re-seed. But the
lesson goes into CLAUDE.md as a footgun: anything that deletes must name the test URL explicitly and
assert `_test` is in it before its first statement.

### Smaller lessons, still worth keeping

- **TipTap in jsdom** needs `Range.prototype.getClientRects`, `getBoundingClientRect` and
  `document.elementFromPoint` polyfilled — measured by mounting one and reading the stack traces. And
  `useEditor`'s `setOptions` deliberately preserves `editable`, so read-only-on-401 must be
  `editor.setEditable(false)` from an effect, not a prop.
- **A `<Link>` outside a router throws; an `Outlet` outside a router renders nothing.** Which is why the
  layout component may keep its header but not a link home.
- **`beforeunload` guards the browser's exits. React Router's exits need `useBlocker`.** Two doors, one
  lock — and a data router consults exactly one blocker, so the lock lives in the component that owns
  both editors.
- **TanStack Query collects a query with no observer and `gcTime: 0` on the next tick.** A hook that
  wants to *read* a key it does not render must hold a disabled observer on it.
- **Tailwind v4 scans comments.** A doc comment containing the bare word "transition" shipped an unused
  CSS rule. Compare the CSS asset hash against `main` when you only changed prose.
- **A skeleton must be inert.** The frontend skeletons render roles and nothing else — no copy, no
  branching, no default — because a skeleton that already works makes the RED pass on arrival, which
  the previous two slices had each learned once.

### The fourth round: replacing six refs with one machine

Three rounds without a pass is the process's own signal that the *design* is wrong, and the owner
took it that way. The autosave hook had grown six refs — the rendered state's mirror, "in flight",
"resend wanted", "last saved", "last sent", the timer — plus a reducer, and every round had found a new
gap between two of them. Option A was to pin the remaining gaps with two red tests and three small
fixes. Option B was to throw the refs away.

B won, and the shape it produced is the one I'd teach from now. `autosaveMachine.ts` is a pure module
with no React, no TanStack and no HTTP in it: ten states (`idle`, `debouncing`, `inFlight`,
`resolvingConflict`, `conflict`, `paused`, `failed`, `invalid`, `expired`, and `leaving` for a
document whose component is gone while a save is still on the wire), eleven events, four effects
(`send`, `refetch`, `armTimer`, `clearTimer`), and one function: `step(machine, event) → { next,
effects }`. The hook holds the machine in a single ref, performs the effects, and *derives* the
rendered save state with `useSyncExternalStore` — state that is read from timers, promises and DOM
events is outside React by definition, and a `useReducer` mirror is exactly the copy whose lag round 3
had found.

Each of round 3's findings became a single transition you can point at: resend-on-200 is `inFlight +
landed200` (send once, iff the text still differs from what was just saved); the unmount rule is
`inFlight + unmount → leaving{wish}` with the text captured while the editor still exists, so nothing
ever reads a destroyed one — and the `leaving` rows of the table pass a `textNow` that *throws*, so that
sentence is an assertion; the 409 window is gone because the guard reads the machine, never a
committed React state. The reviewer ran the mutations: delete the resend transition and two tests go red;
measure "still differs" against the wrong baseline and seven do. A 10 × 11 sweep asserts that every
(state, event) pair the table doesn't name lands on the default branch — the same machine, no effects —
so a new state or event without a row fails on arrival.

The old 76-row reducer table was retired rather than edited. Two of its rules *were* the removed
design — "a second send is permitted while one is in flight" and "the reducer adopts whatever it is
told" — and a table certifying a deleted design is coverage the assertion cannot deliver. A test that
must change because the design changed is not a test edited to pass; the commit says which is which.

The fourth round passed, with four small findings that took an hour: the hook's `dispatch` had been a
`useMemo`, which React may discard — so the store created once now owns `dispatch`, the effects and the
timer, and the unmount effect can fire for exactly one reason; the docblocks that still described the
six refs were re-pointed at transitions; a StrictMode test pins the dev-only mount-unmount-mount
rehearsal that would otherwise be the first thing a newcomer breaks.

### The common thread, a sixth time

Day nine's bugs lived between a setting and what it actually does. This slice's lived between **a
mechanism and the moment it fires**: a serializer's shortcut and the parser that never learned it; a
flush that rolls itself back before your `except`; a `begin_nested()` that flushes before it opens; a
queued mutation that runs after the refetch that was meant to stop it; a timer armed before the fake
clock existed; a `useMemo` that may forget. In every case the code was reasonable and the *order* was
wrong, and in every case the fix began with someone refusing to accept my diagnosis until they had
measured it. And when three rounds of that were not enough, the answer was not a seventh ref — it was a
table you can read.

## Days thirteen and fourteen: the file at the end

Four slices in, TailorCraft could take your CV, read a job posting, rewrite both documents with a
model, and let you fix the sentences it got wrong. What it could not do was give them to you. The
whole product ended at a text box.

Slice 1.5 is the one that ends with a file in your downloads folder — four formats, two of them
cheap enough to make while you wait and two expensive enough to leave the request. It is also the
slice where a stranger's employment history becomes **HTML** for the first time, which is the one
form a browser would execute, and then becomes a **PDF on a disk**, which is the most portable and
least deletable shape it has ever had. Everything careful about this slice follows from those two
sentences.

Here is what it cost to get right.

### The pipeline that was right on paper

The plan for the rendering pipeline was, I think, genuinely good. One parse, one normalization, three
walkers:

```
Markdown → tokens (html=False) → normalize to the grammar ─┬─→ plain text
                                                            ├─→ DOCX
                                                            └─→ HTML → nh3 → WeasyPrint → PDF
```

with four obligations, each owned by exactly one stage: the parser refuses raw HTML and any link
scheme outside `http`/`https`/`mailto`; the normalization clamps `####` to `###` and turns everything
outside the grammar into text; `nh3` is a **second** lock that exists for the day someone enables a
rule; and WeasyPrint gets a `url_fetcher` that refuses every URL, so there is no outbound request to
guard at all.

Three of those four were wrong in some way that only running them revealed. Not the *ideas* — the
ideas held. The mechanisms.

### A fetcher that the library refused on its way to refusing

This is the one I want you to remember.

WeasyPrint reaches the network in exactly one place: a callable you hand it, which it calls for every
image, stylesheet, `@import` and `@font-face` in the document. Ours raises on every input. That is
the whole of "this slice makes no outbound HTTP request", and the test for it asserts that **no
socket is opened** — not that a fetch failed.

It didn't work. Feeding it hostile HTML with a remote `<img>` produced this:

```
AttributeError: 'function' object has no attribute '_fail_on_errors'
  at weasyprint/urls.py:428, inside the library's own except handler
```

WeasyPrint's `fetch` calls your fetcher, catches the exception, and then reads
`url_fetcher._fail_on_errors` off it to decide whether this is a per-resource problem (log it, render
the page without that image) or a fatal one (abandon the document). A **function** has no such
attribute. So our refusal came back out as an `AttributeError` raised *inside the library's error
handling*, the render died completely, and the adapter's `except Exception` floor would have
faithfully recorded `render_error` while saying nothing whatsoever about why.

The fix is a five-line wrapper class carrying `_fail_on_errors = False`, which every fetcher passes
through — a wrapper rather than an attribute bolted onto our function, because the *test's* recording
fetcher has no more `_fail_on_errors` than a bare function does.

Two lessons, and the second is the bigger one.

The small one: a vendor's documented extension point can have an undocumented shape requirement, and
the only way to find out is to run it against the version you actually installed.

The big one: **the floor that makes your port's promise true is also the thing that can hide why it
was needed.** An `except Exception` that translates everything into `DocumentRenderError` is correct
— it is what lets the use case promise "every failure is a recorded state" — and it is exactly why
this bug would have shipped as "some PDFs mysteriously fail" rather than as a traceback. It was
caught because the task list said to *measure* AC-30(c) with a patched socket, not to reason about it.

### An exception that is not an Exception

While measuring what WeasyPrint can throw — by walking every module in the installed package and
collecting every `BaseException` subclass, rather than reading the changelog —
`weasyprint.urls.FatalURLFetchingError` turned out to inherit from **`BaseException`**, not
`Exception`.

Which means it goes straight through `except Exception`. Every floor in this codebase is written as
`except Exception` on purpose, because `except BaseException` would swallow `asyncio.CancelledError`
and break cancellation. So the floor is right and there was a hole in it, and the only fix is to catch
that class **by name** in the specific-translation tuple above the floor.

You cannot enumerate what a library can raise by intuition. You can enumerate it by import and
`issubclass`, in about fifteen lines, and then you know.

### The sanitizer that ate its own document

The plan said, in one line: `sanitize_html(render_html(tokens, document))` → `render_pdf(html)`.

Run it and the PDF has a stray line reading **"Tailored CV"** above the candidate's name, in every
single document.

`render_html` wraps the body in `<!doctype html><html><head><title>Tailored CV</title>…`. `nh3`'s
allow-list contains the eleven tags the *document grammar* can produce — `p`, `h1`, `ul`, `a` and so
on. It does not contain `html`, `head`, `title` or `body`, and it correctly should not: an allow-list
for a document grammar has no business listing the page chrome. So `nh3` did precisely its job,
deleted the shell, and **kept the title's text content** as a bare text node at the top of the
fragment.

The fix is to sanitize the fragment and *then* wrap it — which is what the plan's own next sentence
said ("the shell around **the sanitized fragment**"), one line later, contradicting the code sample
above it. I corrected the plan in place so the next reader can't re-derive the broken order.

The lesson is about composition. Both functions were correct. The pipeline was wrong because
"sanitize" and "wrap in a document" are not commutative, and nothing in either signature says so.

### A link that will not lose only its href

The spec says: a link whose scheme we refuse should render as **its text alone, no URL**. Reasonable.

markdown-it does not do that. When `validateLink` returns `False`, the whole link rule *fails* and
the author's literal characters stay in the stream as one text token: `[click me](javascript:alert(1))`,
brackets and payload included. There is no configuration that yields a `link_open` without an
attribute.

So the PDF would spell out the attacker's `javascript:` URL as visible text. Not executable — nothing
in this pipeline can execute — but it is the payload, printed, in the document the user is about to
email to an employer.

We now recover the label from the residue with a small helper that both human-facing walkers call.
I want to flag it honestly, because it is the least comfortable thing in the slice: it is a text
transformation applied to every text token, it has a known false positive (a legitimate `[1](note)`
citation becomes `1`), and it exists because an acceptance criterion pinned the strict
`validateLink` and a failure contract row pinned the output, and those two together left no other
door. It is on the `/verify` list for exactly that reason.

### Five tests that could not build themselves

The most productive thing that happened in this slice happened three times: **an implementer stopped
and said "I think these tests are wrong" instead of making them pass.**

The first time, two application tests. One started an export job *one second before it was requested*,
which the aggregate forbids — it could never have passed against a correct implementation. The other
asserted that a job whose save was refused still reads `rendering`, which is a property of the
in-memory fake (it hands back the very object the sweep mutated), not of the code. The sibling test
one context over already had the right assertion **and a comment warning about this exact trap**; it
just hadn't been carried across.

The second time, two API tests — one measuring event-loop liveness through 20 concurrent HTTP requests
that all share a single database session (SQLAlchemy refuses concurrent operations on one; it answered
503, not 200, and no implementation could have changed that), and one privacy test that uploaded six
base CVs under a session capped at five, so it died in its own setup before reaching the assertions it
existed for.

The third time, six frontend tests. Five asserted `Download PDF · 84 KB` for a file whose fixture said
**one byte**. The tell was beautiful: `findByText(..., { exact: false })` means *the element's text
contains the matcher*, so the matcher can never be longer than the text — and a sixth test in the same
block used 86,016 bytes with the *identical* assertion and passed. Same assertion, discriminating
correctly. That is what makes it five copy-paste fixtures and not a disagreement about formatting.

Every one of those was fixed by the person who wrote the tests, never by bending the code to match.
That distinction is the entire value of the arrangement.

And one of them taught something extra: fixing the length-bound fixture let the loop-liveness test run
past its first iteration **for the first time**, which revealed a *second* bug in the same test. The
first crash had been hiding it. Bugs queue.

### The literal that was three

A test asserted that a newly created export job carries `run_version == 1`.

A tailoring run is at version **3** when it succeeds — `request`, `mark_started`, `mark_succeeded`,
one bump each — and 4 after a revision. So the assertion was simply wrong.

The interesting part is what *not* to do about it. Writing `3` and `4` would pass, today, and would
bake the tailoring run's internal transition count into an **export** test, so that changing the run's
lifecycle would break an export test for a reason having nothing to do with exports. The acceptance
criterion doesn't say "3". It says `run_version` **equals the run's `version`** — a *relationship*.
So the test now reads the run's version back and compares, and for the second case asserts the new
job's version is *greater than* the old one's, which is that row's actual claim ("the run's version
moved").

When a test has a wrong literal in it, the fix is usually not the right literal.

### The measurement that overruled the acceptance criterion

AC-11 asked for two things from the loop-liveness check: a p50 under 5 ms, and no stall over 50 ms.

Measured over twelve trials, max latency reliably exceeded 50 ms — up to 97 ms — while p50 stayed
under 0.15 ms every single time. That is not the event loop being blocked. That is the GIL, with
twenty genuinely concurrent CPU-bound Python threads taking turns and occasionally starving any other
thread, including the loop's own. The precedent test one slice back, measuring the same property for
the posting fetcher, asserts **p50 and never max** — and its docstring names this exact mechanism.

So the clause was struck, on measurement, and written up in the spec with the numbers. p50 is the
clause that discriminates the thing the criterion exists to catch: a synchronous parse *on* the loop
destroys p50, not merely the tail.

I want to be careful about how this reads, because "the measurement overruled the spec" is also what
it sounds like when someone quietly lowers a bar they couldn't clear. The difference is that the
residual gap is written down: max-latency behaviour under true 20-way concurrent render load is now
**unverified by any test**, and that is inherent to CPython at this shape rather than something a
cleverer test would reach. A struck criterion with its replacement measured and its gap named is a
decision. A struck criterion with neither is a lie that ships.

### A binding set named after the wrong thing

Slice 1.3 poisoned the dev broker by declaring two Celery queues without routing keys, so both bound
under the key `celery` — one publish would have reached both queues, meaning two deliveries of one run
and two paid model calls. The lesson went into CLAUDE.md, and this slice adds a third queue, so it was
read very carefully.

And it was wrong. Not the warning — the *check*. It said to confirm one member in each of
`_kombu.binding.celery`, `.tailoring` and `.export`. But kombu names a binding set after the
**exchange**, not the queue, and all three queues sit on the one default exchange. The healthy state
is **three members in the single set `_kombu.binding.celery`**, and the other two keys do not exist
at all. Following the documented check would have read a perfectly healthy broker as broken.

There was a second trap underneath: the broker is Redis database **1**, and `redis-cli` without
`-n 1` reads database 0, where all three sets are empty — which looks like a clean broker for entirely
the wrong reason.

Both are fixed in CLAUDE.md now. The uncomfortable part is that this was in the most-trusted document
in the repository, written down *because* it had already cost a day, and it was still wrong in a way
that would have cost another one. A footgun note is code; it needs the same scepticism.

### The directory that did not exist

The production image built. The PDF rendered inside it with a real embedded font. The API came up
healthy. And `beat` crash-looped.

```
PermissionError: [Errno 13] Permission denied: '/var/lib/tailorcraft/state/celerybeat-schedule'
```

The Dockerfile pre-creates `/var/lib/tailorcraft/uploads`. It never created
`/var/lib/tailorcraft/state`, which is where the beat schedule volume mounts. When Docker mounts an
**empty** named volume over a path that doesn't exist in the image, it creates the mount point
**root-owned** — and `beat` runs as an unprivileged user in the production target, though not in dev,
because the dev override never switches off root.

So: invisible in development, by construction, for the entire slice. Only a real production image with
real volumes finds it. That is the whole argument for the verification step that builds the shipped
image and starts all three containers, rather than trusting that a green test suite means a green
deploy.

### Working with agents that get cut off, again

Three delegated agents died mid-task on rate limits this slice. Two had written nothing; one had
written 96 KB of tests and died **before running them**.

That last one mattered. Committing what was on disk would have looked entirely reasonable — 84 tests,
collecting cleanly. Running them first showed 58 failures, of which roughly ten were not red tests at
all but **fixtures that could not construct themselves**, and those would have survived the GREEN step
and looked like implementation bugs a day later.

The habit that saved it is small: when you inherit half-finished work, don't ask "does this look
done". Run it, and then *classify every failure*. A census of failure reasons — how many are
`NotImplementedError` from the right function, how many are route-missing 404s, how many are fixture
exceptions — takes two minutes and is the difference between a red commit that means something and one
that poisons the next step.

### Smaller lessons, still worth keeping

- **`exact: false` means "contains".** So the matcher can never be longer than the text, and a test
  written that way will pass for text you did not intend and fail in a way that looks like a
  formatting bug.
- **An `await` that resolves on the wrong render is not a wait.** The empty-state test awaited a
  button that the *loading* state also renders — disabled — so it proceeded immediately and asserted
  against a pending DOM.
- **A migration's DDL is not inside your test's rollback.** Mutation-testing a migration test
  committed real DDL to the test database and left it two indexes short. Worse: the established
  recovery path checks only that the table exists, so it cannot notice a schema missing indexes or
  constraints.
- **XML forbids control characters, and Markdown doesn't.** `\x0b` survives the parse and makes
  `python-docx` raise, so a document that renders fine as PDF, text and Markdown fails *permanently*
  as DOCX. Now stripped, in the one walker that needs it.
- **PDF fonts are Type0 composite**, so a page's `/Font` has no direct `/FontDescriptor` — it carries
  `/DescendantFonts`, with the descriptor and `/FontFile2` a level down. The first version of the
  font-embed assertion checked the wrong level and failed against a perfectly good PDF.
- **Two contradictory numbers in one spec table.** The column was specified as `VARCHAR(64)` and, one
  line later, as reusing a type decorator whose implementation is `String(512)`. Reuse won — a second
  decorator differing only in a length is how one storage grammar ends up validated by two rules.
- **A vendor logger is a leak a clean adapter cannot prevent.** WeasyPrint logs the URL it failed to
  fetch, at ERROR — which is the user's own typed URL, the thing our adapter deliberately logs only
  the *scheme* of. Silencing it is a privacy control, not noise control, and the comment says so.
  (`fontTools` is the noise: 327 records per render.)
- **A render prop beats a callback when the state is computed during render.** Lifting the editor's
  save state to the page through `useState` + `useEffect` would have been a second copy, one render
  behind — stale in exactly the frame where the user just typed, which is the only frame the gate
  cares about.

### The common thread, a seventh time

Day nine's bugs lived between a setting and what it does. Slice 1.4's lived between a mechanism and the
moment it fires.

This slice's lived between **a contract and the thing on the other side of it**. A fetcher we handed to
a library that required a shape we didn't know about. A sanitizer given a document its allow-list was
never written for. A parser asked for an output it has no way to produce. A binding check written
against the wrong noun. A volume mounted over a directory that wasn't there. A test asserting the
behaviour of its own fake.

In every one, both halves were individually defensible and the *interface between them* was assumed
rather than measured. And in every one, the thing that found it was the same: someone ran it against
the real version, on the real image, and read what actually came back — instead of reasoning about what
should have.

## Day fifteen: the verify that found three

Slice 1.5 arrived at `/verify` looking finished. 1293 backend tests and 486 frontend tests, green
twice in a row. Every budget measured rather than assumed. A production image built and started.
Three ADRs. A failure contract with fifty-seven numbered rows, each one traced to a test.

`/verify` found three MAJOR defects. All three were in code that the green suite was perfectly happy
with, and all three were the kind a user would have met in the first week.

That is not a criticism of the suite. It is the single most useful thing this file records about
testing: **a test suite tells you the code does what the tests say. It cannot tell you the tests say
the right thing.** Everything below is a variation on that.

### The helper that deleted the salary range

The worst one first. A CV containing

> Negotiated salary range [100k](150k) for the team

came out of every PDF, every DOCX and every plain-text export as

> Negotiated salary range 100k

The range was gone. Silently, from the one document this product exists to produce, for a user who
is unemployed and about to attach it to an application.

The mechanism is almost elegant in how reasonable each half looks. Markdown-it refuses `150k` as a
link destination — correctly, it is not a URL — and, as day fourteen's notes already record, a
refused link does not come back as a link without an `href`. It comes back as the author's literal
characters: one text token reading `[100k](150k)`. So a helper walks every text token and recovers
the label, because the failure contract says a refused URL must never be shown to the reader.

To decide "was this refused?", the helper asked `_allow_three_schemes` — the same predicate the
parser uses. And that is the bug, in one line: **those two functions are asking different
questions.** The parser's question is *"may this become an `href`?"*, and for `150k` the answer is
rightly no. The helper's question is *"was this ever a URL, such that showing it would show a URL?"*
— and for `150k` the answer is also no, but it is a *different* no, and collapsing them deletes the
user's text.

The fix is a second predicate, `_is_refused_url`, that says yes only for a destination that *tried*
to be a URL: a scheme outside the allow-list, or a protocol-relative `//host`. No scheme at all
means it was never a URL attempt, and the literal survives byte for byte.

**Why no test caught it.** There is a fixture corpus, and the acceptance criterion requires 100 % of
it to render to all four formats. It scored 28/28. But the corpus's only link fixtures were an
accepted `https://` one and a `javascript:` one — and for `javascript:` stripping the destination is
*correct*. The corpus contained no `[label](plain-word)` anywhere, so a 100 % pass rate was measuring
a document shape the bug could not affect. It does now, mirrored into both the Python fixtures and
the TypeScript ones, so this class of document travels with the project.

### A one-character scheme is a drive letter

The fix introduced a smaller version of itself, which is worth recording because the reasoning that
settled it is reusable.

`urlsplit("C:/Users/me/cv.docx").scheme` is `"c"`. So a Windows path in a CV has a scheme, takes the
refused branch, and `[docs](C:/Users/me/cv.docx)` still collapses to `docs`.

The first instinct — mine, and the implementing agent's — was to accept it: a scheme-shaped
destination *is* a URL attempt by the grammar's own rule, and a Windows path in a CV is rare. The
reviewer argued the other way and was right, on a principle worth keeping:

**The harm is asymmetric, and only one side of it is recoverable.** Over-stripping deletes the
author's characters and the reader never learns anything was removed. Under-stripping merely shows
inert text — by the time this helper runs the link is already a text token, there is no `href`, and
nothing can be clicked, so the security cost of being wrong in *that* direction is exactly zero.

When a heuristic must be wrong somewhere, put its error on the side that shows too much rather than
the side that silently deletes. No IANA-registered scheme is one character, so the guard is
`len(scheme) > 1`, and the case is pinned from both directions — the Windows path survives, and
`javascript:` is still stripped, so the guard cannot be quietly widened into uselessness.

### An error state whose only exit reproduced the error

The export bar has nine states and a pure function that derives them. One of them says, in these
words: *"That file is no longer available — Export again."*

The button under that sentence re-issued the download that had just failed.

A 410 `export_file_gone` does not change the job row. That is deliberate and correct — the download
endpoint refuses and writes nothing. But the control decided what a click *meant* by asking the row:
`status === 'ready' && current` → download. The row still said `ready`, because nothing had told it
otherwise. So the button downloaded, got another 410, and displayed the same sentence again. A
reload did not help: the view derived to `ready` and offered *Download PDF*, which 410'd.

The copy promised a recovery the UI could not perform. The failure contract's own row says the next
action is to re-export; there was no way to re-export.

The root cause is not the 410 handling. It is that **the row was being interrogated twice** — once
for what to render, once for what a click does — and the two answers could disagree. The fix moves
the click's meaning onto the view, which is the one place that holds both what the server last said
*and* what this browser's own request just found out. The second derivation is deleted, so the two
can no longer disagree.

The test that existed asserted the sentence appeared. It asserted nothing about what the button did.
A docblock claiming a recovery its assertion cannot deliver is the same defect one level up.

### Five sentences nobody could read

Then the reviewer pulled the thread further and found the same defect one step earlier, worse.

`requestExport.isError` was read **nowhere** in the feature. The mutation was consulted for
`isPending` and `variables` and nothing else. So a refused `POST /exports` — five distinct rows of
the failure contract, each with a written *"User sees"* sentence — rendered nothing at all. The
control went from *Starting…* back to *PDF*, and the click looked as though it had not happened.

Three of those five commit **no row** by design: the per-session cap, the rate limit, and a database
failure before the enqueue. So there was nothing for the poller to surface either. The silence was
not first, it was permanent.

And the natural human response to a button that appears to do nothing is to press it again — which,
for the 429 and the session cap, is precisely the behaviour those limits exist to stop, and which
can never succeed.

A failure contract's *"User sees"* column is a promise. Fifty-seven rows were enumerated, and five
of them were promises to nobody. The enumeration was not the problem; nothing checked that the
enumerated sentences had a route to a screen.

### The test that could no longer fail

The last one I caused myself, which makes it the most instructive.

`render_html` was dead code — zero production callers — and it was the one function that built the
HTML document shell *without* the sanitize step, i.e. exactly the composition that day fourteen's
"sanitizer that ate its own document" proved wrong. Deleting it was right.

But three tests hung off it, and they had to be re-pointed somewhere. My instruction named the wrong
target; the agent noticed my wording was inconsistent, chose the sanitize-inclusive composition that
production actually uses, and I approved it. For two of the three tests that was an improvement. For
the third it was a disaster in slow motion.

That third test asserted *"the emitter produces only the eleven allowed tags"*. Run through
`sanitize_html`, that assertion is applied to the output of a function that emits only those eleven
tags **by construction**, against the same eleven-element set. It could no longer fail for any
emitter output whatsoever.

The proof took two minutes and is the only kind that counts: I broke the emitter's heading clamp so
it would write `<h4>`, and ran the file. **Thirteen passed.** With the clamp still broken, on a raw
token stream:

```
emitter output      : '<h4>Leaked</h4>'
after sanitize_html : 'Leaked'
```

The sanitizer removed the leaked tag along with its markup, so the subset assertion held trivially.

The module's own docstring had warned about this in advance, from the other direction: *"nh3 is the
second lock, not the first, and that is load-bearing… A test that only ever fed it the emitter's
output would pass for the wrong reason forever."* I had created the mirror image of the exact trap
the file warns about, three inches below the warning.

There is a second lesson underneath. Fixing it needed a fixture with `#### Heading Four` *and* a
parse that bypasses the pipeline's normalization — because `normalize_to_grammar` clamps `h4` to
`h3` upstream, so a Markdown fixture alone can never reach the emitter's own clamp. The emitter's
docstring promises the property holds *"for any stream anybody ever hands it"*. **Testing a promise
made about the back door requires going in through the back door.** A test that only enters the
front can never check it.

### Working with agents that get cut off, a third time

The session limit hit mid-round again, this time killing an agent before it wrote a single line. The
project already had a precedent for this from slice 1.3 — the coordinator finishes the work — so I
implemented both remaining changes myself.

That creates a different risk, and it is worth naming: the implementer and the coordinator became
the same party, which removes exactly the independence the review step exists to provide. The
mitigation was to say so explicitly when handing the work to the reviewer and ask it to judge the
code rather than the process note. It passed on the merits, and the vacuous-test defect I had caused
was caught by the reviewer, not by me — which is the argument for keeping that step honest even when
it is inconvenient.

The other discipline that paid off all round: **the implementer never edits a test.** Three times an
agent stopped and reported rather than touching one, and each time the test really was wrong. Once
it was six tests clicking a *disabled* button — `findByRole` resolves on the pending render, where
the control is still disabled, so the click was a no-op and no request ever fired. Those six had
produced a red that looked convincing (`Unable to find an element with the text…`) but proved only
an absence, exactly as an `ImportError` red does. What made them trustworthy afterwards was mutation
testing: corrupt one sentence and flip one `retryable`, and confirm exactly those two tests fail.

I did edit two test files myself, and said so in the commit bodies rather than hoping nobody looked.
The reviewer checked all three such edits across four rounds and confirmed no assertion moved. One
of them is worth keeping as a rule: a cast written to let a RED test compile against a type that
does not exist yet is legitimate scaffolding — and **a RED-phase escape hatch that outlives its RED
is indistinguishable from a suppressed error.** Remove it in the GREEN.

### The test that failed because the machine was fast

This one arrived after `/verify` had already passed, from CI, which is the right place for it to
arrive from.

The export slice has a test that asks a blunt question: while twenty CPU-bound renders run
concurrently, does the event loop still answer `/health/live` promptly? It hammers that endpoint on
a 1 ms cadence, collects the latencies, and asserts a **p50 under 5 ms**. Before it concludes
anything it checks it has at least twenty samples — because a p50 over three numbers is not a p50.

It went red on GitHub's runner:

```
only 16 /health/live samples were taken during the 20 concurrent renders
assert 16 >= 20
latencies: [0.00145, 0.00050, 0.00050, 0.00051, ...]
```

Read the numbers before the message. Half a millisecond. The loop was *superb*. The property the
test exists to guard held with enormous margin — and the test failed anyway, on its own
precondition, because the renders finished before the sampler could take twenty ticks.

Each worker rendered a fixed twelve times, a number chosen so the batch "lasts long enough for the
sampler to collect its floor". On a fast machine, 240 renders take under 16 ms. **So the guard got
harder to satisfy the better the machine performed.**

A day earlier the same test had failed on my laptop for the opposite reason — p50 drifting past its
bound under load — and I had written it up as "will eventually fail on a busy laptop". That was half
right in the way that is worse than being wrong: it named a real failure mode and implied it was the
only one. The flake was bidirectional. Slow machines trip the p50; fast machines trip the floor.

The floor itself was never the problem — refusing to draw a conclusion from too little data is
exactly right. The problem was **coupling it to how long the work happened to take**, which is
neither controlled by the test nor related to what it measures. The renders now run until the
sampler signals it has its twenty samples. The batch's duration became an *output* instead of an
assumption, and the count assertion became a self-check on something guaranteed rather than a race.

### The mutation that would not die

Then the verification turned up something better than the fix.

The rule in this project is that a test claiming to guard a regression must be observed failing when
you reintroduce it. So: drop the `asyncio.to_thread` hop from the renderer, making the render
synchronous on the event loop, and confirm p50 collapses.

It did not collapse. It **hung** — one core at 99.9%, zero responses, for eight to ten minutes,
until the pytest processes were killed from outside the container. The freshly-added
`asyncio.wait_for(..., timeout=30)` never fired.

The reason is worth carrying well beyond this test. A coroutine that wraps a synchronous call and
contains **no internal `await`** has no suspension point. `asyncio`'s cancellation is cooperative:
`CancelledError` is delivered *at* an `await` boundary. If there isn't one, there is nowhere to
deliver it, and nothing short of an OS signal interrupts the work. `wait_for` does not "stop" a
coroutine — it asks one to stop at its next opportunity, and a fully synchronous body never has one.

Two things follow. First, this is a *stronger* proof of the property than the one we went looking
for: not "the loop got slower" but "the loop stopped entirely, and the test harness's own timeout
could not save it". Second, and more usefully: **a `wait_for` hang-guard around CPU-bound work
protects only against a partial regression** — something slower, something that still yields
occasionally. Against the total case it is decorative. Making it real needs an OS-thread watchdog
with a hard `os._exit`, which was judged disproportionate here and written down rather than quietly
assumed away.

This is the async lesson CLAUDE.md has been warning about since slice 1.1, met in its purest form.
"A synchronous CPU-bound call inside an async route blocks the event loop for every concurrent user"
is the sentence. Watching a timeout fail to fire while a core pegs is the sentence with teeth.

### The common thread, an eighth time

Day fourteen's bugs lived between a contract and the thing on the other side of it. This round's
lived between **a test and the thing it claimed to be about**.

A corpus that scored 100 % on documents the bug could not affect. A test that asserted a sentence
appeared and nothing about what its button did. Fifty-seven enumerated failure rows, five of whose
promised sentences had no route to a screen. An assertion moved one function downstream and rendered
incapable of failing.

Every one of them was green. Every one of them was measuring something adjacent to the thing it was
named after. The tool that found each one was the same, and it is the only one that works: **take
the thing the test claims to guard, break it on purpose, and check that the test notices.** Five
times this round that check was run. Five times it changed the answer — and the fifth ran after
`/verify` had already passed, on a test that was failing while the thing it measured was perfect.

## What's next

Slice 1.5 is **verified and in review**: **1314 backend and 504 frontend tests**, green twice in a
row, the production image verified by building it and starting all three containers on it, and every
budget measured rather than assumed — inline downloads at a p95 of 11 ms against a 500 ms budget,
`POST` to a finished PDF at a p95 of 0.17 s against 10 s, and 100 % of the fixture corpus rendering to
all four formats. `/verify` took four rounds, found three MAJOR defects in a suite that was already
green, and the pull request is open.

Open, and named rather than quietly carried:
- **AC-37 forces an accessibility regression.** Pinning *"Preparing your PDF… 3s"* as one contiguous
  string means the count cannot hide in an `aria-hidden` span the way slice 1.3 hides it, so it is
  announced every second. Fixing it properly means relaxing the criterion.
- **AC-42's 401 copy ships without its link home.** Still blocked, and for a sharper reason than
  before: the view's union *was* widened during `/verify` — but the new tests re-pinned it with a
  whole-object `toEqual` in the same commit, so adding a link means editing a test again. A shape
  loosened and re-tightened in one motion is no looser than it started.
- **X-46's stale-download log line is unbuilt.** The contract promises a line when the API knowingly
  serves an older file; the router logs nothing. Building it means widening a use case's return type
  to carry a cross-aggregate fact, for one log line. The reviewer's recommendation is to strike the
  cell instead — `current` is already reported on every one-second poll, so the line would be a
  *derived copy* that can disagree with the resource. If the operational question is ever genuinely
  asked, a domain event is the vehicle.
- **A test lies to a settings field.** `model_copy` writes a float into an `int`, and does not
  validate, so the render-timeout branch is proved against a value the type forbids. A field a test
  must lie about is a field that wants to be a float.
- **`test_posting_fetcher_event_loop.py` carries the same latent shape** AC-11's liveness test just
  had to have fixed: a "at least 20 samples" floor coupled to how long a fixed batch of work happens
  to take. It has not flaked, probably because network I/O plus `trafilatura` is slow enough that the
  sampler always gets there first. Fix it the same way if it ever flares.
- **`markdown_it` is an unsilenced vendor logger sitting on the raw CV.** Measured: it does not leak
  today — its debug records are counts, not text. That is the same "clean today" argument the
  `httpcore` note already makes, on the one library holding the document.
- **Max-latency under concurrent render load is unverified** (see the measurement that overruled the
  criterion, above).
- **The production image has no `pytest`**, so running the slow render check inside it needs a
  per-invocation install. Baking test tooling into the shipped image is the wrong direction; a `test`
  build target on top of `production` is the call, and nobody has made it.

Still carried from earlier slices:

- **Startup refusals that never exit under uvicorn** (now three of them — 1.5 added the export
  stale-window guard): `devops`, before the deploy SSH secrets are set.
- **Very long CVs** can exceed the per-attempt timeout: a later slice, measured first.
- **Beat isn't monitored**, because `/health/ready` can't see it: slice 1.6, alongside the purge.
- **The editor is not lazy-loaded.** 530 kB of TipTap and friends load on the workspace where nobody
  edits. Whoever next measures first paint decides.
- **A paused document whose author leaves** sends into the 429 window and may lose the text if refused
  again; a `leaving`-with-timer state is the model if it is ever wanted. Noted in the machine.
- **The deploy path is still unproven, but the gate is real** — corrected on 2026-09-19 by reading
  the GitHub API instead of these notes. The `production` environment carries a required-reviewer
  rule and a protected-branch policy, and the repo holds no secrets at all, so a merge to `main`
  builds and then waits for a human. The earlier note here said the opposite, and it was repeated
  through an entire slice after it had stopped being true. The habit that caused it is the one worth
  naming: a control you have read about is not a control you have checked.

Next is 1.6: retention. It is the slice that finally deletes things, and 1.5 handed it two
guarantees to build on — every export row cascades from its guest session, and every file's key is a
pure function of the row's id and format, so the purge can find a file from a row, or reconstruct one
from an id after the row is gone. It also handed it a new problem: the uploads volume now holds output
as well as input, written by a different container than the one that reads it.

The three obligations 1.4 wrote down rather than met are met. The first HTML string in this product's
document path exists now, lives for the length of one function call, and never reaches a log, a row, a
response or Sentry.

The specs die when the features ship. This file doesn't.

---

# Slice 1.6 — retention, or: the first thing that deletes

The previous chapter ended by saying 1.6 is "the slice that finally deletes things." That turned out
to be the least interesting thing about it.

Here is the honest summary. The purge itself — find expired sessions, delete the rows, unlink the
files — is about forty lines of application code and it was right almost immediately. What took the
slice was everything around it: the tests that looked like they were checking something and weren't,
the fixture that hung CI for twenty minutes, a file-deletion bug that had been latent since 1.1, and
a two-second health check that nobody had ever timed.

## Deleting is easy. Knowing you deleted the right thing is not.

Start with the shape of the problem, because it explains every decision that follows.

A purge touches **two systems that cannot be committed together**: rows in Postgres, and files on a
volume. There is no transaction spanning them. So you have to choose which one goes first, and the
choice is really a choice about *what survives a crash in between*.

- Unlink the file first, crash, and you have a **row pointing at nothing**. A user clicks Download
  and gets an error. That row is a lie, and nothing can find it except the user who trips over it.
- Delete the row first, crash, and you have a **file nobody references**. Invisible, harmless,
  occupying disk — and findable later, because the filename is a UUID and the layout is walkable
  without the database.

ADR-0006 chose rows-first back in Phase 0, and this slice is where that sentence had to become code.
"Rows first, *committed*, then files" — the word *committed* is doing real work. An uncommitted
delete followed by an unlink gives you the broken-download case anyway, on a rollback instead of a
crash. So the commit is per-session, in the composition root, and the use case never names a
transaction at all (it may not — that's ADR-0002's layering rule).

The analogy I keep coming back to: it's like demolishing a building and then cancelling the parking
permit, versus cancelling the permit and then demolishing. Both orders end in the same place. Only
one of them leaves a hole in the ground that nobody has the paperwork for.

## The bug that three passing tests were happy with

Now the part worth the price of admission.

A file in this system is addressed by a `FileRef` — an opaque key with a strict grammar, ending
`.pdf`, `.docx` or `.txt`. When we write a file we write it as `<key>.part` first, `fsync`, then
`os.replace` it onto the real key. That rename is atomic, so a reader never sees half a file, and a
crash mid-write leaves a `.part` for the sweep to collect. Standard, careful, correct.

Here is the thing nobody noticed: **a `.part` file cannot be a `FileRef`.** The grammar forbids it.
So when the orphan scanner finds `abc.pdf.part`, it hands back the *base* ref (`abc.pdf`) plus a
separate `is_partial: true` flag. Perfectly reasonable.

And then the sweep called `files.delete(ref)` — the same call it uses for every other file.

`LocalFileStore.delete` unlinks `root/<ref.key>`. The **final** key. Not the `.part`. With
`missing_ok=True`, so it doesn't even complain.

Two consequences, and the second one is the bad one:

1. The `.part` is never deleted, and is reported as `reclaimed`. It comes back every sweep, for
   ever. The report says a thing that did not happen.
2. **If a file exists at that final key, the sweep deletes the live file.** And partials are
   deliberately excluded from the "is this referenced?" cross-check — because nothing ever
   references a `.part` — so the one guard designed to prevent exactly this *cannot fire*.

Is that reachable? Yes, and not exotically. `put` #1 succeeds, so `K` exists and a `ready` row points
at it. The Celery task is redelivered (which happens — `task_acks_late` doesn't mean what people
think). `put` #2 starts, writes `K.part`, and the worker dies before `os.replace`. Now both exist,
`K` is live and referenced, and the next orphan sweep deletes it.

**The test for this behaviour passed the whole time.** It asserted against a recording fake — a stub
that logs "you called `delete` with this ref". A fake has no filesystem. It cannot tell `K` from
`K.part`, because on a fake there *is* no difference. The test looked like it guarded the behaviour
and structurally could not.

The fix took ten minutes. Finding it took rewriting the test to drive a **real** `LocalFileStore`
over a real temp directory, with real `os.utime` ages — at which point it failed instantly with
`assert not part_path.exists()` → `assert not True`, and then, worse and better,
`AssertionError: the live, referenced file must survive the .part reclaim`.

The lesson is already written in this repo, in slice 1.5's notes and in the R-42 row of this slice's
own failure contract: *assert against direct filesystem checks, not against the report the code
produced*. It was written down. It still happened. Writing a rule down is not the same as having it
reach the moment where it applies.

**And the fix itself had a fork in it.** The obvious move is `delete(ref, partial=True)` — one
method, one flag. I went with a second method, `delete_partial(ref)`, and the reasoning is worth
keeping: a boolean would have fixed this *instance* and preserved the *shape that caused it*. One
call site, one flag threaded in from a variable, and the wrong value silently deletes a stranger's
CV. Two differently-named methods cannot be confused by a caller who forgot which way the flag
pointed. When the failure mode is "silently destroys data", spend the extra method.

A nice side-effect: adding one method to the `FileStorePort` Protocol produced **twelve
`mypy --strict` errors across six files** — every test double that claimed to implement the port. The
contract change proved its own reach. That's the argument for the port being a `Protocol` in
`domain/` rather than an informal convention, made concretely rather than theoretically.

## The test that hung CI for twenty minutes

Second story, shorter, and it's a pure Postgres lesson.

A test needed to force a `DELETE` to fail mid-batch, to prove the SAVEPOINT contains the failure and
the rest of the batch survives. The way to do that is hold a row lock from another connection and set
`lock_timeout` so the purge's delete gives up quickly.

It hung. Not failed — hung, producing zero output, until I killed it by hand.

`pg_stat_activity` told the story: one connection `idle in transaction` holding the lock, two others
blocked on `Lock: transactionid` with an unbounded wait. The `SET lock_timeout` had simply not
applied.

Why: **`SET` is per-connection, and the purge commits per session.** SQLAlchemy's `QueuePool` checks
a connection back into the pool at the end of each transaction and may hand you a different physical
connection next time. By the time the loop reached the locked row, it was on a connection that had
never seen the `SET`.

Two-part fix, both parts necessary:
- **Pin one physical connection** for the whole test (`engine.connect()` once) and bind the
  sessionmaker to *that*, not to the engine.
- **Commit the `SET`** — because a bare `SET` is itself transactional and reverts on rollback.

Every pinned connection in that file now also carries `statement_timeout = 5s`, so any future
accidental lock fails in seconds with a Postgres error naming the timeout, rather than hanging.
Because here is the thing about a hanging test: **it is worse than a failing one.** A failure names
its cause in the output. A hang produces nothing, CI sits on it until the job timeout, and whoever
picks it up starts from zero.

## Two ways to fail, pointing in opposite directions

This slice has two mechanisms that can't reach Redis or Postgres, and they fail **opposite ways** on
purpose. A reader who meets only one of them will "fix" the other for consistency, so both carry the
argument at the point of the code.

- **The purge lock fails OPEN.** Redis down? Run the purge anyway. The cost of a skipped purge is a
  broken privacy promise that compounds every hour. The cost of two overlapping purges is duplicated
  work on a job that is idempotent by construction — a second `DELETE` affects zero rows, and
  `delete` is `missing_ok`. The lock is *advisory*; it is not what makes concurrency safe.
- **The orphan sweep's cross-check fails CLOSED.** Can't ask the database whether a file is
  referenced? Delete nothing, exit 1. Because deleting a file because you *couldn't ask* is the one
  irreversible mistake this tool can make.

One sentence generates both: **put a mechanism's failure on the side whose loss is recoverable.**
Duplicated work is recoverable. A deleted file is not.

There's a subtlety I'd have missed without writing it out: the lock had to return **three** states,
not a boolean. "I got it", "someone else has it", "I couldn't ask". A boolean collapses the last two,
and then Redis hiccuping looks identical to a purge already running — so the job skips, logs
"skipped", and exits 0. Which is precisely the trap: a check asserting "the purge ran successfully"
passes against a run that never happened.

## A number nobody had ever measured

The acceptance criteria said to measure `/health/ready` against its 300 ms budget. So I did.

**2143 ms p95.** Seven times over.

Before blaming the new probe, I timed each one separately: `postgres` 0.7 ms, `redis` 1.1 ms, the new
`guest_purge` probe **1.8 ms**… and `celery` **2128 ms**.

`control.ping(timeout=2.0)` is a broadcast with **no reply limit**, so it waits the full two seconds
regardless of how fast the worker answers. Proved it three ways on the same box, one worker running:
`ping(timeout=2.0)` → 2038 ms. `ping(timeout=0.5)` → 511 ms. `ping(timeout=2.0, limit=1)` → **4.0 ms**,
returning *the same single reply*.

This endpoint has cost two seconds since Phase 0. Nobody noticed because nobody timed it — it always
*worked*, and "works" and "works within budget" are different claims. The deploy's readiness gate
polls it.

I did **not** fix it, and that restraint is the interesting part. `limit=1` is one keyword, but it
changes an existing probe's observable output: `detail` currently reports `"N worker(s)"` and with a
limit it would always say one. The probe's real contract is "did *any* worker answer" — so the count
is a nicety — but trading it away is a decision for whoever owns that endpoint, not something a
retention slice should smuggle in. It's recorded with an owner and a trigger instead.

That's the discipline I'd want applied to my own work: **measure everything the criteria name, report
what you find even when it isn't yours, and don't quietly widen your own scope to fix it.**

## Small things worth keeping

- **`NotImplementedError` subclasses `RuntimeError`.** A red-first test asserting "an unexpected
  exception propagates" with `pytest.raises(RuntimeError)` passes *vacuously* against a skeleton
  that raises `NotImplementedError`. It looks like a passing contract test and proves nothing. Pin
  the exact type.
- **A skeleton that does nothing satisfies every "absence" assertion.** "The dry run never calls
  delete" is trivially true of a method whose body is `raise NotImplementedError`. Every absence
  assertion needs a positive one beside it that actually discriminates.
- **A method that ignores its own field looks like a bug.** `RetentionWindow.expiry_cutoff(now)`
  returns `now` and never reads `hours`, because the window was already frozen into `expires_at` when
  the session started. The plausible "fix" — subtracting the window again — turns a 24-hour promise
  into a 48-hour one *with no symptom whatsoever*: the job still runs, still logs, still deletes,
  just a day late. Three parametrized tests over 1h/24h/999h exist solely to catch that edit.
- **The dev uploads volume had 753 orphaned files out of 827.** The arithmetic reconciles exactly in
  both directions, which is how you tell residue from a broken cross-check.
- **The test database had a committed, already-expired session in it** — so `count_expired` returned
  1 on a supposedly empty database. Scope assertions to ids your test created; an absolute count is
  one stray row away from lying to you.

## What `/verify` found, or: four ways to promise something and not check it

The slice went into `/verify` with 1423 passing tests and came out with 1456. That arithmetic is the
least interesting part. What matters is that all four things review found were *the same kind of
thing*, and it is a kind that a green suite is structurally incapable of noticing.

Every one of them was **something the spec promised that no test asserted.**

Not a bug. Not a design flaw. A gap between a document that says "this is guaranteed" and a codebase
where nothing checks it. The suite was green because the suite never asked.

- **The beat entry and its Celery task had no test whatsoever.** Five acceptance criteria — the
  schedule, the interval, the queue, the thinness of the task, the absence of retries — and not one
  line of test between them. Including, and this is the part that should make you wince,
  `GUEST_PURGE_ENABLED`: the single control keeping the first `DELETE` in this codebase off an
  automatic schedule before anyone has rehearsed it. **Nothing proved the flag worked.** It happened
  to. Nobody had checked.
- **AC-38's privacy test did not exist**, and had never even been given a task number. Meanwhile the
  spec's Privacy section said the "never logged" list was *"asserted by AC-38's planted-marker test,
  **not by intention**."* That sentence had been false since the day it was written. It was written
  precisely to stop someone relying on intention, and then it became the thing being relied on.
- **R-3 and R-4 named two log events that existed nowhere in the source.** More on this below,
  because the consequence is funnier and worse than it sounds.
- **The symlink seam** — a whole story of its own, three sections down.

If you want one transferable idea from this slice, it is this: **a specification is not a test, and a
sentence in a spec claiming a test exists is worth less than no sentence at all** — because the empty
spec leaves you suspicious, and the confident one buys your trust for free.

## The job whose failure mode is silence, failing silently

R-3 and R-4 were rows in the failure contract. Each specified a log line: when one session's `DELETE`
is refused, log `retention.session_purge_failed` with the session id and the error type. Neither
event name appeared anywhere in `api/src/`. And the handler was worse than missing — it was this:

```python
except Exception:          # note: no `as exc`
    sessions_failed += 1
    continue
```

The exception was never bound. So `error_type` wasn't merely unlogged, it was **unrecoverable in
principle**: by the time anyone wanted it, the object was gone.

Now follow it through, because this is where it stops being a missing feature and becomes the slice
contradicting its own reason to exist. The CLI's batch loop ends with:

```python
if limit is not None or report.sessions_deleted == 0:
    break
```

Perfectly sensible — a batch that deleted nothing has nothing left to try. But candidates arrive
oldest-expiry-first, and a session whose `DELETE` refuses *permanently* (a lock that never clears, a
constraint nobody predicted) is never deleted and therefore never leaves the front of the queue. So
every hour, for ever: the job runs, tries it, fails, deletes the others, stops. The run **exits 0**.
`overdue` sits above zero and never falls. And nothing, anywhere, names the session or the reason.

This slice exists because *"a job whose only failure symptom is silence cannot be silently broken."*
That is the sentence in the spec. And the purge had built itself a silent failure one level down,
inside the very mechanism meant to prevent one.

The fix is the interesting part, because the obvious repair was wrong. There is a `structlog` call
three lines below that handler. Using it would have worked and would have broken the architecture:
`application/` does not log, and — less obviously — **a log line emitted from there is a record the
AC-38 privacy test cannot see.** Instead the use case *returns* its failures (`PurgeReport` grew two
tuples of frozen value objects) and the two entry points emit them. The layer stays silent, and every
record the system writes stays inside the privacy test's field of view.

That meant widening `PurgeReport`, whose acceptance criterion pinned it to "counts and instants only"
with a test asserting the exact field set. **That test went red, which is the mechanism working.** The
widening got argued in a spec amendment before the test was touched — what forced it, why the
criterion's *intent* survives (a session id and a class name are not text a user wrote), and what
rejected alternative was considered and why its precedent didn't transfer. Then the test was widened.

The order matters: argue, then widen. A test that changes in the same commit that makes it pass is
the failure the whole red-first cycle exists to prevent.

## The same bug three times, or: the thing named is not the thing acted on

You already met the `.part` bug earlier in this chapter — the partial file that survived while a live
file beside it was deleted. During `/verify` the same shape turned up **twice more**, both in the file
store, and it is worth laying all three side by side because the pattern is the lesson.

The review flagged something small: `_resolve_contained` calls `Path.resolve()`, and `resolve()`
follows symlinks. Which means the path handed to `unlink` is the link's **target**.

Here is why that was newly dangerous, and it is a genuinely subtle bit of reasoning. `resolve()` had
been there since slice 1.1 and had never been a problem, because `delete` was only ever called with a
`FileRef` derived from a **database row**. The orphan sweep changed the premise: it is the first
caller in this codebase that deletes by a name it **discovered on disk**. A pre-existing line became a
deletion primitive the day a new caller arrived with untrusted input.

Plant a symlink at a `FileRef`-shaped key pointing at another session's live CV, and: the scanner
reports it (the name parses), the cross-check clears it as an orphan (*the link's* key is in no row),
and the sweep "reclaims" it — **destroying a live, referenced file belonging to a different user**
while the link itself sits there untouched and the report cheerfully says `reclaimed: 1`.

The scanner, incidentally, was blameless. It passes `follow_symlinks=False` to everything and never
descends a link. Two components either side of one seam, each locally correct, with **opposite
symlink policies** — and the bug living in the gap. Its comment even claimed a link "cannot walk this
job out of the store root," which was true of the walk and quietly false of the pair.

Then, following the fix rather than closing the ticket, a third instance surfaced. `_put_sync` opened
`<key>.part` with a plain `open()`. The containment guard covered the *final* key; `.part` is a
different name, so it never applied. So: bytes get written through the link onto someone else's file,
and then `os.replace` — which renames a link rather than following it — **installs the symlink at the
real key**, permanently. One upload, an arbitrary file overwritten, and that storage key is a symlink
from then on.

Three instances, one sentence: **the thing named is not always the thing acted on.** And all three
were invisible to a recording fake, because a fake has no filesystem and therefore no difference
between `K` and `K.part`, and no difference between a link and a file. Every one was found by a test
driving a **real** filesystem.

The repair is uniform, which is the part I'd want to remember. Rather than four arguments about four
methods, the module docstring now makes one claim: `put` and `get` open `O_NOFOLLOW` and work on the
**descriptor**; `delete`/`delete_partial` call `unlink`, which removes a link and never its target;
and `_resolve_contained` refuses a final-component link — *but it is a check-then-use, so it is the
outer lock and never the only one.* That last clause is the whole reason `O_NOFOLLOW` is there: the
check and the use are two syscalls, and a name can change meaning in between.

Two details worth stealing:

- **`os.fchmod(fd, …)` instead of `os.chmod(path, …)`.** A descriptor cannot be re-pointed between
  the open and the chmod. It is also immune to the umask, which `O_CREAT`'s mode argument is not — so
  the file is now *created* at `0600` rather than created world-readable and narrowed a moment later.
- **The descriptor-leak fix removed code.** Both paths now pass one `_nofollow_opener` to `open()`'s
  `opener=` hook. `open()` takes ownership of the descriptor the opener returns, so CPython closes it
  if anything downstream raises. The leak is gone *by construction* instead of by a handler, at both
  sites, and `put` lost a local variable in the process.

## The test that was pinning the wrong lock

One more, because it is the most instructive failure of the round and it was mine.

A test called `test_get_translates_eloop_to_file_store_unavailable_not_stored_file_missing` planted a
symlink, called `get`, and asserted the right exception type. It passed. Its docstring explained that
the symlink makes `open()` raise `ELOOP`.

It does not. `_get_sync` evaluates `_resolve_contained(ref)` as the *argument* to `open()`, and that
check refuses the link first — so the exception came from the containment check, `__cause__` was
`None`, and no `OSError` was ever involved. The assertions were all true. They were pinning the outer
lock for the third time, while the docstring told any future reader that the opener was covered.

Delete `opener=_nofollow_opener` and that test stays green, under a comment vouching for it.

This is CLAUDE.md's own rule — *a docblock claiming coverage the assertion cannot deliver is the same
defect one level up* — in its nastiest form, because the false comment is worse than the weak test.
The fix was to make the test bypass containment so it hits the path it names. The proof is that it
now **reddens when the opener is removed**, and it demonstrably did not before.

If you take one habit from this: when you write a test for a new guard, delete the guard and watch
the test fail. If it stays green, you tested something else.

## Two mistakes of mine, recorded because they cost time

**I reported a test failure that wasn't one.** Running the suite twice in a row is an acceptance
criterion here — a second run that fails means Redis state leaked. I ran it, saw four failures, and
reported AC-40 as failing. It wasn't. I was running the suite while a review agent ran its own gates
against the same containers, and `clear_redis` calls `flushdb()`, which is **global**. Each run was
deleting the other's rate-limiter counters mid-test; the limiters fail open, so a third request that
should have been `429` came back `201`.

The evidence was in front of me before I reported it: **a different set of unrelated tests failed each
run, and every one passed in isolation.** That pattern means shared-state contention, essentially
always. It does not mean a defect in the code under test. I read it the wrong way round.

The durable lesson isn't about me, though — it's that **this suite cannot be run concurrently and
nothing tells you so.** Reach for `pytest -n`, or just a second terminal, and you get what looks
exactly like flaky application code. That is now written in `clear_redis`'s own docstring (with the
fix, if it's ever needed: a per-run key prefix, not a narrower flush, which would bring back the
leftover-lock hazard) and in CLAUDE.md beside the other Redis warnings.

**I fixed a false claim in two places and missed the third.** A docstring asserted that `error_type`
could only ever be a class name *structurally*, because `from_exception` was "the only way this value
is built." Not true: the dataclass constructor is public, and the tests use it directly. It is a
convention the call sites keep, not a property the type enforces. I corrected it in the value object
and in the spec — and review found the same claim surviving verbatim in `log_events.py`, in its
strongest wording, plus a softer fourth copy in the use case.

Four copies of one sentence, and I'd fixed half of them. When a claim is worth stating in more than
one place, `grep` for the claim before you declare it corrected — the copy you miss is the one someone
relies on.

## An inconsistency I chose to ship, and wrote down

The symlink fix routes a planted link into the sweep's `unrecognized` count, where it is skipped and
never deleted. Correct behaviour. But `unrecognized` now means two things: "a stray `.DS_Store`
someone dropped in" (residue, ignore it) and "a symlink at a key the store would never create, so
something *else* wrote to this volume" (investigate this now).

A count that means two things is a count nobody acts on, and the weaker meaning is the one that gets
assumed.

What makes this properly awkward is that **this is the exact argument the slice had already used to
refuse folding R-38 into `failed`** — *"folding 'we could not even look here' into it would make one
number mean two things."* Same reasoning, applied in one place and not the other.

The honest fix is a second counter. The call was to document the limitation instead — the two causes
are indistinguishable from the report, here is the `find -type l` that tells them apart, and the
counter is the fix if a planted link is ever actually found. That trade is defensible (the trigger
requires prior write access to the volume) and it is still an inconsistency.

It is in the spec, in writing, labelled as the cost of shipping now. Which is the point: **a known
inconsistency that is written down is a decision; the same inconsistency undocumented is just a
mistake nobody has met yet.**

## The test I wrote to catch a bug, which could not catch that bug

This one is my favourite thing that happened in the whole slice, and it happened after `/verify` had
already said PASS.

There was one automatable task left: AC-42, the criterion that says the orphan sweep's directory walk
must not block the event loop. The claim it guards is a real one. The sweep walks a whole volume —
thousands of `stat` calls — and if that runs on the event loop instead of in a worker thread, every
other user of the app waits for the whole walk. No error, no log line, nothing on a dashboard. The
app is just *slow*, for everyone, until the sweep finishes.

So I wrote the test the way the spec asks and the way the two existing tests in the codebase do it:
start hammering a trivial health-check endpoint, start the heavy work alongside it, and assert the
health check's median response time stays under five milliseconds. Blocked loop, slow health check.
Obvious.

It passed. Green, first try, 0.33 ms median against a 5 ms budget.

That should have been a good moment, and this project has trained me to distrust good moments. There
is a rule in `CLAUDE.md` that exists precisely for this: *if a test says it guards a regression,
verify it fails when you reintroduce that regression.* So I broke the scanner on purpose — took the
`asyncio.to_thread` out of the walk, which is the entire mechanism the criterion is about — and ran
the test again.

**It passed again.** Median under a millisecond. A test written to catch exactly one defect, run
against exactly that defect, reporting that everything was fine.

### Why it could not fail

The tell was in the corner of the screen. The healthy run took 3 seconds. The broken run took 27. The
blocking was massive, and it was visible the whole time — just not to the assertion.

Here is the mechanism, and it is worth internalising because it is not specific to this codebase.

The test drives the app *in-process*. There is no real HTTP, no socket; the test client calls the
application's coroutines directly. And `/health/live` deliberately does nothing — no database, no
Redis, no disk. Put those two facts together and you get something unexpected: **a request to that
endpoint never hits a real suspension point.** It runs from start to finish through nested `await`s
that never actually give the event loop a chance to go and do something else.

Which means the event loop can never switch to the blocking work *in the middle of a request*. A
request that starts while the loop is free finishes while the loop is free, at full speed, no matter
how long the loop was frozen before it started or how long it will be frozen after.

I was timing the one window in which the loop is, by construction, not blocked.

It is a bit like testing whether a doctor's waiting room is backed up by timing how long the
appointment takes once you are in the room. The appointment is always seven minutes. The three hours
you spent in the waiting room never appear in the measurement — and the waiting room is the entire
thing you wanted to know about.

### The fix, which is one line and a rename

Measure the wait, not the appointment. Each sample now times a one-millisecond nap **plus** the
request, and subtracts the nap. What is left is the loop's *turnaround*: how late the timer fired,
plus how long the answer took. A healthy loop is late by microseconds. A loop stuck inside a 300 ms
synchronous directory walk cannot answer until it is done, and now the number says so.

Same mutation, same scanner, same everything else:

| | median turnaround |
|---|---|
| walk in a thread (correct) | **0.62 ms** |
| walk on the loop (the bug) | **1263.71 ms** |

Two thousand times apart. That is what an assertion that can actually fail looks like.

### The part that made my stomach drop

If the brand-new test had this defect, what about the two that had been in the repo for months?

I checked the one for the job-posting fetcher — AC-10, written back in slice 1.2, with a beautiful
two-paragraph docstring explaining exactly which property it pins. Same in-process client, same
no-I/O endpoint, same median-of-request-times.

I broke *its* mechanism — took the `to_thread` out of the HTML extraction — and ran it.

Green.

That test had been passing for four slices. It had never once been able to fail.

### A second thing, which decided a number

Fixing it was not just a matter of swapping in the turnaround measurement. That helped and was not
enough, and the reason is a property of this kind of measurement that I had not thought about before:

**Blocking suppresses sampling.** While the loop is frozen, the sampler cannot take samples. So the
frozen periods are systematically *under-represented* in the very dataset you are computing a median
over. A median is only sensitive to blocking when the loop is blocked more than half the time.

For the orphan scanner that is satisfied — the walk starts instantly and blocks continuously, so
every sample lands on it. For the fetcher it is not: a fetch is *download first, then parse*, and
only the parse is the part under test. The first twenty samples all land in the download phase,
before the thing being tested has even started, and the median over them is a median over a warm-up.

The fix was to make the fetches loop until the sampler has its samples, and to raise the sample count
from 20 to 200 so the median lands inside the parse phase. Measured, not guessed — at 20 the mutation
passes, at 200 it fails, four runs out of four.

And I wrote the margin into the file instead of declaring victory, because the four mutated medians
were 6.6, 16, 18.7 and 273.7 ms. All red against the 5 ms budget — but that 6.6 clears it by only
1.3x, so a fast enough machine could still let that regression slip through. The honest summary is
*"this now catches the bug, and here is how much room it has"*, not *"fixed"*. The statistic that
would separate them cleanly is the loop's **unavailable fraction** over the window rather than a
median, and switching to it changes what those criteria assert — so it is written down with an owner
and a trigger, and left for whoever next touches those adapters.

### What to take from it

Three things, in order of how much they will cost you elsewhere.

**A green test is evidence about the test, not only about the code.** This project already knew that
in the abstract — there is a whole section in the story above about a test that could no longer fail.
This is the same lesson arriving through a different door: not a test whose assertion had been
re-pointed at something trivially true, but one whose *instrument* was pointed at the wrong window
from the day it was written.

**Wall-clock was screaming and nobody was listening.** 3 seconds versus 27. The information was on
screen for every one of those runs. When a run's duration changes by 9x and its assertions do not
move at all, the assertions are measuring something other than what changed.

**Performance assertions need mutation-testing more than logic assertions do, not less.** A wrong
logic test usually fails loudly on something. A wrong performance test passes serenely forever,
because "fast enough" is the default state of almost any measurement you can accidentally take. The
only way to know a latency assertion works is to make the system slow on purpose and watch it go red.

## The rehearsal, or: the number that could not be faked

The purge ran for real today, on the dev box, against real data. Here is what that was like, because
the *shape* of it is the transferable part.

**Two backups, not one.** A `pg_dump` and a tarball of the uploads volume, because restoring either
one alone is not a rollback — rows without files is a broken app with a green restore, files without
rows resurrects exactly what you deliberately deleted. The tarball held 827 files, which matched the
volume's own count, so I knew the snapshot was complete rather than partial. That check took three
seconds and would have been the difference between a backup and a belief.

**Then the dry run, and the first surprise.** 11 overdue sessions, 74 file keys. The runbook's next
step says `make purge limit=50` and *"confirm the backlog fell by exactly 50."*

With 11 sessions, `limit=50` takes all of them. The step would have "passed" — it would have run, it
would have deleted things, it would have exited 0 — and the safeguard it exists to be, a small
reversible-in-scope bite you verify before committing to the rest, would simply not have happened.
The command was written for a backlog nobody had measured yet.

So the step is now `limit=N where N is smaller than the backlog you just read`, and the reason is in
the runbook next to it. **A runbook step with a hardcoded number is a guess about the future** — the
number should come from the step before it.

**The bite: `limit=5`.** Before running it I picked the oldest session and wrote down everything I'd
need to check afterwards — its id, its base CV's id, and the storage key derived from that id by
hand. That last one matters more than it looks: the key isn't stored anywhere, it's *computed* from
the row. After the purge the row is gone, and with it your ability to know which file to go looking
for. **Capture the evidence before you destroy the thing that generates it.**

Then four independent confirmations, which is three more than the step asks for:

- the report: 5 deleted, 45 keys removed, 0 failures
- the backlog: 11 → 6, exactly −5, read from `/health/ready`
- the spot-checked session: zero rows in all four tables *and* the session row, and its file gone
- the volume's own file count: 827 → 782, which is exactly 45

The fourth one is my favourite because it costs one `find` and it is the only check that doesn't
trust the application at all. The report is the job's opinion of itself. The filesystem isn't.

**The full run, then the sweep.** 6 more sessions, 29 more keys. 45 + 29 = 74 — the number the dry
run predicted, closing exactly. Backlog 0. Then the orphan sweep took the 753 files that had been
accumulating since slice 1.1, and the volume went to zero.

And the arithmetic closed from both ends at every step: 827 on the volume, 74 referenced, 753
orphans; purge removes the 74, leaving 753; sweep reclaims 753, leaving 0. The `referenced` count
went 74 → 0 *because* the purge had just deleted the rows those keys belonged to — the two jobs'
halves confirming each other rather than two numbers that happen to match.

### The thing this slice was actually about

The dev database is now empty of guest data. For a moment that looked alarming, so I checked it
rather than reassuring myself: the pre-purge dump holds exactly 11 guest sessions, and all 11 were
expired. There was nothing unexpired for the purge to have spared. Empty is the correct answer.

**Verify the scary-looking outcome against the backup you took ten minutes ago, instead of
reasoning about whether it should be scary.** The whole reason to take the backup first is so that
this question has an answer.

### Flipping it on, and the command that would have lied to me

`GUEST_PURGE_ENABLED=true` went into `.env`, and then I nearly reached for `docker compose restart
beat`.

That would not have worked, and — this is the bad part — it would not have *looked* like it hadn't
worked. `env_file:` is read when a container is **created**, not when it starts. A restart keeps the
old environment. You'd flip the flag, restart, see beat come up clean, and have a schedule that is
still off. `up -d` recreates, and recreating is the point.

And `api` belongs in that list next to `beat`, which is less obvious: the API is what serves
`scheduled` on `/health/ready`, and the status panel repeats it to users. Recreate only `beat` and
the job runs while the UI tells everyone it doesn't — the exact dishonesty the panel was added to
prevent, achieved by being too careful about which container to touch.

Then a tick, end to end: I published the same message beat publishes — same task name, same options
read out of the beat entry itself rather than retyped — and the worker took it in 47 ms.
`examined=0`. Nothing to delete, because the backlog was 0.

And `/health/ready` moved anyway: `last_run` set, `last_outcome: "ok"`, **`stale: false`**.

**A run that deletes nothing is otherwise indistinguishable from a run that never happened.** That
sentence is the whole slice, and this is the first time the system said it out loud.

### The last bug, found by the fix

Except `stale` had been `true` a minute before that, with `last_run: null`, on a system that had
successfully purged fifteen minutes earlier. Nothing had failed. So where did the heartbeat go?

**I committed.** The pre-commit hook runs `make check`, `make check` runs the test suite, and the
suite's `clear_redis` fixture calls `flushdb()`.

Against the dev Redis. The `settings` fixture overrides `database_url` and `upload_dir` — and not
`redis_url`. There is no test Redis. The fixture's own docstring opens with *"Flush the test
Redis"*, and that thing does not exist.

This is a trap this project had already met one store over: `get_settings()` under `APP_ENV=test`
still hands back the *dev* `database_url`, and a cleanup script once emptied the dev database through
exactly that hole. Same shape, different datastore, and the existing warning in `CLAUDE.md` is about
`flushdb()` being global between *two concurrent test runs* — true, and one scope too narrow. It is
also global against the running application.

The consequence lands precisely where it hurts most. The purge's alarm is `stale`, and `stale` is
computed as "scheduled, and no heartbeat recently". Wipe the heartbeat and you get `stale: true` on a
perfectly healthy system — **AC-33's rule working exactly as designed, on a false premise.** Now that
the schedule is on, every commit fires the alarm.

It's dev-only; nobody runs pytest against production. But the lesson generalises past this repo:

**Test isolation is a property you have to check store by store.** Postgres was isolated, the
filesystem was isolated, and Redis looked isolated because the fixture said so in a docstring nobody
had reason to doubt. The isolation was three-quarters done, and the missing quarter was invisible
until a job that writes to Redis had to survive a commit.

The fix is a test-only `redis_url` beside the `test_database_url` that already exists. Not a narrower
flush — that would bring back the leftover-lock hazard `clear_redis` was written to kill, where a
stale lock makes the job skip, log "skipped", and exit 0, so a test asserting a successful run passes
against a run that never happened.

Which, you'll notice, is the same failure as the heartbeat one: **something that did not run,
looking exactly like something that did.** Third time in this slice. That's not a coincidence, it's
the subject.

### Fixing it, and the difference between a fix and a guard

Writing `TEST_REDIS_URL=redis://…/3` into `.env` would have made the symptom go away in about forty
seconds. I didn't do that, and the reason is the whole point of the exercise.

The bug was never "the test Redis URL was missing." The bug was that **nothing anywhere checked
which Redis the suite was about to flush.** A correct URL fixes today's instance and leaves
tomorrow's typo — someone writes `/0` instead of `/3` — exactly as silent and exactly as
destructive. So the shipped change is a boot guard: `Settings` refuses to start if the test Redis
resolves to the same store as the cache, the broker or the result backend. The derived default is
just a convenience sitting on top of it.

Two details in that guard are worth more than the guard:

**It compares `(host, port, database)`, not URL strings.** `redis://redis:6379/0` and
`redis://:secret@redis:6379/0` are the same database. A string comparison calls them different and
waves through precisely the case you built the guard for — a guard that is wrong in exactly the
situation it exists for is worse than none, because now you also trust it. I wrote a test for that
specific wrong implementation, then wrote the wrong implementation on purpose to watch the test go
red.

**Its error message names the setting and the database number and never a URL.** All four of those
URLs carry the Redis password. This codebase already learned that lesson the expensive way — there's
a class called `MisconfiguredSettings` whose entire docstring is about why raising a `ValueError`
inside a pydantic validator prints your secrets into the crash log. A new guard that compares four
secret-bearing strings is precisely where you'd forget.

And the proof it works isn't a green suite. It's a sentinel key and the real purge heartbeat planted
in the live Redis, a full `make test`, and both still sitting there afterwards. Three runs running
now. **The suite passing was never the thing in question — the suite passed the whole time it was
destroying things.**

## What is not done, and why that matters

The purge is built, tested, rehearsed and **on**. That last word was only earned today, and the order
it was earned in is the point.

`GUEST_PURGE_ENABLED` shipped `false` — because a purge is an irreversible `DELETE` across two
systems with **no rollback**, and the first automated run should not also be the first run. The
rehearsal was a human sequence: dump the database *and* snapshot the volume, dry run, a bite smaller
than the backlog, confirm it fell by exactly that, full run, check the orphans. Only then the flag.

The guard against that flag quietly rotting was never a ticket. It was that the status panel said,
on every page, in plain words: *"Scheduled guest purge is off — guest data is deleted only when
someone runs it by hand."* For six days this slice made the 24-hour promise *keepable* rather than
kept, and the UI was honest about which. Today it says `scheduled: true`, and that is honest too.

**Nothing in the code changed between those two states.** The difference was a backup, a dry run, a
number read rather than assumed, and a small deletion verified four ways before a large one. That
distinction is the whole slice, really. The code was the easy part.

And then, an hour later, beat fired it itself.

`17:04:53` — exactly 3600 seconds after beat started at `16:04:53`. Worker took it in 35ms,
`examined=0`, nothing to do. `last_run` moved with no help from anybody.

That was the last thing in the slice I'd been careful not to round up to "done". Everything else on
the path was proven — the entry was in the live schedule, the worker had consumed a byte-identical
message, the broker's bindings were clean — and what remained was one timer's arithmetic, which is
about as trivial as a thing can get. I wrote it down as unproven anyway, because *"the only untested
part is the trivial part"* is how roughly every bug in this file introduced itself.

It worked. That's usually how it goes, and it isn't an argument against having checked.

Worth noticing what the log line alone says about that tick: exactly what a run that deleted eleven
sessions would say. Same sentence, same level. **It is the heartbeat moving — not the line appearing
— that tells you the schedule fired.** Which is the thing this whole slice has been about from the
first commit, arriving one last time, from the one direction it hadn't yet come from.

## Getting a real box ready, or: the gate goes in before the key

Six slices were built against a deploy pipeline that had never met a server. On 2026-09-22 it got
one, serving `cv.samolit.com`, and the interesting part of that evening was
almost entirely about **order**.

**The lock went on before the key was cut.** The `production` environment had its required reviewer
and its protected-branch rule *before* a single secret existed. Do it the other way round and there
is a window — invisible, nothing in any log marks it — in which a merge to `main` ships to a real box
with nobody watching. The four secrets then went onto the **environment**, not the repository. A
repository secret is readable by any job in any workflow; an environment secret is handed over only
to a job that has already been approved. Same four values, very different blast radius. It is the
difference between leaving the car key on the kitchen table and leaving it in the safe.

**The domain was hard-coded in five places**, and the owner found three of them. The other two were
in the documentation — a runbook and the deploy skill — which is exactly where a stale value does the
most damage, because documentation is the thing you trust at 11 p.m. `grep` for the old value after
every rename, *including* the prose.

**The docs described a deploy the script didn't do.** `docs/cicd.md` promised a database dump before
every migration and a check of the worker's queues after every release. The script did neither. Both
promises were true *as intentions*, and intentions don't run. The dump now happens inside the script,
before anything changes — and the datastores are started first, because on the very first deploy
nothing is running yet, and "dump the database" against a stopped Postgres is an error on exactly
the day you're least ready to debug one.

**The check that would have lied.** The new queue check greps `celery inspect active_queues` for
`'name': 'celery'`. It found all three queues on the first try, which is the moment to be suspicious
rather than pleased. Reading the real output: every queue entry also contains its *exchange*, and the
exchange is named… `celery`. So the default queue would have been reported present even with it
gone. The fix is to anchor on the start of the entry (`* {'name': 'celery'`), and the proof is a
deliberate negative — delete that queue's line from real output and watch the check say MISSING.
**A check you have only ever seen pass is a check you have not tested.** That's the same sentence as
every mutation test in this file, arriving through a shell script instead of pytest.

**Checked over SSH, not taken on trust.** "`.env` is ready" was verified by logging in with the
deploy key itself and asking: login shell bash (the script uses `<<<` and `pipefail`), in the docker
group, `.env` mode 600, four required values non-empty, zero `change-me` left, the purge still off.
Without printing a single secret — `grep -c` counts, it doesn't show.

**Passwords are hex, on purpose.** They end up inside `postgresql://user:PASSWORD@host` URLs, and a
base64 password eventually contains a `/` or a `+` that the URL parser reads as structure. And the
database password is effectively permanent: Postgres writes it into the volume on first start, and
changing `.env` afterwards changes only what the app *tries*.

One thing was still owed, and it was the bigger half: **nothing had been released yet.** Everything
above made the first deploy possible and observable. The first deploy is what proves it.

### The first release, and the run that failed on purpose (well, nearly)

It happened the same evening. Two PRs were merged within seconds of each other — #9 (a docs change
marking 1.6 shipped) and #10 (the deploy wiring) — and each merge to `main` started its own deploy
run. **#10's went green** in 49 seconds: images pulled, every migration applied from an empty
database to head, the worker and beat started *after* the migration on the new image, the smoke check
read `ready: true` with one worker. `cv.samolit.com` answers.

**#9's went red**, at the step that copies config to the server. The reason is one sentence in
`CLAUDE.md` that had so far been theory: *a run uses the workflow file from its own commit.* #9 had
been branched before the deploy wiring existed, so its run carried the **old** workflow, pointed at
the **old** target directory on the box — and failed to create it. It never reached the release step,
so it changed nothing. Harmless this time, because the newer run landed right after it. It would not
have been harmless the other way round: an old run finishing *last* would deploy with the old script.
Think of it like two couriers leaving the depot with different editions of the delivery instructions
— whoever arrives last decides what the house looks like.

**One quiet trap in reading the log:** the dump and the queue check print nothing when they pass.
The evidence that they ran is the script's `set -euo pipefail` plus a green step — any failure would
have stopped it. A check that is silent on success is fine; just know that "I didn't see it in the
log" is not evidence either way.

**What's still owed:** the guest purge is deployed but switched **off** in production. Dev's
rehearsal does not count for a different database — the box gets its own: backups, dry run, a small
`limit=` bite, full run, orphan sweep, *then* the flag, then `docker compose up -d api worker beat`
(not `restart`, which never re-reads `.env`).

### The docs commit the test suite refused

Writing down the release, the commit itself was blocked: the pre-commit hook ran the suite and **428
tests errored** on a change to two Markdown files. A docs change cannot break code, so the question
was never "what did I break" but "what state is this machine in".

The answer was a PostgreSQL detail most people never meet. **Dropping a column doesn't give its slot
back.** Postgres marks the column dead and leaves it in place, like a hotel that retires room numbers
instead of reassigning them — and every table gets 1600 room numbers, ever. Our migration tests go
up, down, and up again, dropping and re-adding `tailoring_run`'s columns each time, against a test
database that is never recreated. Every commit (the hook runs the suite) quietly retired about ten
more numbers. On 2026-09-23 the table had **16 live columns and 1580 dead ones**; the next `ALTER
TABLE … ADD COLUMN` hit the ceiling, the migration fixture stopped three revisions short, and
everything downstream of the missing tables fell over.

CI never saw it, because CI's database is born fresh on every run. That is the lesson worth keeping:
**a test environment that persists between runs is accumulating state whether or not you meant it
to** — and "passes in CI, fails locally, the diff is a README" is the fingerprint. Resetting the test
schema fixed it in one statement; the durable fix (PR #12) makes the suite do that itself at the
start of every session — behind a check that the database's name ends in `_test`, because the one
statement it runs is `DROP SCHEMA … CASCADE`. The proof was a number, not a green run: dead columns
grew by 5 per run before, and read 5 after each of three runs since.


# Slice 2.1 — identity, or: the first thing that keeps a secret

Every slice so far has been about a stranger's CV: taking it in, rewriting it, rendering it,
deleting it. Slice 2.1 is the first one where the product holds something that is **not** the
user's content but the user's *key* — a password — and the first time anybody here is somebody
rather than an anonymous cookie.

It ships as `feature/identity-register-and-login`: **58 commits, 1818 backend and 647 frontend
tests**, two new ADRs (0020 and 0021), an amended one (0008), one migration with three tables, and a
React surface of `/login`, `/register`, `/account` and a little status block in the header. It is
**not merged**. Since 2026-09-22 a merge to `main` is a real release to `cv.samolit.com`, so this one
waits for `/verify` and for the owner to press the approve button. The code is done; the release is
a decision.

## Two kinds of visitor, never weighed on one scale

The tempting model is a ladder: a guest is a weak user, a user is a strong guest, and there is one
`current_principal` somewhere that is either. This codebase refuses the ladder on purpose.

A **guest session** is a cookie that owns some work for 24 hours. A **login** is a proof that a
person typed a password. They answer different questions — "whose half-finished CV is this?" versus
"who is this?" — and mixing them is how you get the classic bug where owning a session id quietly
becomes authority over somebody's account. So: two cookies, two resolvers (`require_guest_session`,
`require_user`), two aggregates with **no shared base class**, and **no route in 2.1 depends on
both**. That last sentence is not a comment — a test walks FastAPI's dependency graph for every
route and fails if one ever does. Another test pins `guest_session.py` by its SHA-256 digest, so the
file this slice must not touch goes red the moment someone touches it.

Think of a coat check and a membership card. The coat-check ticket gets your coat back; it does not
get you into the members' lounge, and the membership card does not fetch coats. The one place the
two meet — a guest who registers and wants to keep their work — is slice 2.4's "claim", designed in
this spec and deliberately not built.

## Two hashes, for opposite reasons

Here is a thing that looks inconsistent and is the opposite. The refresh token is stored as a plain
**SHA-256** hash. The password is stored as **argon2id**, which is deliberately slow and eats 64 MiB
of memory per attempt. Both are secrets. Why would one get a fast hash and the other a slow one?

Because **entropy decides the hash, not how secret the thing feels.** The refresh token is 256 random
bits from `secrets.token_urlsafe(32)`. Nobody will ever guess one; an attacker holding the hash
cannot brute-force 2²⁵⁶ possibilities, fast hash or slow. Making it slow would just burn CPU on a
path that runs every 15 minutes in every open tab. A password is the opposite: a human chose it, it
lives in a space small enough to enumerate, and the *only* defence left once a database leaks is
making each guess expensive. SHA-256 there would be negligence.

Same codebase, opposite answers, one rule — and it's the same rule ADR-0010 wrote down for the guest
cookie back in slice 1.1. It's like the difference between a bank vault and a lottery ticket number.
The vault needs a thick door because people will try the handle. Nobody needs to lock up a
twenty-digit random number: the number *is* the lock.

## A login is a family, and the arithmetic is the whole design

ADR-0008 promised "rotating refresh tokens with reuse detection" back in Phase 0, and said nothing
about how. ADR-0020 is the how, and it turns out to be a small piece of arithmetic.

A **`Login`** is one row per sign-in on one device. It holds the hash of the *current* refresh
token, a **generation** (1 at login, +1 on every refresh), when it last rotated, and an absolute
expiry 30 days out. Every refresh swaps the current token for a fresh one and files the old hash in
an append-only table of retired hashes, tagged with its generation. Then any token that comes back
can be sorted into one of four piles:

- **The current one** → rotate: new token, generation + 1.
- **Unknown** → 401, you are not signed in.
- **Retired, and it's the immediate predecessor (`current − 1`), within 10 seconds of the rotation** →
  `RACED`: a 409 `refresh_in_progress`, and *nothing changes*. That's two tabs of the same browser
  waking up together. The honest second tab looks exactly like a thief for a few hundred
  milliseconds, and ADR-0008 had warned that getting this wrong presents as "it randomly logs me
  out" — the least debuggable bug report there is.
- **Retired, anything else** → `REUSED`: somebody is replaying an old token. The whole login is
  deleted, a warning is logged with ids and generations, and both the thief and the real user are
  signed out. The real user types a password; the thief has nothing.

Two design choices worth stealing. First, **the 10-second grace is a domain constant, not a
setting**: it's a property of what a race *is*, and this codebase does not hand out knobs that
weaken a control. Second, **revocation is `DELETE`**. There is no `revoked` flag, no `revoked_at`
column "for forensics". A row whose only job is to say "this is dead" needs its own retention policy,
its own purge, its own privacy review — and it has no reader. After a revocation, every token of that
login is simply *unknown*, which is the correct answer anyway. The product's whole premise is keeping
less; the auth model agrees with it.

And the lifetime is **absolute**. A rotation on day 29 does not buy another 30 days, or a stolen
token that keeps being used would live for ever. The cookie's `Max-Age` is the *remaining* lifetime,
measured from the use case's own instant, never from a second clock read.

## The concession: registration tells you whether an email exists

Login never tells. An unknown email and a wrong password return **byte-identical** responses — same
status, same body, same headers apart from `Date` — and, the part people forget, **the same time**.
If the server skipped the slow hash for an email it doesn't know, a stopwatch would answer the
question the body refuses to. So an unknown email is verified against a **decoy hash** computed at
start-up with the live parameters. On the production image the medians came out **0.64 %** apart
(the budget was 10 %).

Registration, though, *does* tell: a duplicate gets 409 `email_already_registered`. That isn't an
oversight, it's arithmetic again. Without an out-of-band channel (an email you can send), **every**
registration design leaks existence: either immediately, or one step later when the attacker tries
logging in with the password they just "registered". The only design that doesn't leak is "always
say *check your inbox* and send the email", which needs a sender domain, deliverability and a
verification-token table — a slice of its own (roadmap 2.5). So the residual risk is **stated**, in
ADR-0008's amendment, and bounded with a 5-per-hour-per-IP limit, rather than pretended away.

The lesson I'd keep: when a promise in an ADR turns out to be unkeepable, amend it in the open.
A security claim that isn't true is worse than a smaller one that is, because people plan around it.

## CSRF on a domain with neighbours

`cv.samolit.com` shares its registrable domain with every other `*.samolit.com` app on the same box.
To a browser, those siblings are **same-site**. That quietly defeats the usual advice — `SameSite=Lax`
stops cross-*site* requests, and a sibling isn't cross-site. An XSS on some other app on the box
would be a CSRF on us.

So the refresh cookie gets four layers, each named for the attack it stops:

- `SameSite=Strict` — stops cross-site requests entirely (it costs nothing: only our own `fetch` ever
  needs the cookie, never a top-level navigation).
- **Host-only** (no `Domain`) — a sibling never even *receives* the cookie.
- `Path=/api/auth` — the cookie rides on the five auth endpoints and nothing else.
- A **trusted-`Origin` check** on the four endpoints that touch the cookie — stops a same-site
  sibling *sending* a request, and stops login CSRF — run **before** the rate limiter, the database
  and the hasher, so a forged request costs us nothing.

Plus JSON-only bodies, which a cross-origin `<form>` cannot produce. The rejected alternative is
instructive: a classic double-submit CSRF token needs a second cookie that JavaScript can **read**,
i.e. a readable credential on the very page the whole design keeps credentials off. The `Origin`
header buys the same guarantee and exposes nothing.

## argon2, the job whose whole purpose is to be slow

This codebase has now met "synchronous CPU work inside an async route" four times: DOCX sniffing,
WeasyPrint, the orphan scanner, and now a password hash that is slow *on purpose*. The new wrinkle is
**memory**. Each argon2id hash at our parameters (`m=65536, t=3, p=4` — module constants, passed
explicitly so a library upgrade can't move them, and no setting that could weaken them) takes 64 MiB.
Put that in an unbounded thread pool and a burst of logins is a memory bomb on a small VDS.

So it runs on a **dedicated `ThreadPoolExecutor(max_workers=2)`**, created in the app's lifespan. Not
`asyncio.to_thread`, which shares the loop's default pool with CV extraction — a login burst would
starve somebody's upload. The neat part: **the pool size *is* the memory cap.** Two workers per
process, two processes: 256 MiB worst case, by construction, no monitoring required. argon2-cffi
releases the GIL, so the two hashes really do run in parallel; a burst simply waits in the queue, and
the rate limiters bound the queue.

The numbers, on the production image: one hash **51 ms**; `login` p95 **69.9 ms** (budget 300);
`refresh` p95 **7.8 ms** (50); `me` p95 **4.2 ms** (30). The tight one is memory: RSS grew **128.5
and 128.0 MiB** per worker under 8 concurrent logins, against a 160 MiB budget. That's the number to
watch — and the ADR already says what gives first if the box is tight: the executor drops to 1
before the parameters drop.

One more property of the limiters worth understanding. The codebase's rule is *fail open when the
cost is ours and bounded; fail closed when the cost is somebody else's.* An unlimited password
guesser spends somebody else's account, so the login and registration limiters **fail closed** —
Redis down means no new logins. But refresh, logout and `/me` touch no Redis at all, so a Redis
outage never logs anyone *out*. Half an outage, deliberately chosen.

## A credential is not server state

On the React side, the tempting move is to put the access token in TanStack Query, next to the user
profile. It fits there badly. Query is a *cache of server state*: it refetches, it garbage-collects,
it dedupes, it shows up in devtools. A 15-minute bearer token is none of those things — it's a
credential the client **holds** and must refresh on its own schedule.

So there is one tiny module-level **store** — a state machine (`booting`, `anonymous`, `unavailable`,
`authenticated`) plus the token — and React reads it through **`useSyncExternalStore`**, which is
exactly the hook for "a value that lives outside React and tells you when it changes". The profile
*is* server state, so it lives in Query under `['auth','me']`; the token never does, and a grep test
fails the build if `accessToken` ever appears next to `useState`, `setQueryData` or `useQuery`, or if
anything under `features/auth/` touches `localStorage` or `document.cookie`.

Two details show how much of auth is about timing. The boot refresh runs **at module scope** in
`main.tsx`, not in an effect — `<StrictMode>` runs effects twice in development, and two refreshes
from one tab would make the server's race grace answer *our own double-mount*. And the store answers
`superseded` when a slow boot refresh loses to a login that happened meanwhile, so user A's profile
can't land in the cache after user B signed in. A mutation test proved that one: remove the guard,
and the test goes red with A's profile where B's should be.

## War stories

### The median that couldn't see a blocked loop

AC-20 said: while eight logins run, `/health/live` should stay responsive — p50 under 5 ms. The
point was to prove argon2 is off the event loop. The discipline since 1.6 is to *prove the proof*:
put the regression back (run the hash inline on the loop) and watch the test go red.

It didn't. Five mutated runs, all green. The worst case roughly doubled, the run took up to twenty
times longer — and the median didn't budge. Slice 1.6 had already named why: **a median only notices
a blocked loop if the loop is blocked more than half the time.** A login is mostly I/O — two Postgres
round trips and a Redis check — with one slow CPU step, so even with the hash inlined, most samples
still land in the gaps and come back fast. It's like judging a restaurant's service by the median
wait when the kitchen closes for ten minutes every half hour: most diners never notice, and the
statistic agrees with them.

The test's author didn't quietly change the criterion; they reported it and left the decision to its
owner, who amended AC-20 to measure **the fraction of time the loop was unavailable**.

### The fraction that measured latency instead

The first version of that fraction was `sum(turnarounds) / wall_clock`, and it separated healthy
(0.54–0.56) from mutated (0.87–0.90) beautifully. Then, the same day and before review, someone did
the algebra. For a sampler that sleeps a fixed `pace` and then makes a request, wall-clock is roughly
`N × (pace + t̄)`, so the ratio is about `t̄ / (pace + t̄)` — **it measures how slow each request is,
not whether the loop is blocked.** Run the suite on a slower CI box and it creeps toward the bound
with no blocking at all. That's 1.5's lesson ("a timing test's precondition can scale with machine
speed") arriving one level up, in the statistic itself.

The shipped formula subtracts a same-run, no-load **baseline** from each sample and divides by the
sum of samples: `Σ max(0, t − baseline) / Σ t`. Slow everything down by a factor K and K cancels
top and bottom — invariant *by proof*, not by hope. It is honestly *not* invariant to changing the
pace (5 ms instead of 1 ms dropped the healthy value to 0.56), and that's written down too; the pace
is a constant nobody varies. Healthy **0.775–0.799**, mutated **0.971–0.974**, bound **0.88**. The
margin is thin, so the first CI runs are the real test.

### The test that removed the floor it was testing

Failure row I-45: "argon2 raises something unexpected → the adapter's `except Exception` floor turns
it into `PasswordHashingFailed` → 503". The first version of the test monkeypatched the adapter's
public `verify` to explode. Which means it replaced the adapter — **including the floor**. The
exception went straight past the thing the test was named after. It's like testing a smoke alarm by
unscrewing it from the ceiling and holding a lighter under the empty bracket. The fix is to inject the
fault *below* the floor, into the library call the adapter wraps, so the floor still stands between
the fault and the route.

### The cache that garbage-collected the evidence

AC-44: logging out must remove `['auth','me']` from the query cache and *keep* the guest's work
(`['base-cvs']`). The test client used `gcTime: 0`, a common test setting — and with nothing
observing the guest entry, TanStack Query collected it on the next macrotask. So the assertion about
what logout kept was really an assertion about the garbage collector. With `gcTime: Infinity`, the
test asserts both halves, and a mutation (logout calling `removeQueries()` with no key, wiping
everything) turns it red on exactly the line you'd hope.

A cousin of it lives in the login form. `isPending` updates on the *next* notify, so two clicks in the
same tick both read `false` and submit twice. `queryClient.isMutating({ mutationKey })` is updated
synchronously by `mutate()`, so that's the guard.

### The commit that ran after the response

On FastAPI 0.141, a dependency's teardown runs **after the response has been sent**. Our database
session is such a dependency, and it commits in its teardown. So for any endpoint relying on it, a
failed commit could not change the answer — the client already had its 200.

That matters most in the least obvious place: the 401 for a reused refresh token. The use case
*deletes the login* (that's the revocation) and then raises. If the handler let that exception
propagate, the session dependency would take its rollback branch — the deletion would silently
un-happen, and the thief's family would live on behind a response saying it didn't. So the handler
catches the refusal, **commits inside the handler**, and *returns* the 401 as a response. Logout
clears the cookie only after its commit succeeds. Even `/me` commits explicitly. The lesson is
bigger than FastAPI: **know when your framework runs your cleanup relative to the moment the user
hears the answer.**

### The tab character that became a slash

After login, the app sends you to `?next=…` — but only if `next` is a path on *our* site, or it's an
open redirect. The check refused `//evil.example`, `/\evil.example`, `https://…`, `javascript:`. Then
someone read the URL spec: the WHATWG parser **silently strips tab, CR and LF** from anywhere in the
input. So `/<TAB>/evil.example` passes a prefix check and then *navigates* as `//evil.example`. It was
confirmed against Node's real `new URL()` before anything was written, and `safeNext` now refuses any
control character at all, rather than listing the three we happen to know about. Same move as the
`except Exception` floor: when you can't enumerate the attacker's options, refuse the whole class.

### Smaller ones, still worth keeping

- **The name of the broken rule was hidden by our own privacy fix.** Telling "that email is taken"
  (`uq_identity_user_email`) from "that email isn't normalised" (a CHECK) needs asyncpg's
  `constraint_name` — which lives only on the driver exception our `handle_error` listener cuts out of
  the chain so it can't leak data. The listener now copies the allow-listed identifiers across, and
  repositories ask `violated_constraint(exc)`. Never parse the message: it was withheld on purpose.
- **`begin_nested()` flushes on entry — past your version check.** `save_rotation` writes its own
  `UPDATE … WHERE version = :v`. With the rotated `Login` still attached, opening the SAVEPOINT first
  flushed the ORM's *unchecked* `UPDATE`, so a race loser overwrote the winner and both got 200. The
  fix is to `expunge` the aggregate first. That's the 1.4 identity-map lesson from a new angle.
- **FastAPI 0.141 stopped flattening `app.routes`**, so a naive version of the route walker above
  would have walked nothing and passed. It descends into `original_router`.
- **The `.env.example` placeholder key is 33 bytes** — longer than the 32-byte minimum. A length check
  alone would accept it, so it's refused by name.
- **Dev refused every login from `:8080`** with 403: the root `.env` trusted the production-shaped
  origin. `docker-compose.dev.yml` now pins `PUBLIC_BASE_URL`, the same way it pins `APP_ENV`.
  Recreating the api then died on `ModuleNotFoundError: jwt` — a recreate goes back to the *image*,
  which predated the new dependency. `up -d --build`.
- **`tailorcraft-api:local` was the dev image.** Measuring "the production image" under that tag would
  have timed a `--reload` development server. T48 built `--target production` under its own tag.
  And httpx refused to send the `Secure` refresh cookie over the measurement container's plain HTTP,
  so the script re-attached it by hand.
- **Two access tokens minted in the same second are byte-identical** — no `jti`, whole-second
  timestamps. Harmless, as long as nothing ever treats "the token changed" as meaning anything.

## Also closed: the refusal that never exited

Since slice 1.3 there had been an embarrassing footgun: when the production config was wrong (no
Gemini key, say), every uvicorn worker refused at import, the supervisor respawned it, and the
container sat there **for ever**, never ready and never exiting. This slice added a fifth refusal (a
weak `JWT_SIGNING_KEY`), which was the moment to fix it properly. The production command is now
`check-settings && exec uvicorn …`: every refusal is asked once, in one process, before anything
starts. With the placeholder key the container now **exits 1 in 0.78 s**, printing the variable's
name and never its value. The production box's real key was checked over SSH for length and
not-being-the-placeholder — without ever printing it.

And a correction the slice made to its own documentation: three places said **rotating the JWT key
logs everyone out**. It doesn't, and never could have — refresh tokens are database rows, not signed
values, so a new key only retires the 15-minute access tokens and the next silent refresh mints new
ones. The real break-glass is `python -m tailorcraft.cli revoke-logins --all`, which deletes every
login. A security control you *think* you have is the most dangerous kind.

## The common thread, a ninth time

Look at the war stories together: a median that couldn't see blocking, a fraction that measured
latency, a test that removed its own subject, a cache assertion that was really about GC, a commit
that happened after the answer. **Every one was a check that passed while measuring something other
than what its name said.** None of them was found by a red test. Each was found by someone asking
"what would this look like if it were broken?" and then *making* it broken — the mutation habit this
project has been building since 1.4, now doing most of the work.

## `/verify`, or: the bug that wasn't in the slice

The slice's own code came through review nearly clean. The one CRITICAL finding was a single digit
in a config file, and it had been wrong since Phase 1.

Picture the building's front desk. Every visitor walks in the street door (Traefik), past the lobby
receptionist (our nginx), and up to the office (the api). Each one writes on the visitor's badge who
handed them over. So when the badge reaches the office it reads *"street: 203.0.113.10, lobby
desk: Traefik"*. `TRUSTED_PROXY_HOPS` tells the office how many handwritten lines to count back
from the bottom to find the real visitor. It said **1**: *"the last line is the visitor."* The last
line is the lobby desk. So every visitor in production has been, as far as the rate limiters could
tell, the same person: Traefik.

Through all of Phase 1 that was quietly wrong but survivable. The upload limit was effectively one
bucket for the whole planet, and a busy afternoon would have looked like "the site is rate-limiting
me for no reason". 2.1 made it dangerous, because its login and register limiters **fail closed**,
on purpose: when in doubt, refuse. Fail-closed on a shared bucket means **twenty bad logins by
anyone lock everyone out of login for the rest of the hour.** A security control whose failure mode
is a site-wide denial of service is the kind that turns an attacker's afternoon into your outage.

Why no test caught it: every test writes its own `X-Forwarded-For` header, so every test *is* the
visitor and the lobby desk at once. Dev has no Traefik at all. The only place the chain exists is
the box. The reviewer found it by **reading the topology and doing the arithmetic**, and a read-only
SSH afterwards confirmed the box said `1`. The fix is `2`, pinned to `1` in the dev override (where
there really is only one hop). A runbook check now proves it after every release: two source IPs
must produce two different rate-limit keys.

A footnote, because round 2 corrected round 1's own reasoning. The first draft said Traefik *must*
discard a client's forged header or the count is defeated. It needn't. Counting two from the
bottom lands on the line Traefik wrote itself, whatever a visitor scribbled above it. What actually
defeats the count is **a hop nobody counted**, such as a CDN someone adds in front of Traefik next
year. So the check looks for that instead. When your fix comes with a reason, test the reason too.

Two smaller ones from round 1, both worth keeping:

- **Logout that didn't stick.** If a silent refresh was already in flight when you clicked "Log
  out", its 200 arrived afterwards and signed the tab back in, holding a token the server had
  already revoked. The tempting fix was the state machine: "ignore `AUTHENTICATED` while anonymous."
  But that transition is legal, because it is what a real login does. The fix went in the
  **store**: a sign-out counter every refresh reads before it leaves and checks when it returns.
  The machine answers *which moves are ever legal*; the store answers *whether this particular
  answer is still about the present*.
- **A deleted user stuck in a loop.** `/me` said "no such user", the page said "couldn't load, retry?",
  and Retry asked `/me` again. Now a 401 `not_signed_in` signs the store out, but only if the store
  still holds *the token that request carried*, so a late answer about an old login can't end a
  new one.

The pattern, a tenth time: **the dangerous bug sat where the tests could not reach**, in the gap
between the test's world and the box's. The only instrument that works there is someone reading
the real system and asking what it does.

## What's next

- **The release waits on two things:** the box's `.env` changed to `TRUSTED_PROXY_HOPS=2` (by the
  owner), then the deploy approval, then the two-IP key check.
- **2.2 `intake-saved-base-cvs`**, spec approved 2026-09-25: a registered user's saved CVs, reuse by
  working copy, account deletion.
- **Owed by the owner:** Phase 1's gate. It was never recorded as met, and Phase 2 began anyway
  (OQ-7). The roadmap now says so plainly; the next line there should be evidence, or a reason.
- **Carried:** retired hashes of logins nobody returns to pile up with no sweep until 100 k rows or
  2.3 (2.2's spec re-armed it); AC-20's bound needs watching on CI; and round 2's four MINORs (in PR
  #13).

---

# Slice 2.2 — saved CVs, or: the first thing kept on purpose

A postscript to 2.1's "what's next" first: the release happened. PR #13 was merged and deployed on
2026-09-25, and a read-only look at the box the next day found `TRUSTED_PROXY_HOPS=2`, the digit
that round 1 of `/verify` had been so worried about. The fact changed; the lesson in the footguns
list stays.

Every slice until now has been, at heart, about **forgetting**. A guest uploads a CV, the product
uses it, and 24 hours later a scheduled job deletes it. Slice 1.6 built that job and wrote pages
about how scary the first `DELETE` was. Slice 2.2 flips the default. A registered user can now
**save** up to five base CVs, give them names, reuse one in the workspace with a click, delete one,
or delete the whole account. For the first time the product keeps a stranger's CV *on purpose*,
with no timer.

That sounds like a small feature: a list, a rename box, a delete button. It is actually the slice
where the question "whose is this?" stops having one answer. Everything interesting in it follows
from that.

It ships as `feature/intake-saved-base-cvs`: **2068 backend and 749 frontend tests**, one new ADR
(0022), two amended ones (0008 and 0006), one migration, and a React surface on `/account` and in
the workspace. It is **implemented, not verified**. `/verify` is next.

## A row with two possible owners, and a type that says so

Before 2.2, every base CV belonged to a guest session. One column, `guest_session_id`, one meaning.
Now a CV belongs to a guest session **or** to a user, and never both and never neither.

There are two ways to write "one of two things" down. The domain uses a **sum type**:

```python
Owner = GuestOwner | UserOwner      # two tiny frozen dataclasses
```

A value of that type is *either* a guest owner *or* a user owner. A row with two owners, or none,
cannot even be constructed. `match owner:` with `assert_never` in the fallthrough makes `mypy
--strict` complain if a third kind of owner ever appears and some function forgot to handle it.
The type system is doing the checking a comment could only hope for.

The database can't store that. A foreign key points at exactly **one** table, and we want real
foreign keys, because they're what make the purge's cascade and the account's cascade work. So in
Postgres the owner is a **product**: two nullable columns, `guest_session_id` and `user_id`, which
by themselves allow four combinations. Two of those are nonsense. A `CHECK
(num_nonnulls(guest_session_id, user_id) = 1)` rules them out.

The mismatch is translated in exactly **one** place, the aggregate's `_assign_owner` and its
`owner` property. The comment there says why two attributes hold one fact: *because a foreign key
has one target*. The CHECK isn't the model; it's the **second lock**. The model is the type. The
CHECK makes a hand-written `INSERT`, a botched migration or a future adapter bug fail loudly
instead of quietly producing a row nobody can authorize.

An analogy: a coat check. The ticket says "coat #41" or "umbrella #7", never both, never blank.
That's the sum type. The rack behind the counter has a coat hook *and* an umbrella stand on every
slot, because that's how racks are built. That's the product. The attendant's rule, "exactly one
thing per slot", is the CHECK.

The rejected alternatives are worth a line each. **A separate `saved_base_cv` table** would split
one aggregate across two tables, and every query that must see *all* CVs, above all the orphan
sweep's "is this file still referenced?", would become a `UNION` somebody eventually forgets. When
they do, the sweep deletes a registered user's file. **An `owner_kind` + `owner_id` pair** has no
foreign key at all, so integrity moves into application code, the one place it can't hold under
concurrency.

## Authorization is an equality

Here's the whole authorization rule for renaming, deleting or copying a saved CV:

```python
cv.owner == UserOwner(requester)
```

That's it. No roles, no `is_guest()`, no `can_edit(user)`. `Owner` deliberately has **no methods**,
because the one operation anyone needs is `==`. A method like `is_guest()` invites the conflation
2.1 spent a whole section refusing: "if it's a guest *or* the user…". An equality can't be written
that way. Either this row's owner *is* the requester, or the answer is 404, byte-identical to "no such
CV". It's 404 and not 403 because "that exists but isn't yours" is itself information about somebody
else.

The repository backs this up without trusting the loaded aggregate. The `UPDATE` and `DELETE`
statements carry the owner in their `WHERE` clause, and zero rows affected means "not found". The
check happens twice, once in Python and once in SQL, and the SQL one is the one a race can't slip
past.

## Reuse is a copy, because lifetimes differ

The interesting design question: a signed-in user picks a saved CV in the workspace and clicks
**Use this CV**. What happens?

The workspace is still a *guest* workspace in 2.2. Tailoring runs, postings and exports all stay
guest-owned until 2.3. So a saved CV (kept forever) somehow has to feed a guest run (dies in 24
hours). Four options were weighed, and the one chosen is a **working copy**. `BaseCv.copy_from`
builds a brand-new guest-owned CV with its own id, **its own file** and the source's extracted
text. No re-extraction, so no three-second wait.

Why not just point the guest run at the saved CV? Think of a library book versus a photocopy. If
the guest workspace *borrows* the saved CV, then the 24-hour purge, which faithfully destroys
everything a guest session touched, will one day destroy the borrowed book. File keys are derived
from the object's id (ADR-0011), so a shared reference means the purge would unlink
`FileRef.for_base_cv(source_id)`, which is **the saved CV's bytes**. A photocopy can be shredded with
the workspace and the original doesn't notice. The rule, written into ADR-0022: **an ownership graph
never crosses owners.**

There are two independent locks on this. `copy_from` refuses a copy whose file equals the source's
file, and the database has `UNIQUE` on the file key. The retention proof (AC-17) had a twist. Its
named mutation, "make the copy reuse the source's file key", turned out to be **unreachable**,
because the domain guard refuses it before any row exists. So instead of a red-then-revert cycle,
the test is a permanent **counterfactual**. It removes *both* locks for the width of one test (the
guard, by building the "copy" through plain `upload`; the unique constraint, dropped inside that
test's own rolled-back transaction) and shows that the purge's real, unedited code then destroys
the saved CV's bytes. It's always green, and what it proves is that both locks are load-bearing.

`copied_from_base_cv_id` records where a copy came from, and it has **no foreign key**, on purpose.
It's provenance, not ownership: deleting the saved CV must not cascade into, or be blocked by, a
stranger-lifetime copy. Slice 2.4's "claim" (a guest who registers keeps their work) will read it.

## The first route that reads two credentials

2.1 made a rule and a test for it: *no route depends on both the bearer token and the guest
cookie.* The copy route breaks that rule, necessarily. It reads a saved CV (needs the user) and
writes into a guest workspace (needs the guest session).

The rule was **refined, not abandoned** (ADR-0008 amendment (f)). A *transfer route* reads both,
and **each credential authorizes only its own half**: the bearer authorizes reading the source, the
guest cookie owns the destination. Nothing ever asks "is there a user *or* a guest?".

Order matters. The source is loaded and authorized **first**. Only then does the handler body call
`resolve_or_start_guest_session`. It isn't a FastAPI `Depends`, because (slice 1.1's lesson) a
sibling dependency runs even when body validation fails. As a dependency, a malformed request would
have minted a guest session and set a cookie on its way to a 422. In the body, a 401, 404 or 422
mints nothing.

That creates a testing problem. 2.1's guard was a **walker** over FastAPI's dependency graph, and a
call made inside a handler body doesn't appear in that graph. A future route could quietly read
both credentials, the walker would stay green, and the rule would be broken. So the test was
extended with an **AST scan**: it parses every `routers/*.py` file and finds any direct call to
`resolve_or_start_guest_session` or `read_guest_token`. The set of routes that read both
credentials is then pinned to exactly `{POST /api/base-cvs/copies}`. When 2.4 adds the claim, the
set grows by one, on purpose, in a diff someone reviews. Security rules are like guest lists: the
exception should have a name on it, not a gap in the fence.

## Deleting, twice, with 1.6's order and one new lock

Two new deletes: one saved CV, and a whole account. Both follow the order 1.6 chose for the purge:
**rows committed, then files.** The reason is the same. If the process dies between the two, the
survivor is an orphan *file*, which the orphan sweep can find and reclaim. The alternative would be
a *row* pointing at a missing file, which breaks the user's screen and which nothing sweeps.

"Committed" is doing real work there. The use case can't name a transaction (the hexagon forbids
it), so infrastructure wraps the repository in a `CommittingBaseCvRemoval` whose `remove` commits.
Only a commit makes "the row is gone" durable before the unlink starts.

If the unlink fails afterwards, the delete still answers **204**, with a warning line. A 500 would
be a lie in the other direction: the CV *is* gone from everything the user can reach, and a retry
would just 404.

Account erasure adds a race that "rows first" doesn't cover. Picture the sequence: erasure collects
the user's file keys → **an upload inserts a new CV** → erasure deletes the user, and the cascade
takes the new row too. That new CV's file was never collected, so it's orphaned. Worse, it's
orphaned *silently*. The fix is a row lock. Erasure starts with `SELECT … FROM identity_user … FOR
UPDATE`. A concurrent upload's `INSERT` needs a `FOR KEY SHARE` lock on that same user row to check
its foreign key, so it **waits**. When the erasure commits, the waiting insert fails its foreign key
and becomes a clean "not signed in".

That claim was proven with **two real database connections**, never a mock. Connection A takes the
lock and holds it. A concurrent task on connection B tries the upload. The test asserts B is *still
blocked* after 200 ms, which is what stops the test from silently becoming uncontended if someone
removes the lock. Then A deletes and commits, B fails with `UserNotFound`, and a third connection
confirms zero rows. It's the same "mutation habit" as ever, applied in advance: the test checks
that its own precondition, contention, actually happened.

Erasure lives in the `retention` context, beside the purge: *delete everything an owner has, rows
then files, and return what couldn't be unlinked*. The user-facing version (`DeleteOwnAccount`,
in identity) checks the password first. The operator version, `erase-account`, skips the password,
because a user who has forgotten theirs has no reset yet and that's the only way out for them. It
also has a guard no earlier CLI needed: `SELECT current_database()` must match the database the
settings name, or it refuses before reading a thing. An erasure tool pointed at the wrong database
is the one mistake worth a special check.

And 2.1's runbook line, "to delete an account, delete the `identity_user` row", became **wrong** the
moment an account owned files. The cascade would take every row and leave every file on disk,
holding the CV of someone who asked to be forgotten. The runbook now says so in bold.

## A read model, because two promises disagreed

Midway through, the spec contradicted itself. The saved-CV list response pinned a
`character_count` field ("12,403 characters"), which is the length of the extracted text. AC-52
said the list query must **never load the extracted text**: five CVs of ~15,000 characters each is a
lot of PII to drag across the wire just to count it. A list of full `BaseCv` aggregates can't
satisfy both.

This was taken to the owner rather than resolved by whoever hit it, because either "fix" would have
quietly dropped a promise. The owner's answer was a **read model**. The list returns
`SavedBaseCvSummary`, a small frozen dataclass with exactly the fields the screen needs, and the
database does the counting: `char_length(extracted_text)`. That's code points, the same as Python's
`len`, which a test proves with "café" × 60: 299 code points against 359 UTF-8 bytes, so a byte
count would fail it. A statement-capture test proves the column appears only inside
`char_length(…)`. The summary type itself has no `text` field, so AC-52 holds at the type as well as
the query. Rename, delete and copy still load the real aggregate; only the list is a "read side".

This is a small taste of an idea called CQRS. You don't need to adopt it wholesale. Sometimes a
screen just wants a different shape than the thing that enforces the rules.

## Signing out every tab at once

2.1 left a gap: sign out in one tab, and another open tab stays signed in until its token expires.
With saved CVs on screen that matters. A shared computer, a closed laptop lid, and someone else's
CVs are still listed in the second tab.

The fix is a `BroadcastChannel`, a browser API that lets tabs of the same site pass messages. After
a successful logout (or account deletion), the tab posts `{type: 'signed-out'}` on
`tailorcraft-auth`. Every other tab's store hears it, signs itself out with reason
`signed_out_elsewhere`, clears every `['auth', …]` query, and makes **no network call**, because
the server already knows. Signing *in* is never broadcast. Anything that isn't exactly that message
is ignored.

The subscription happens at **module scope** in the store, not in a component's `useEffect`. That's
this codebase's rule about effects taken seriously: this is synchronization with something outside
React, but it belongs to the store's lifetime, not to whichever component happens to be mounted.
The tests use two real `BroadcastChannel` instances standing in for two tabs.

The saved list is also keyed on the user id, `['auth', 'savedBaseCvs', userId]`. User A signs out
and user B signs in *in the same tab*, and B can never see A's list, not even for a frame, because
it's a different cache entry. Deletes are deliberately **not optimistic**: the row stays, showing
"Deleting…", until the server answers. Optimism is for things you can undo.

## War stories

### The redirect that lost a race it couldn't see

After you delete your account, the app should take you to `/` with a notice, "Your account and
saved CVs were deleted." In practice it landed on `/login?next=/account`, the screen for "your
session expired".

The page is wrapped in `RequireAuth`, which redirects to `/login` the moment the store goes
anonymous. So the code navigated to `/` *first*, then signed out. It still lost. React Router's data
router commits a navigation inside a **transition**, so even an awaited `navigate('/')` hadn't
rendered when the synchronous sign-out re-rendered the still-mounted guard. The obvious escape
hatch, `navigate('/', { flushSync: true })`, did nothing. It turns out `RouterProvider` imported
from `react-router` **ignores** that option; only the one from `react-router/dom` honours it.

A second trap sat underneath. TanStack Query skips a mutation's per-call `onSuccess` when the
component that called it has unmounted, and the guard unmounts it. So "navigate in `onSuccess`,
after the sign-out" would simply never run.

The fix went where the knowledge lives: **the guard itself**. `RequireAuth` now reads *why* the
store is anonymous, and for `account_deleted` it goes to `/` with the notice instead of `/login`.
It's like a doorman who used to turn away everyone without a badge, now told the one case where
"no badge" means "they just handed it back on purpose". The behaviour was pinned by a test that
mounts the app's real route table under `StrictMode`, deletes an account through the real form, and
was proven by mutation: remove the `account_deleted` branch and the test lands on `/login`.

### Three tests that were testing the harness

- **The cache that collected the evidence, again.** 2.1 documented that `gcTime: 0` makes TanStack
  garbage-collect an unobserved cache entry on the next tick. A picker test seeded
  `['intake', 'baseCvs']` with `setQueryData`, nothing observed it, and the assertion "the copy
  invalidated it" was really asking whether the garbage collector had run. Fixed to
  `gcTime: Infinity`, in **its own commit**, so no test was edited in the commit that made it pass.
  A trap you've written down once still catches you. Writing it down just makes it quicker to
  recognise.
- **Two requests, one database session.** Tests for "two concurrent deletes: exactly one 204, one
  404" ran through the normal test app, which hands **every request the same `AsyncSession`**. A
  session isn't safe for concurrent use, so the race produced `IllegalStateChangeError` and a 503.
  That's a failure of the harness, not of the code under test. The fix reused 2.1's
  `concurrent_app`, which gives each request its own real session against real committed rows.
- **The fake with a leftover event.** A test helper built a CV with `BaseCv.upload(...)` and handed
  it straight to the use case. But `upload` records a `BaseCvUploaded` event, and a CV loaded from
  the real repository never carries pending events (the repository releases them). So the leftover
  event leaked into the publisher, and assertions like "exactly one `BaseCvDeleted` was published"
  failed for a reason that had nothing to do with deletion. A stand-in has to behave like what it
  stands in for, including in what it *doesn't* carry.

A fourth, in the same family. Retention tests shared the session-wide upload directory, and the
orphan sweep walks its **whole** root. Files one test had aged to 60 hours were still on disk when
a later test's sweep ran, so it reclaimed four files instead of one. Each test now gets its own
`tmp_path`, and the module docstring says why, so nobody "tidies" it back.

### The spec was wrong six times, and the fix had its own commit

When the implementer went GREEN on the API, 58 of 64 red tests passed and 6 wouldn't. The
implementer didn't edit them. It stopped and reported: two tests read fixture files that didn't
exist; one set a rate limit so low that its own *setup* tripped it; two raced through the shared
session above; and one privacy test forbade the uploaded filename in any response body, while the
API contract itself pins `original_filename` as a response field.

Each was checked against the spec. Each was the test's fault. They were corrected in **their own
commit**, and then the implementation landed in a commit whose `git diff -- api/tests` is empty.
That's the whole TDD discipline in one move. A test edited in the commit that makes it pass has no
independent authority, so if a test is wrong, fixing it must be a visible, separate decision. It
happened again at the application tier (three tests, commit `8880439`). One of those asserted that a
failed copy left the file store *empty*, which would only be true if the copy deleted the saved
source's bytes. "Making it pass" would have built the exact bug ADR-0022 exists to prevent.

### A skeleton that broke fifteen files

Replacing `guest_session_id=` with `owner=GuestOwner(…)` on `BaseCv.upload` is a signature change,
and fifteen existing test files called the old signature. Those renames couldn't wait for the RED
commit (it would mix "mechanical" with "new claim") or the GREEN one (a test edited by the commit
that makes it pass). So they went into **the skeleton's commit**, by `qa`, with no assertion changed
in meaning. That's worth knowing before the next aggregate changes shape.

### The positive control that passed for the wrong reason

The privacy test plants marker strings in every field (email, label, filename, CV text), runs the
whole flow, and asserts no marker reaches a log. A test like that passes trivially if nothing is
logged at all, so it needs a **positive control**: at least one log line must name the ids you'd
expect. The first draft checked "any collected id appears in the logs", and it passed
**immediately**, against a skeleton where nothing worked. The reason: 2.1's registration already
logs `user_id`. The control was scoped down to `base_cv_id`, which only exists once the new upload
actually succeeds, and the test went properly red. An alarm you've never heard ring isn't an alarm.

### Smaller ones

- **A mutation that crashed instead of lying.** To prove the purge spares saved CVs, the test
  widened the purge's query to include rows with no guest session. It didn't delete the wrong thing;
  it crashed with `KeyError: None` before any `DELETE`, because a saved CV has no session to be
  grouped under. Red either way. A crash is the kind of failure you want if the rule is ever broken.
- **A missed criterion, caught while writing the summary.** AC-19 (a saved CV's id is refused by
  the tailoring route) had no test in the RED commit. It was added as a separate addendum rather
  than by amending a RED commit once made.
- **The plan said one thing and the code another.** The plan said the orphan sweep judges a file's
  age from the UUIDv7 in its name. The real scanner reads `st_mtime`, deliberately and documented.
  The tests follow the code, and the plan's sentence is flagged for correction, not silently
  tested around.
- **The downgrade refuses.** The migration's downgrade would have to make `guest_session_id` `NOT
  NULL` again, which is impossible while a user-owned row exists without deleting someone's saved
  CV. So it raises a sentence and does nothing. A rollback that destroys user data isn't a rollback.

## The number that came back over budget

The measurement task timed everything against the spec's budgets on the dev stack. Most results
were comfortable: the list at the cap p95 **6.8 ms** (budget 100), a delete **9.0 ms** (150),
account deletion **66 ms** (400, mostly argon2). A purge of 100 guest sessions *beside* 100 users
with 500 saved CVs, on the production image in an isolated stack, took **0.59 s** (10 s), and the
orphan sweep that followed reclaimed **0 of the 500 saved files**, which is the number that
matters.

One wasn't. **Copying a 10 MB saved CV into the workspace: p95 1.57 s against a 1.0 s budget.**
All twenty samples sat between 1.50 and 1.58 s, so this was systematic, not noise. The first
explanation offered was the disk: the copy reads the whole file and fsyncs the whole copy. It was a
reasonable story, and it was wrong. Measured alone, writing, fsyncing and reading 10 MB on that
volume took about **20 ms**. The other 1.5 seconds were somewhere else.

A stage-by-stage profile found them. The test file was 10 MB of *text*, so its extracted text was
10 million characters, and `ExtractedText` re-validates itself every time a row is loaded. Part of
that validation counted non-whitespace characters with a Python generator, one character at a time:
about 0.4 s for 10 M characters. Worse, it ran **three times per copy**, because the repository
loaded rows with `select()`, and SQLAlchemy runs every column's `TypeDecorator` while building the
result row, *before* it notices the object is already in the identity map and throws the fresh value
away. And all of it ran **on the event loop**, so every copy froze every other user for over a
second. It wasn't only the copy either: every route that loads a full CV paid it, including 1.1's.
Nothing capped extracted text, and a 171 KB DOCX happily expanded to 39.5 million characters.

Three fixes, the last one the owner's call:
- **Count in C.** After `" ".join(text.split())` the only whitespace left is single spaces, so the
  count is `len(normalized) - normalized.count(" ")`. "Exact" was checked, not assumed: all
  1,114,112 Unicode code points agree that `isspace()` and `split()` mean the same whitespace.
  406 ms became 3.7 ms.
- **Load through the identity map.** `session.get` returns the object the session already holds.
  Two surprises came with it. A bare cache hit never asks the database whether the row still
  exists, which broke the concurrent-delete test S-33 (it answered 410 "file gone" instead of 404
  "CV gone"), so a cheap id-only `SELECT` confirms existence. And the identity map holds only *weak*
  references, so the router's authorizing load was garbage-collected before the use case asked for
  the same row. The repository now keeps what it hands out for the length of one request.
- **Cap the text.** Extraction refuses anything over **250,000 characters** (ten times what
  tailoring accepts) with a new `text_too_long` reason. It stops counting page by page or paragraph
  by paragraph, so the 39-million-character DOCX is refused early instead of being built first.

Re-measured on a realistic 10 MB file (a PDF whose bulk is an embedded image): **47 ms**. The worst
case the cap now allows copies in 21 ms, and a guest list of five maximal CVs loads in 28 ms. The
lesson is older than this project: **a slow file operation is not evidence about the disk until
you've timed the disk on its own.** The first explanation fit every symptom, and it was still wrong.

The measuring had its own lesson. Every request from the host reached the containers from the
**same** address, because Docker's port proxy rewrites the source. Binding different loopback
addresses changed nothing, so the IP-keyed rate limiters on register and login capped the setup
after a handful of accounts. Setup went through a separate, rate-limit-relaxed container sharing
the same database, while the *timed* calls always went through the real stack. Measuring a system
honestly sometimes means building scaffolding around its own defences without taking them down.

## The common thread, an eleventh time

Look at this slice's traps together: a guard that couldn't see a call in a body, a session shared
by two "concurrent" requests, a fake carrying an event the real thing never would, a cache
collected before the assertion looked, a positive control satisfied by someone else's log line.
**Each time, the thing checked was a stand-in, and the stand-in differed from the real thing in
exactly the way that mattered.** The AST scan, `concurrent_app`, `release_events()`,
`gcTime: Infinity` and the scoped control all fix the same thing: they make the stand-in more like
the real system at the one point the test depends on.

And the design's own thread: **when two things have different lifetimes, don't let them share.** A
saved CV and a guest workspace, a login and the tab that holds its token, a row and its file. Each
got a copy, a broadcast or an order, never a shared reference.

## `/verify`, or: the scaffolding nobody took down

The review found no bug in the code. It found two tests that could pass without testing anything,
and both got that way for the same honest reason.

Think of a bridge under construction. While the deck is going in, it rests on temporary props, and
the props are there because the real supports don't exist yet. Nobody calls that a mistake. The
mistake is a finished bridge that still has its props in, because then a load test can't tell you
whether the real supports hold. The props carry the weight.

The AC-49 privacy test was built before the routes existed, and red-first says it had to fail on an
assertion rather than crash. So each step was written as a prop: *run the copy only if the upload
worked; check the prompt only if the LLM was ever called.* That was right for the RED commit. Then
GREEN landed and nobody took the props out. Picture a future change that makes the copy answer 409.
The copy, the tailoring run, both deletions and the one assertion that matters most (*the prompt
never gains an email or an account id*) would all quietly skip, and the test would stay green on
exactly the day it was needed. The fix was a one-line habit: **once GREEN lands, tighten every
soft step into a hard assertion**, and assert how many times the fake was called before reading
what it received. It was proved the usual way: force the copy to 409, watch the test go red,
restore the file byte for byte.

The second MAJOR was the older kind, the one 1.6 met four times: rows of the failure contract with
no test at all. The most important was S-45. When an account is erased and some files refuse to
unlink, the route still answers 204, and the one thing telling an operator that orphans were left
behind is a pair of log lines. Nothing checked those lines were written. Now a test injects the
fault **below** the file store's floor (a real `Path.unlink` failing for one exact path), and
checks the counts, the per-file line and the translated error type, over HTTP and from the CLI.

One more was smaller but worth remembering. "The row is committed before the file is unlinked" was
checked by reading the row back through the request's **own** database session. Inside your own
transaction an uncommitted `DELETE` is already invisible, so the check could never tell "committed"
from "about to be". It's like asking the person who just shredded a document whether it's gone from
the archive. They'll say yes whether or not the archive was told. The test now asks a separate
connection, and it goes red the moment the commit is removed.

Then the manual pass, on the real dev stack with real Gemini. It covered register, two saved CVs,
a rename to `Backend <b>roles</b>` (shown as literal angle brackets, as it should be), the picker,
a working copy, tailoring, a PDF export, deleting the saved source (the working copy still
tailored), signing out in one tab while a second tab dropped its list with **zero** network calls,
a wrong password (403, no refresh), and finally account deletion. Every row and file the account
owned was gone. Everything the browser's workspace owned was untouched. A grep over all 344 log
lines from the walk found no email, CV text, label, filename or password.

The walk produced one scare, and it's a good one to know about. The tailoring page sat on "Waiting
for a worker…" for a minute after the server had finished. The cause wasn't the worker but the
browser: the automation window was hidden, and TanStack Query pauses polling in a hidden tab on
purpose. **When a UI looks stuck, ask the server before you blame the UI**, and ask the UI whether
it's even looking.

The lesson that transfers: **temporary scaffolding in a test needs a removal date, and the date is
the commit that makes it unnecessary.** Red-first creates the scaffolding on purpose; nothing in
the cycle removes it unless someone does.

## What's next

- **The PR and the release.** Every merge to `main` is one, behind the owner's approval.
- **Carried, each small:**
  - The saved list waits forever if `/me` fails (react-dev).
  - The copy route has no per-user rate limit, so only the IP scope bounds its disk writes.
  - `TEXT_TOO_LONG` is unreadable by the old code during the two-version deploy window.
  - Three test precisions: the pinning claim in the construction-count test, the AST walk only
    following helpers within one file, and the privacy test's saved file surviving the sweep by
    age.
  - ADR-0011 §4's age-from-the-key sentence.
  - A register form that a boot-time remount can wipe (2.3's to look at).
- **Re-armed, with a number:** production's retired-refresh-hash table held **0 rows** on
  2026-09-26. The sweep waits for 100 k rows or 2.3.
- **Still owed by the owner:** Phase 1's gate (OQ-7).

---

# Slice 2.3 — history, or: the workspace that follows you home

First, a postscript to 2.2's "what's next": it shipped. It was verified on 2026-09-26, merged as
PR #14 (`4c18557`) and released. A read-only look at the box four days later found the api, the
worker and beat all running that exact commit.

Until now, a signed-in user was a guest who happened to have a locker. Their saved CVs survived,
but everything they *did* with one — the job posting, the tailoring run, the two documents they
edited for an hour, the PDF — lived in the guest workspace and died 24 hours later, like everyone
else's. Slice 2.3 changes that. Signed in, **your tailoring is yours**. There's a History page
listing every run, newest first. You can re-open any of them, edit, re-export, or delete an entry.
And delete your account, and all of it goes.

It ships as `feature/tailoring-application-history`: **2689 backend and 839 frontend tests**, two
new ADRs (0023 and 0024), four amended ones (0006, 0014, 0016, 0022), one migration, twelve new
routes, and a React surface that turned out to be the most interesting design in the slice. It is
**implemented, not verified**. `/verify` is next.

## Born with its final owner

2.2 left an awkward seam. A signed-in user reused a saved CV by making a **copy** into the guest
workspace, because the guest workspace was the only one there was. 2.3 had to decide where a
signed-in user's work lives now, and there were two broad shapes.

One: keep working as a guest, then **move** the work into the account afterwards (a "save to
history" button, or a background transfer). That means every run starts life owned by one party
and ends it owned by another, and every row in between has to be re-pointed, with its files, in the
right order, without the purge catching it half-moved. That's a removal van with the doors open.

Two: **the workspace follows the credential.** Signed in, the posting, the run and its exports are
created *user-owned* from their first `INSERT`, and the run points straight at the saved CV. No
copy, no move, nothing re-pointed. This is what ADR-0023 chose, and the payoff is that 2.2's big
rule, *an ownership graph never crosses owners*, holds without any machinery at all. A user's run
references a user's CV, which references a user. Everything in the chain has the same owner and
the same lifetime. The one thing that crosses owners in the codebase is still 2.2's copy route, and
the frontend no longer even calls it. Slice 2.4 decides whether it gets a new caller or goes.

The database side is 2.2's owner shape, applied to three more tables: two nullable owner columns
and a `CHECK (num_nonnulls(guest_session_id, user_id) = 1)` on the posting, the run and the export
job. An export job's owner is always its run's, stamped when the job is created, so a PDF can never
belong to someone other than the document it was rendered from.

## Twelve routes, one body each

The account needed its own doors: twelve routes under `/api/me/` that answer to the login token
alone (post a job description, start a run, list history, re-open, edit, delete, export, download
and so on). Every one of them has a guest twin that already worked.

The tempting shortcut is to copy each guest handler and change the credential line. Two copies of
the same logic is a promise that one day they'll differ, and the one that's wrong will be the one
nobody is looking at. So before any account route existed, a refactor moved each guest handler's
body into a shared module (`_tailoring_handlers.py` and friends). It takes an already-resolved
**requester**, the rate-limit principal, and the URL prefix for `Location` headers. The guest route
became "resolve the cookie, call the body". The account route is "resolve the token, call the
same body". The proof that the refactor changed nothing was that **all 2490 existing backend tests
passed with no test file touched.**

One small line in every account response says a lot about the privacy posture:
`Cache-Control: no-store`. A run holds a CV. A shared computer's browser cache is not where it
should end up.

## One hook set, two workspaces

The frontend had the same problem in a sharper form. Every hook that talked to the server —
fetch a run, autosave an edit, poll an export, list postings — had the guest's paths and the
guest's credential baked in. The account workspace needs the same hooks with different addresses,
a different credential and a separate cache.

The obvious way is an `if` in every hook: *is someone signed in? then `/api/me/…` with the bearer,
else `/api/…` with the cookie.* That's the conflation 2.1 spent a whole section refusing. It asks
"who is the user?" everywhere, and it gives the wrong answer on the one page where the answer is
subtle. A signed-in person viewing a guest run in an old tab is still looking at a guest run.

So the frontend got its own **port**, the same idea as the backend's hexagon, one size smaller.
`features/scope/` defines a `WorkspaceScope` that is either `guest` or `account(userId)`, and a
pure function, `scopeMap(scope)`, that returns everything a hook needs *together*: the paths, the
credential, and the root of the cache keys. The **route** decides the scope (the History pages
wrap themselves in an account scope), and every hook just asks `useScopeMap()`. No hook knows who
is signed in. Paths and credential come as one bundle, so a caller can't pick the account path and
the guest credential by mistake.

Think of a hotel keycard. The door lock doesn't know who you are. It knows which rooms the card in
front of it opens. Swap the card and the same door hardware serves a different guest. The hooks
are the door hardware; the scope is the card.

The proof, again, was an unedited suite. Threading the scope through every hook changed **zero**
existing tests: **749 of 749** guest Vitest tests passed as they were, because with no scope
provider the default is the guest map, and a guest's cache key is byte-for-byte what it was
before. And account keys live under `['auth', 'account', userId]`, *inside* 2.1's `['auth']`
prefix, so the sign-out that already clears `['auth']` drops a user's whole history from memory
without learning anything new.

## Pages with a bookmark, not a page number

History is a list that grows forever, so it's paged: twenty at a time, and a **Load more** button.
The textbook way to page is `OFFSET`: "skip the first 380 rows, give me 20". It's wrong here, in
two ways.

It's **slow in the wrong place**. To skip 380 rows the database has to find them first and throw
them away, so page 20 costs more than page 1, and page 200 costs more again.

It's also **wrong under change**, which matters more. You're on page 2 and a run finishes in
another tab: every row shifts down by one, and "skip 20" now shows you one row you've already seen.
Delete an entry instead, and every row shifts up, and one you never saw falls through the gap.

**Keyset pagination** fixes both. Instead of "skip N", the cursor says *"continue after this exact
row"*: the `(requested_at, id)` of the last entry you were shown. The next page is "rows strictly
older than that, newest first, twenty of them", which is a walk along an index starting from a
known spot. It's a bookmark instead of a page number. Tearing out chapter three doesn't move your
bookmark. The `id` in the pair matters: two runs requested in the same second would otherwise have
the same position, and a page boundary between them could repeat one or skip one. The id breaks
the tie.

The numbers are the argument. With 500 runs of maximum-length documents, the first page took
**6.3 ms** at p95 and the *twentieth* took **6.0 ms**. Depth costs nothing. `EXPLAIN` shows an
index scan on `ix_tailoring_run_user_id_requested_at` for both, and no scan of the table.

The cursor handed to the browser is just `base64url("<epoch>.<uuid>")`, **unsigned**, on purpose.
The query takes only the signed-in user's id as its owner, so a forged cursor can only move you
around your own history. There's nothing to protect by signing it.

The query also taught a lesson about **where a read model lives** (ADR-0024). Each history row
needs the run's status, the posting's title and the saved CV's label: three tables from three
contexts. A repository is the persistence of *one* aggregate, so it's the wrong home. Instead
there's a **query port** in the domain (`TailoringHistoryQuery`), and one hand-written SQL
statement behind it that names every column, computes a 140-character posting preview *in SQL*,
and never selects a document body. A page of twenty titles doesn't drag megabytes of CVs through
Python to show them.

## A reference to something that might be gone

2.2 let you delete a saved CV. 2.3 has runs that point at saved CVs. What happens to history when
you delete the CV a run was made from?

The owner's answer (OQ-2): **history stays.** The run you made in March is still yours after you
tidy up your CVs in June. So `tailoring_run.base_cv_id` became a **dangling reference**: it keeps
the old id and has no foreign key, so deleting the CV neither cascades into history nor is blocked
by it. The history query LEFT JOINs the CV, and when nothing comes back the row reads **"CV
deleted"**. That state is **derived at read time**, never stored. A stored "deleted" flag is a
second copy of a fact, and a second copy can disagree with the first. A join that finds nothing
can't.

The join has one subtlety worth the sentence. The owner is part of the **join condition**, not
just the `WHERE`, so a CV only lends its label to a run owned by the same person. Without that, a
dangling id could, in principle, borrow someone else's CV name.

There's a timing edge too. You click **Tailor**, the run is queued, and in the next second you
delete the CV in another tab. The worker picks the run up and finds no CV. That's now a tenth
failure reason, **`base_cv_deleted`**, recorded **before the paid Gemini call**, so the accident
costs nothing. It isn't retryable, because trying again would fail the same way, and the UI
shows no **Try again** button.

## `RETURNING`: what I deleted *is* what I must clean up

Deleting a history entry follows the order 1.6 and 2.2 already use: rows first, committed, then
files. The new part is how the adapter knows *which* files.

The naive version is two steps: `SELECT` the export files belonging to this run, then `DELETE` the
rows. Between those two statements the world can change. An export finishes rendering and gets a
file, or a second delete races the first. Now "the files I looked up" and "the rows I deleted" are
two different sets, and whatever sits in the difference is either a file orphaned on disk or,
worse, a file unlinked from under a row that still exists.

PostgreSQL's `DELETE … RETURNING` removes the gap. The delete itself hands back the rows it just
removed, file keys included. **What I deleted and what I must unlink are one set, by
construction**, not two queries that usually agree. It's the difference between a clerk writing
down which boxes to throw out and then throwing some boxes out, and a shredder that prints a
receipt of exactly what went through it.

The rest follows the house style. A run that's still `queued` or `running` can't be deleted out
from under its worker (409). The posting goes too, but only if no other run still references it.
Unlink failures are *returned* from the use case, never logged from the application layer, and
the router turns each one into a warning line. A file that didn't unlink is an orphan with no row,
exactly what the orphan sweep exists for. Account erasure grew the same way: it now takes the
runs, postings, exports and their derived file keys, and 2.2's row lock on the user now also
makes a racing run or export insert wait and then fail cleanly. That was proven the 2.2 way, with
two real connections and the loser observed blocked.

## War stories

### A plan whose order could never be green

The task list said: migrate at T13, retire 2.2's tripwire test at T18. The tripwire's whole job
was to say "`guest_session_id` is `NOT NULL`; if that changes, stop and prove the purge still
spares registered users". T13's migration makes the column nullable. So T13's commit had to go red,
and no ordering of the tasks as written could keep every commit green.

The fix was to retire the tripwire **in the migration's own commit**, because that's the commit
that fires it by design, and to generalize rather than delete. AC-2's schema test now asserts
"nullable *and* protected by `ck_<table>_exactly_one_owner`" on all four owned tables. The proof
the tripwire asked for (a registered user's history survives a purge and a sweep, each observed red
under a named mutation) landed right after the adapters, with nothing in between.

A sibling of the same problem: the plan put the mapping (T12) before the migration (T13). A mapped
column the table doesn't have yet breaks **every** load of that table, so T13 was committed first.
**A task list's order is a claim that every prefix is green.** When it isn't, reorder on purpose and
say so in the commit body.

### The gate that checked more than the commit

The pre-commit hook runs the whole suite, which is exactly right, but it runs it on the **working
tree**, not on what's staged. Commit three tasks' worth of work one commit at a time from a dirty
tree, and the first commit's gate passes on code that commit doesn't contain. The history then has
a commit that was never actually green on its own.

The discipline: stash everything that isn't in this commit (`git stash push --keep-index
--include-untracked`), commit, pop. Then each hook sees exactly its commit. And a script doing this
must pop the stash **even when the commit fails**, or the next step starts from a tree with half
the work missing and nobody notices.

### The seeds that vanished with the error

Twenty-five API tests asserted things like "the refused delete left 3 rows in place" and read
**0**. The code was fine. The seeds weren't. They were written through the real repositories on the
test's session with a `flush` and no `commit`, and the test app joins that session with
`create_savepoint`, which rolls back when a request fails. So a request that was *supposed* to be
refused took the seed rows with it on the way out, and "nothing was deleted" became "nothing was
ever there". Guest tests never met this, because their inputs arrive through routes that commit.
Seeds commit now. Within the test that just releases a savepoint, and the outer rollback still
cleans up.

### The race that was staged too early

The spec said: if you're editing a run and the entry is deleted in another tab, your next save
gets a 409 with `current_version: null` ("this is gone"). The first test deleted the run, *then*
sent the edit, and got a 404. That's correct, and it isn't the race: the edit's fresh read simply
found nothing. The interesting moment is the delete landing **between the edit's read and its
write**. You can't get there by arranging things before the request. The test now wraps the
repository's `save` so that, at exactly that point, a separate connection commits the `DELETE`,
and then the real save runs. It also asserts the delete really happened mid-request, so the test
can't quietly go back to testing the easy case. **Stage a race at the moment the spec names, not
at the moment that's convenient to set up.**

### The import the layers allowed and the boundaries didn't

The first skeleton of `HistoryEntryInProgress` took a `TailoringRunStatus`. `domain/retention`
importing `domain/tailoring` is legal to import-linter, since both are domain. But retention's own
allowlist test exists precisely to say *retention reaches other contexts' rows through its own
ports, never their types*, and it caught it. The status now travels as a plain string, and the
delete port takes a bare UUID rather than `TailoringRunId`. Layers aren't the only boundary. **A
bounded context is a boundary too, and it needs its own test.**

### Base64 that accepts anything

The history cursor is base64url. Python's `base64.urlsafe_b64decode` has a trap: it **silently
discards** characters outside its alphabet, so `"not-base64!!"` decodes to something instead of
failing. The decoder uses `b64decode(s, altchars=b"-_", validate=True)`. For the same reason the
seconds part is checked as digits only, because `int()` cheerfully accepts `" +1_000 "`. Any
failure is one `invalid_cursor` 422 that never echoes what you sent.

### The tab that went to the wrong house

On a re-opened history run, clicking the **Cover letter** tab jumped to `/runs/…`, the *guest*
route, where the run doesn't exist for a guest. `DocumentTabs` and the editor's "you have unsaved
changes" guard both built their paths by hand as `/runs/${id}/…`. It's the scope idea's own lesson,
met from the other side: **any path built by hand is a path that ignores the scope.** Links now
come from `runLink(scope)`, and the test that pins it was checked the usual way. Re-hardcode the
path, watch it go red, restore.

### The bug that wouldn't come back

2.2's manual pass left a note: typing into `/register` while the page is still checking your login
could get wiped by a re-mount. 2.3 planned a red test for it first. It **wouldn't go red**, not in
jsdom and not under React's `StrictMode` with the real route table. Reading the code said why: no
page has a "still checking" branch to re-mount *from*, and none of them had changed since. So the
test was committed as a regression guard, and the commit says plainly **"no recorded red"**. The
real-browser attempt moves to `/verify`. A RED you can't reproduce is recorded as exactly that.
Forcing it, by changing the code until the test fails, would be manufacturing evidence.

At `/verify` it got its real-browser attempt, and the first try tested **the wrong app**. The page
at `localhost:8080` said "Create an account", which looked right, but no request ever reached
`/api/auth/refresh`. The network tab listed `/assets/styles/app-….css` and a `data:` script, which
is not how a Vite build names things. Another project's nginx had taken port 8080, and TailorCraft's
had quietly come up with no published port. Once the port was freed, the real attempt delayed the
boot refresh by 25 seconds with a wrapped `fetch`, typed into both fields while the header still
said *"Checking your login…"*, and waited. The text and the focus were still there when it settled.
AC-51 holds. **Before you trust a manual check, check that you're talking to the thing you think
you are.** A plausible page title is not an identity.

### The posting that two requests both thought they owned

The plan said, in writing, that a run pointing at a deleted posting "should be impossible". Round
one of the review showed how to make it happen with two browser tabs.

Deleting a history entry also deletes its job posting, *if no other run uses it*. The check was one
statement: `DELETE FROM posting … WHERE NOT EXISTS (SELECT … FROM tailoring_run WHERE
job_posting_id = …)`. Meanwhile, the other tab clicks **Tailor** on that same posting. Its request
has already checked the posting and has written its new run, but hasn't committed. To everyone
else, an uncommitted row doesn't exist yet. So the `NOT EXISTS` sees no other run and deletes the
posting, the new run commits, and now a run points at nothing. The worker finds no posting, the
run sits `running` until the stale sweep calls it `abandoned`, and *Try again* fails on a 404. No
money was spent, but the history now held an entry that lied about why it failed.

The first idea is to lock the posting on both sides. It isn't enough on its own, because of a
PostgreSQL detail that surprises almost everyone. A `DELETE` that has to **wait** for a row that
another transaction only *locked* (didn't change) carries on with the snapshot it started with
when the lock is released. It does not re-run its `NOT EXISTS`. So the deleter waits patiently for
the new run to commit, and then deletes the posting anyway. The fix is to split it: `SELECT … FOR
UPDATE` the posting (this is the wait), then the `DELETE` as a **second statement**, which gets a
fresh view and sees the run that just committed. On the other side, the run insert takes a light
`FOR KEY SHARE` lock on the posting, and it does so **after** its `INSERT`, not before. The
INSERT's foreign-key check touches the user row first, which is also where account erasure starts.
Taking the posting lock first creates a cycle, and a cycle is a deadlock. Both orders were staged
with two real database connections, and each test was watched going red when its half of the fix
was removed.

It's the two-shoppers-and-one-last-item problem. Checking the shelf isn't enough. You have to hold
the item while you decide, and look at the shelf again after you've waited.

### The safety check that was off by default

Round two found the first fix switched off. The run repository had grown a
`refuse_missing_posting=False` argument, and only the web request path set it to `True`. The
reason was honest: 78 existing tests created runs pointing at postings that had never existed, and
refusing broke all of them. But look at who that protects. Every caller that remembers the flag.
The next caller, maybe 2.4's claim flow or a CLI, gets the unsafe version, silently.

The codebase already had the rule, written for the SSRF guard: *no off switch; the testing seam
has a strict default*. So the order became: first fix the 78 tests so every run has a real posting
(and the three tests that *deliberately* build an impossible state insert it with raw SQL, with a
comment saying why). Then delete the flag. Two commits, both green, and neither one weakening a
test. **When tests need a safety check turned off, the tests are what's wrong.**

### Smaller ones

- **A migration's lock staging was a story, not a fact.** The migration adds each constraint `NOT
  VALID` and then `VALIDATE`s it, the textbook way to avoid a long lock. But Alembic runs a whole
  revision in **one transaction**, and a lock taken by the first statement is held until the
  commit. So the careful staging releases nothing mid-revision. It's harmless today, because
  production's three tables held **0 rows** when read over SSH (read-only). If they ever grow, the
  revision gets split and gets a `lock_timeout`.
- **The test the plan leaned on didn't exist.** The plan said "extend the port-binding coverage
  test". There wasn't one. Now there is: every domain `Protocol` is discovered automatically and
  must be bound by the API or the worker, or exempted by name.
- **Skeleton leftovers.** A constructor argument nobody read and a pair of superseded repository
  methods were removed in their own commits once the real ones landed. Scaffolding again, the same
  moral as 2.2's `/verify`: it needs a removal date.
- **A delete that left stale pages in the cache.** Deleting a history entry refreshed the history
  list and nothing else. For up to 30 seconds, the workspace still offered the deleted posting, and
  going back to the deleted run showed it from cache with a live editor. Now the delete removes the
  run and its exports from the cache and re-reads the postings. A mutation owns telling the cache
  about **everything** it changed, not just the list you were looking at.
- **A race test that didn't race.** "Two concurrent deletes" used `asyncio.gather` and hoped. If
  one finished before the other started, the loser got its 404 from the first read, not from the
  branch the test was named for. It now parks the first request after its read until the second
  has read too, and asserts which branch each one took.
- **The hook that blocked a correct commit.** `TDD_RED=1` (skip the suite, for a RED commit) won't
  run without a staged test file. That's a good rule, except the frontend's GREEN had to wait
  until the backend's separate RED turned green, because the full suite is the only other way
  through. Order a fix round so each RED's GREEN lands before the next RED starts.
- **Interruptions were cheap.** The agents doing the work hit usage limits several times mid-task.
  Every resume started with `git status`, and because the tree was clean and each task was one
  small commit, "where was I?" always had a one-line answer. Small commits aren't only for
  reviewers.

## The numbers

Every budget was met with room to spare. Re-opening a run: **11.4 ms** (budget 100). Deleting an
entry with 20 export files: **13.4 ms** (250). Deleting an account holding 500 runs and 1,005 files:
**280 ms** (2,000). Most of that is argon2 and the database, since the 1,005 unlinks alone take
13.6 ms. Starting a run: **51.7 ms** (300), and queued → running in **83.4 ms** (2 s).

And the budget this whole product is built around, re-measured at `/verify` on the new account path
with one real Gemini call: the model took **6.27 s**, and click-to-done as the browser polls it was
**6.62 s**, against **15 s**. That's in line with slice 1.3's p95 of 6.4 s. Keeping history added
nothing you can see.

The one that matters most, on the production image: a purge of 100 expired guests *beside* 100
users holding 4,000 export files, with every file aged past the sweep's floor so the sweep has to
**consider** each one. The purge took **1.52 s** and deleted **zero** user rows. The orphan sweep
took **1.16 s**, looked at all 4,100 user files, found every one referenced by a row, and reclaimed
**zero**.

One observation, not a miss. At page 20 the posting join read all 500 of the user's postings to
keep 20. That's cheap at today's cap of 500, and it's written down for the day the cap rises.

## The common thread, a twelfth time

2.2's thread was *when two things have different lifetimes, don't let them share*. 2.3 is its
mirror: **when two things have the same lifetime, let them be one thing.** A signed-in user's run
and their CV share an owner, so the run points at the CV with no copy. The deleted rows and the
files to unlink are the same set, so one statement produces both. The guest route and its account
twin do the same job, so they share one body. The two workspaces do the same things at different
addresses, so they share one set of hooks and differ only in the card they're handed. Every time,
the design removed a *second copy* that could have drifted, and the tests that proved it were the
old ones, passing unedited.

## What's next

- **`/verify` passed in three rounds**: suite green twice (2,691 backend, 840 frontend), AC-51 in a
  real browser, AC-59 against real Gemini. Two small test-hygiene items go into the PR description
  instead of another round: a cleanup `gather` with no timeout, and eleven stale seed comments.
- **Then the PR and the release.** The migration runs as written at production's 0 rows, and the
  release script needs no change.
- **Re-armed, with a number:** the retired-refresh-hash table held **0 rows** on 2026-09-30, so the
  sweep now waits for 100 k rows or slice 2.5. The uploads volume held **0 files**, the baseline
  for the 5 GB / 200 MB-per-user trigger on pruning old export files.
- **2.4** decides the copy route's fate and builds the claim flow. When it inserts runs, the posting
  lock is already there for it, because it can't be turned off.
- **Still owed by the owner:** Phase 1's gate (OQ-7).

---

# Slice 2.4 — the claim, or: changing the name on the door

First, a postscript to 2.3's "what's next": it shipped. `/verify` passed on 2026-09-30, it merged as
PR #15 (`0b01537`) and it was released the same evening.

Here is the moment this whole phase was built for. A visitor drops in a CV and a job ad, gets a
tailored CV and a cover letter, spends twenty minutes polishing them, downloads a PDF and thinks
*"this is good, I should make an account"*. Before 2.4, making that account did nothing for the
twenty minutes. The work stayed in the guest workspace, and 24 hours later the purge did its job
and deleted it. The product punished the exact person it most wanted to keep.

Slice 2.4 fixes that. A guest run that succeeded now shows a small invitation to create an account.
After registering or signing in, the user sees their guest work **named** ("*cv-2026.pdf* and 2
tailored applications") and chooses **Keep them in my account** or **Not now**. Keep, and the run
they were looking at opens again at `/history/<the same id>`, edits and PDF included.

It ships as `feature/workspace-registration-cta`: **2816 backend and 929 frontend tests**, one
new ADR (0025), five amended ones (0006, 0008, 0010, 0018, 0022), one new route, one route
**removed**, and **no migration at all**. `/verify` passed on its **first round** on 2026-10-01, and
it is open as PR #16.

## Why it asks first

The obvious design is automatic: you log in, and whatever is in your browser joins your account.
It's one fewer click, and it's wrong. A guest cookie identifies a **browser**, not a person.

Picture the library computer. Someone tailors their CV on it at 10:00 and walks off without closing
anything. You sit down at 11:00, sign in to check your own account, and an automatic claim quietly
files a stranger's CV, with their name, phone number and work history, into **your** account,
where it is "kept until you delete it". Nobody did anything wrong, and a pile of someone else's PII
now lives forever in the wrong place.

So the claim is an **explicit offer that names what it would move**. The offer is also where the
privacy promise changes, out loud: guest work lives 24 hours, account work stays until you delete
it, and the user reads that *before* the click, not in a policy page after it. *Not now* leaves the
work under the 24-hour promise it was made under.

## Changing the name on the door, not moving the furniture

When you buy a house, nobody carries the furniture out and back in. The deed changes hands, and
everything in the house is suddenly yours where it stands. The claim works the same way.

Since 2.2 every owned table (CVs, postings, runs, exports) has two owner columns and a check that
exactly one of them is set. A claim is therefore one `UPDATE` per table:
`SET guest_session_id = NULL, user_id = :me WHERE guest_session_id = :session`. One statement sets
both columns, so no row is ever ownerless or owned twice, not even for a microsecond inside the
transaction. **No row is copied, no id changes and no file moves.** A file's storage key is derived
from the row's id, and the id didn't change, so the PDF on disk is already the right PDF. That's
why a claimed run can appear in history at its original time, with the same link.

The whole thing is **one transaction**, in this order: lock the guest session row, re-key the four
tables, drop any working copies (below), **delete the session row**, commit. Then, and only then,
touch the disk.

Deleting the session inside the same transaction does two jobs at once:

- **The old cookie dies at the same instant the work moves.** ADR-0010 demanded this back in 2.1: if
  the guest token survived the claim, anyone holding a copy of that cookie could keep reading what
  is now account data. After the commit the cookie names a row that doesn't exist, so it
  authenticates nothing. The response clears it too, but correctness doesn't depend on the browser
  obeying.
- **It makes the claim safely repeatable.** If the response is lost on a bad train Wi-Fi and the
  client retries, the second claim finds no session and answers **200 with zeros**. "Already
  claimed" and "never existed" look the same, on purpose: telling them apart would require keeping
  a record that pairs a browser session with an account, and that pairing is exactly the record
  this product chooses not to keep. The log line has the user id and five counts, and never the
  session id.

One more rule: **the claim route never creates a guest session.** It reads the cookie by hand in the
handler body, so a request with no cookie, or a bad bearer, mints nothing on its way to a 401. It's
now the codebase's only *transfer route* (a route that reads both credentials), and an AST scan
pins that set to exactly this one route.

Two smaller decisions are worth noticing:

- **Caps bound creation, not transfer.** A user with five saved CVs who tailors once as a guest
  and claims ends up with six. Refusing the claim would make them delete a CV they want in order to
  keep one they just made. So the account sits above the cap, and the *next* upload says "you're
  at the limit". Every cap in the product lives where things are *created*, and a claim creates
  nothing.
- **Working copies are never claimed.** A working copy (2.2's "use my saved CV as a guest") is by
  definition a copy of a CV some account already keeps, and possibly *someone else's* account,
  from earlier in that same library chair. It's deleted with the session and its file unlinked
  after the commit. If that unlink fails, the file has no row, and the orphan sweep reclaims it
  like any other.

## The purge learns to ask "did I actually delete that?"

The purge from 1.6 works in three steps: list the expired guest sessions **and their file keys**,
delete each session's rows, then unlink those files. Collecting the keys first is deliberate,
because once the rows are gone the keys are unrecoverable.

Until 2.4 nothing could change *whose* those files were between step 1 and step 3. Now a claim can.
Picture the bin lorry. In the morning the crew writes down which houses have bins out. Between the
morning list and the afternoon pickup, someone **buys** number 12. If the crew goes by the morning
list, they empty the new owner's house.

The fix is one honest question. `delete_session` used to return nothing; now it returns **whether
this call's `DELETE` removed the row**. If it didn't (a claim got there first, or another purge
did), the purge counts the session as **`sessions_skipped`** and **unlinks none of its files**.
Those keys are no longer ours to touch. *Unlink only what you deleted.* It's the same idea as 2.3's
`DELETE … RETURNING`, the shredder that prints a receipt: the deletion itself tells you what you're
allowed to clean up, instead of a list you made earlier and hope is still true.

The report gained an invariant to match: `deleted + skipped + failed == examined`, checked in the
value object's constructor, so a report that loses a session can't be built. In practice `skipped`
should read about zero. It's printed so the race is visible on the rare day it happens, not
because anyone has to act on it.

## The version number we didn't bump

Since 1.4 every run carries a `version` number for optimistic concurrency. A save says "update this
run **where version is still 7**", and if someone else saved in the meantime the save finds zero rows
and knows it lost.

Now imagine a guest clicks *Tailor*, the worker picks up the run and sends it to Gemini, and while
the model is thinking (six seconds or so) the guest registers and claims. The run's owner changes
under the worker's feet. The tempting instinct is "the row changed, so bump its version, for
safety". Then the model answers, the worker saves "where version is still 7", finds version 8, and
**throws away a result we already paid for**. The user's run fails for no reason they could ever
understand.

The claim deliberately leaves `version` alone, and that's safe for three reasons. The worker never
checks *who* owns the run (it loads by id). It never writes an owner column (SQLAlchemy only writes
the attributes it changed). And the claim never bumps `version`, so the worker's save still
matches. The run finishes, succeeded and user-owned, and shows up in history.

"Never bump it" is the kind of rule someone "fixes" in two years, so it's **mutation-proven**. The
test stages the claim *inside* the fake LLM call and reads the run from a third connection at that
instant to prove it really was `running`. Then we added `version = version + 1` to the claim's
`UPDATE` by hand and ran it. Red: the worker raised `TailoringRunConcurrentlyModified`. (The spec had
guessed the outcome would be a quiet `SKIPPED`; it's actually louder than that, and the discrepancy
is carried to `/verify` rather than papered over.) Then the source was restored byte-for-byte. The
lesson in the ADR is one sentence: **a version column guards what it is bumped for, and nothing
else.**

## Expand → contract, for a behaviour

Database people know the expand → contract pattern for schema changes. You add the new column,
migrate the readers, and only drop the old column once nothing reads it, because during a deploy
two versions of the app run side by side.

2.4 did the same thing to a **feature**. 2.2's copy route (copy a saved CV into the guest workspace)
lost its last caller in 2.3, when signed-in users got their own workspace. A route that reads two
credentials and has no user is pure attack surface. So 2.4 removed everything that **creates** a
working copy: the route, the use case, `BaseCv.copy_from`, its event, its errors, the client's copy
mode. It kept everything that **reads** one: the `copied_from_base_cv_id` column, `BaseCv.origin`,
the *Working copy* badge, and the claim's "skip working copies" clause. Working copies made before
the release can still exist for up to 24 hours, and the code must still understand them.

It's how a country retires a banknote. First it stops printing it, and for a while shops still
accept it. Only once none are left in circulation does it stop being legal tender. The contraction
has a written trigger: the first slice that migrates `intake_base_cv` after 2.4's release plus 24
hours drops the column and every reader in one go. And it has a baseline: on 2026-10-01 a read-only
query against production found **0** rows with `copied_from_base_cv_id` set. The banknote never
really circulated.

## Races, staged on real connections

ADR-0025 has a table with one row per thing that can collide with a claim: the purge, account
erasure, a guest upload landing mid-claim, a second claim, the worker, the orphan sweep. Each row
says who waits, who wins and what the loser sees. A table like that is a claim about the database,
so each row became a test that **stages the race at the moment it names**, on separate real
connections. Each test then proves the overlap from `pg_stat_activity`, by seeing the other backend
actually waiting on a lock. A request that is waiting on a lock is a different thing from a request
that simply hasn't been scheduled yet, and only the first one tests the race.

One race needed new code. A guest tab uploads a CV just after another tab claimed the session. The
`INSERT`'s foreign key now points at a session row that no longer exists. Before 2.4 that was a 503
("something broke"). Now the four guest `add`s recognise that specific constraint and answer
**401 `guest_session_expired`**, and the client's copy for a signed-in user says the work is in
their history, with a link.

## War stories

### The 404 that was a stale memory

A test claimed a guest's run, then asked the account route for it, and got **404**, against a
handler that was correct. The cause was the test harness, not the code. The test app serves every
request on the test's one database session, and the test was still holding the run it had seeded.
SQLAlchemy keeps one copy of each loaded object per session (the *identity map*), and the claim
re-keys rows with plain Core `UPDATE`s, which don't touch objects already in memory. So the
ownership check read the run from memory, where it was still guest-owned, and correctly said
"not yours".

Production never sees this, because there every request has its own session. The fix was one
`session.expire_all()` in the test after the claim, with a comment naming the harness as the cause.
The handler stayed as it was. **When a correct handler fails a test, check whether the test is
looking at the database or at its own memory of it.**

### The route that wouldn't 404

The spec said that once the copy route is removed, `POST /api/base-cvs/copies` answers **404**. It
answers **405 Method Not Allowed**. The path still matches the surviving `/api/base-cvs/{id}` route
(which takes GET, PATCH and DELETE, with `copies` read as an id), so the framework refuses the
*method* before any handler runs. Getting a 404 would mean writing production code whose only job
is to disguise an honest answer. The test asserts what the removal actually protects instead: 405,
and an `Allow` header that doesn't offer POST. The spec is amended at `/verify`. **The spec decides
the intent, and the framework decides the status code.**

### The stubs that still said `None`

`delete_session` started returning a boolean. Four tests from 1.6 had monkeypatched it with little
wrappers that called the real method and **threw its answer away**, because in 1.6 there was no
answer to keep. Once the purge started reading the answer, those wrappers returned `None` and the
purge treated it as "I didn't delete anything", so a session that really was deleted got counted as
skipped and the CLI's batch loop stopped early. mypy couldn't help, because a monkeypatch is
invisible to it. The wrappers were fixed in their own commit, *before* the GREEN that started
reading the value, so the GREEN commit edited no test. **When a method's return value gains a
meaning, every stand-in for that method has to learn it too, and nothing will tell you which ones
those are except a grep.**

### The fake that leaked

A frontend test checked the scenario from the library computer: A claims and signs out, B signs in,
and B must never see A's data. It failed. The client was fine. The **fake server** scoped two of its
account lists by who was asking and answered the third (job postings) to anyone. B's own request got
A's posting from the fake. **A fake needs the same isolation as the thing it pretends to be**,
otherwise it reports leaks that it caused itself.

### The cast ESLint hated, then needed

One test file needed a TypeScript cast that was unnecessary *before* a later commit made some props
required and necessary *after* it. The linter rejects the cast in the first commit and the compiler
demands it in the second, and every commit must be green. The honest move was a one-line,
commented `eslint-disable` in the first commit, removed in the commit right after the narrowing.
It's a little ugly, and it keeps each commit true.

### The deploy that did what it said, in the wrong order

The plan relied on one fact: during a release, an old worker and beat never run beside a new API.
Otherwise a 2.3 purge (which unlinks without asking whether its delete removed the row) could run
next to a 2.4 claim, and that is precisely the bin-lorry race. Every doc said the worker and beat
were "stopped for the migration window", and that was true. The release task (T36) was asked to
**confirm** the fact rather than assume it, so someone actually read `deploy.yml`. It started the
new API **first** and stopped the worker **second**. For a few seconds, old and new ran side by
side.

The odds were tiny (beat ticks hourly, and production held zero guest sessions), but timing is
not a lock. The stop now comes first. One subtlety: a GitHub Actions run uses the workflow file
**from its own commit**, so this fix protects 2.4's own release and not any earlier one. **"Confirm
the deploy does X" means reading the script, every time**. A sentence in a doc can be true and still
hide the order.

### The test that finds the tables by itself

The claim must re-key *every* table that has a `guest_session_id`. If a future slice adds a fifth
guest-owned table and forgets the claim, that table's rows get cascade-deleted with the session,
silently, which is the worst kind of data loss. So one test doesn't list the four tables. It asks
`information_schema` which tables have that column and checks that the claim re-keys each one. A
fifth table turns it red **by name**. When a rule says "every X", let the test discover the Xs.

### Re-seed before you remove

Five tests used `BaseCv.copy_from` only to *create* a working copy for some other purpose. Deleting
`copy_from` would have broken them for reasons unrelated to what they test. So a commit first
switched them to a small seeding helper (a normal upload, then the provenance column set in SQL),
and only then did the removal commit delete the copy feature, along with the tests about the copy
itself and nothing else.

### Trust the tree, not the last words

Two of the agents doing the work hit usage limits mid-task. One skipped a task entirely and
committed the next; another wrote nothing at all. Separately, an orchestration step's `git stash
push`, a failed commit and a `pop` re-applied an **older** stash entry. Each time the recovery was
the same: read `git log`, `git status`, `git stash list` and the diff, and believe those over
anyone's summary of what happened, including the agent's own report. Small commits made each
recovery a one-line question.

## The numbers

- **The claim**, at every guest cap at once (5 CVs, 10 postings, 20 runs, 40 exports with files):
  p50 **10.5 ms**, p95 **11.1 ms** over 50 runs, against a 300 ms budget. A claim with nothing to
  claim: p95 **9.3 ms** (budget 50). Re-keying beats copying by a mile, because nothing on disk
  moves.
- **The purge**, on the production image, with 100 expired guests *beside* 100 users who had
  claimed their work (4,100 files): **1.59 s** wall clock (budget 10 s). It deleted **0** user rows
  and kept **4,100 of 4,100** user files. The orphan sweep took **1.43 s** and reclaimed **0 of
  4,100**.
- **The LLM path didn't change**: the diff of the Gemini adapter and the worker's use case against
  `main` is empty, so 2.3's measurement of 6.6 s end-to-end still stands and no paid re-measure was
  owed.
- **Production, read-only, 2026-10-01**: 0 guest sessions, 0 guest-owned rows, 0 working copies.
  The claim will meet its first real guest after the release.

## The common thread, a thirteenth time

2.3 said *when two things share a lifetime, let them be one thing*. 2.4 adds the last piece: **when
ownership changes, change the name, not the thing.** The claim moves no row, no id and no file,
only the owner column, in one transaction, with the guest key destroyed in the same breath. The
purge follows the same idea from the other side: it trusts the fact its own `DELETE` hands back,
not a list it wrote down earlier. The version number guards only what it was bumped for. A retired
feature stops being *created* before it stops being *read*. In each case the design asks the system
what is true *now*, at the moment it acts, instead of relying on a belief from a moment ago.

## `/verify`: one round, for the first time in a while

1.4 took four rounds, 1.5 four, 1.6 three, 2.3 three. 2.4 took **one**: zero CRITICAL, zero MAJOR,
and the suite green three times in a row (2,816 backend, 929 frontend). That isn't luck. Every race
the plan named had already been staged on two real database connections during `/implement`, and
every "this is safe" claim had been mutation-proven: break it on purpose, watch the test go red,
put it back. The reviewer had little left to find because the slice had already gone looking for
its own bugs.

What it did find was paperwork, and paperwork matters:

- **Four spec rows disagreed with the code, and the code was right each time.** The retired route
  answers 405, not 404, because its path still matches another route and the web framework rejects
  the method before any handler runs. A "version bump" mutation loses the paid result as
  `TailoringRunConcurrentlyModified`, not `SKIPPED`. The failure reason on the wire is
  `llm_timed_out`. And `no-store` is set on every response the claim *handler* builds; the two it
  doesn't build carry no account data. The owner amended the spec each time, **on purpose and in
  writing**. The rule from 1.5 still holds: when the spec and the code disagree, decide which one
  wins. Don't write a test that quietly agrees with whichever came out.
- **A recorded red in the wrong drawer.** T32's proof of failure had been pasted under T13 in the
  task list, and T32 itself said `<paste>`. The real one was in the commit body all along. The
  task list is a summary; **the commit history is the record**, and the audit reads the history.
- **A comment with the wrong reason.** The client said a working copy isn't claimed "because the
  user already owns its source". The real reason is that it's a copy of a CV *some account* keeps,
  possibly **someone else's** on a shared computer. A comment that gives a harmless reason for a
  safety rule invites someone to "simplify" the rule away.

Then came the manual walk, with **real Gemini, real money, two runs**. Before uploading anything I
made a CV with nonsense marker words for the name, the address and the body text, and a filename
containing `MARKFILENAME`. I used a marker email too. Then I recorded every log line from all four
containers. Guest upload, paste, tailor, edit, PDF. The CTA stayed hidden while the run worked and
appeared when it succeeded. *Create an account* brought me straight back to the same run. The
offer named `MARKFILENAME-cv.docx`, and *Keep* turned `/runs/<id>` into `/history/<id>`. The PDF
downloaded afterwards hashed **identical** to the file before the claim: same inode, same `0600`.
Nothing on disk moved, just as the design promised. *Not now* sent nothing, and the offer came back
on the next visit. A second tab, left on the old guest page, said *"it's in your history"*. Deleting
the account took every row and every file. Then I grepped **1,797 log lines for every marker: zero
hits.** The claim's own log line *was* there both times, which proves the grep was looking at live
logs and not an empty file.

**Lesson:** a privacy check that finds nothing proves something only if it could have found
something. Plant the marker, and make sure the log you search actually received something during
the run.

## What's next

- **The CLI's early stop**: the purge loop ends on a batch that only *skipped* sessions. It's safe
  (nothing is wrongly deleted, and the backlog stays visible on `/health/ready`), and it's a
  one-line fix (`deleted + skipped == 0`) the next time that file is touched.
- **The contraction** of `copied_from_base_cv_id` and its readers: at the next `intake_base_cv`
  migration after 2.4's release + 24 h. Baseline 0 rows.
- **OQ-12, `__Host-tc_guest`**: a session-fixation exposure from sibling subdomains that has been
  there since 1.1. It was named in 2.4 and not fixed. Trigger: before any second app on the domain
  accepts user content, or Phase 3.
- **2.5** brings an email channel, and with it registration that stops revealing which emails exist.
- **Still owed by the owner:** Phase 1's gate (OQ-7), and now Phase 2's: *a guest → registered
  upgrade loses nothing* is proven (AC-34, and the manual walk), ready to be recorded.

---

# Slice 2.5 — the post office, or: proving you live at the address

First, a postscript to 2.4's "what's next": it shipped. `/verify` passed in one round on 2026-10-01,
it merged as PR #16 (`2427b67`) and it was released the same day.

Since 2.1, registering has had an awkward honesty problem. Type an email address that already has
an account and the form said so: **409, "an account with this email already exists"**. That's a
free oracle. Anyone could feed it a list of addresses and learn who uses a CV-tailoring site, which
says something about who might be looking for a new job. 2.1 knew this and wrote it down as a
conceded weakness in ADR-0008, with a promise: *when there's an email channel, registration stops
telling.* And without a way to send mail, a forgotten password was simply the end of the account.

Slice 2.5 builds the channel. Registering now ends with *"Check your inbox"*. A link in the mail
confirms the address and creates the account. *Forgot your password?* sends a reset link, and
resetting signs every device out. It ships as `feature/identity-email-verification`: **3612 backend
and 1021 frontend tests**, three new ADRs (0026, 0027, 0028), six amended ones, one migration
(`b1b518fe84b1`), a fourth Celery queue, a new dev container (Mailpit, a fake post office), and the
first `retention` job that runs **on by default**. (How `/verify` and the release went is told at the
end of this chapter: two review rounds, then three things that broke only in production.)

## A waiting room, not a half-built house

The obvious design is a boolean. Add `email_verified` to the user table, create the user straight
away, flip the flag when the link is clicked. Every tutorial does this.

Then try to answer the question the flag creates: *what may an unverified user do?* Sign in? Tailor?
Save CVs? Claim guest work? Every route has to ask, every answer is a policy decision, and every
forgotten check is a hole. Worse, the row **holds the address**. An attacker registers
`you@example.com` with their own password, never confirms, and now you can't register at all until
something cleans it up. And cleaning up means a job that deletes `User` rows automatically, which
would be the first robot in this codebase allowed to delete accounts.

2.5 doesn't build a half-finished house and put a "do not enter" sign on it. It has a **waiting
room**. A sign-up is a `PendingRegistration`, in its own table, at most one per address, newest
wins, gone in 24 hours. The `User` table is untouched until someone clicks the link. So the
capability question has a one-word answer: an unverified account may do **nothing**, because there
isn't one. "Every user proved their address" stops being a rule someone has to remember to check
and becomes a fact about how users come into existence.

**Lesson:** *state that would be a boolean is often a different thing.* When a flag would split an
entity into two kinds with different rules, ask whether the second kind is really the same entity
at all. Here it wasn't: a request to become a user is not a user.

## The receptionist who says the same thing to everyone

2.1's login already defends against enumeration with a decoy. It has to look the account up, so
when the email is unknown it verifies the password against a fake hash anyway, and both answers
cost the same ~50 ms of argon2. That works, but it's an equaliser: two different paths, carefully
padded to look alike, which a future edit can quietly un-pad.

Registration doesn't need to look anything up, so 2.5 makes it **not branch at all**. Every
acceptable address runs exactly the same statements: check the origin, the per-IP limit, parse the
address, the per-address limit, the password policy, **one** argon2 hash, **one** upsert, enqueue
an id, answer `202` with an empty body. There's nothing to equalise because there's only one path.
The decision ("is this a new person, or do they already have an account?") moves to the **worker**,
which runs later, in another process, where nobody can time it. The worker sends either *"Confirm
your email"* or *"You already have an account — sign in or reset your password"*. Only the owner of
the inbox learns which.

Think of a hotel receptionist asked "is Ms Smith staying here?". The bad receptionist checks the
register and says yes or no. The good one says the same sentence to everyone: "I'll pass a message
to the room." If there's a Ms Smith, she gets it.

This is proved three ways, because "the code has no branch" is the kind of promise that erodes:
**structurally** (the use case is not even given a `UserRepository`, and a test reads its
constructor and its source to make sure), **behaviourally** (a recording double counts zero calls,
paired with a positive check that the upsert and the enqueue really happened, so a do-nothing
skeleton can't pass), and **by timing** on the production image with production argon2. Two
hundred interleaved requests each: register for a new vs. an existing address, medians within
**0.56 %**. Password-reset requests follow the same rule with no hash at all (**1.63 %**), and
2.1's login equality survived 2.5's changes (**0.42 %**). The budget was 10 %.

## The key is cut at the post office, not in the lobby

A confirmation link carries a secret: a 256-bit random token. Where should it be made?

If the web request made it, the plaintext would travel to the worker inside the Celery message,
sitting in Redis next to an email address until a worker picked it up. That's a live credential in
a store nobody thinks of as a credential store. So the request puts only an **id** on the queue,
and the **worker** mints the token, stores its SHA-256, and mails the plaintext. The secret exists
in one process's memory and one email. The database never sees it, the broker never sees it, and
the token type prints itself as `OneTimeToken(***)` in case anything ever tries to log it. The
link even carries it in the URL **fragment** (`#token=…`), which browsers don't send to servers;
the page reads it once, strips it from the address bar, and the site sends
`Referrer-Policy: no-referrer` so it can't leak onwards either.

Then the worker has to do two things, store the hash and send the mail, and it can crash between
them. Which goes first?

- **Send, then commit**: a crash leaves a mail in your inbox whose link the database never heard
  of. You click a link that says "invalid". That's a broken promise, delivered.
- **Commit, then send** (chosen): a crash leaves a stored hash and no mail. The redelivered task
  finds the row already issued and does nothing (`SKIPPED`), so no duplicate is ever sent, and the
  user's *Send it again* button starts a fresh registration that supersedes the stuck one.

The rule underneath: **every link that is mailed works.** A missing mail is annoying and
recoverable with one click. A mailed link that doesn't work makes the product look broken and
teaches people to distrust its mail, which is the one thing a password-reset channel can't afford.

Confirming also takes an **explicit button press**, not just opening the link, because corporate
mail scanners open links to check them, and some run JavaScript. And confirming **does not sign
you in**. If it did, an attacker could register your address with *their* password, you'd click
the confirmation you got, and you'd be signed into an account a stranger knows the password to,
ready to upload your CV into it. Because confirmation stops at "account created, now log in", you
can't log in with a password you don't know; you reset it instead, and the reset evicts everyone.

## Fifty milliseconds is a long time

A password reset replaces the hash and **deletes every login** of the account in one transaction.
Whoever had your password is signed out on every device, at the next refresh.

Except for a gap. `LogIn` reads the user, verifies the password (about 50 ms of argon2 on a worker
thread), then creates a login. If a reset commits *inside those 50 ms*, the login finishes with the
**old** password and its fresh login survives the reset. That's exactly the attacker the reset
exists to throw out, getting back in through a revolving door.

The fix is to check again at the moment it matters: after the verify, before any write, `LogIn`
runs `SELECT 1 … WHERE id = :user AND password_hash = :the_one_I_verified FOR SHARE`. If a reset
got there first, the hash no longer matches and the login fails as a wrong password. If the login
got there first, its lock makes the reset **wait**, and when the reset proceeds it deletes the
brand-new login along with the rest. Either order, the attacker ends up outside. It compares the
**hash**, not a timestamp: timestamps here are whole seconds, and two password changes in one
second would compare equal, while argon2's random salt makes every hash different.

Two real database connections race each other in the proof, in both orders, and the overlap is
read from `pg_stat_activity` so we know they really collided. Delete the re-check by hand and the
test goes red with an attacker's `200`.

## War stories

### The deadlock that a stronger lock fixed

`DeleteOwnAccount` has the same shape as login: verify the password, then act. So it got the same
re-check, `FOR SHARE`. Then erasure ran and locked the same user row `FOR UPDATE`, in the same
transaction. That's a **lock upgrade**, and it's a classic trap.

Picture two people each holding one of the two keys to a safe, each refusing to let go of theirs
until they get the other. Two concurrent deletions of one account (two tabs, a double click) both
took the shared lock, then both asked for the exclusive one, and each waited for the other to let
go. Postgres noticed the cycle and killed one: **503**. In the other interleaving, a loser arriving
just after the winner's commit got **403 "wrong password"** for an account that no longer existed,
instead of 2.2's documented **401**.

The red test was staged deterministically, three runs out of three, with the database's own deadlock
counter confirmed to move. The fix is the rule in its plainest form: **take the strongest lock you
will need first.** The re-check is now `FOR UPDATE` straight away, the same lock erasure takes
anyway, followed by a comparison of hashes. Login keeps `FOR SHARE`, because it never upgrades.

There was a twist in the test, too. The first version of the race test staged the collision by
wrapping `confirm_credential_unchanged`, the method the `FOR SHARE` re-check called. The fix
stopped calling that method. So against the **correct** code, the wrapper never ran, the race was
never staged, and the test's "did we actually collide?" guard failed. The test was right about the
spec and wrong about the mechanism. It was corrected in its own commit to wrap *every* way into the
moment that matters (after the verify, before the first lock). **A race test should be pinned to
the moment the spec names, not to whichever function happens to occupy that moment today.**
Otherwise the fix is exactly the change that breaks it.

### The event loop wedged by a piece of garbage

The measurement task (T41) ran bursts of password-reset requests against the **production image**:
two uvicorn workers, three concurrent clients, while a probe hit `/health/live` every 100 ms.
`/health/live` does no I/O at all. It timed out 14 times out of 22. The API process didn't come back
after the burst ended. It was simply stuck.

`faulthandler` dumped every thread's stack, and the event-loop thread was sitting inside a
**Redis unsubscribe**, called from `AsyncResult.__del__`. Here's the chain, and it's a good one.
When Celery has a Redis result backend, `send_task` quietly **subscribes** the process's single
shared Redis pub/sub connection to the new task's result channel (from the worker thread that sent
it), and returns an `AsyncResult`. Our adapter ignores that object, because nothing here ever waits
for a task's result. When Python garbage-collects it, its destructor **unsubscribes**, synchronously,
on whatever thread dropped the last reference, which was the event loop. Now two threads were
talking over one connection that isn't thread-safe, and the loop blocked on a socket read that would
never complete.

It's a bit like a hotel where every guest who checks in is automatically subscribed to the
newsletter, and every unsubscribe is handled by stopping the front desk until the mail room
answers. With one guest a day you'd never notice.

The fix is one keyword: `ignore_result=True` on every `send_task` from the API (tailoring, export
and mail). The surprise was in Celery's source: `send_task` reads only **its own** argument and
never the app-wide `task_ignore_result` setting, so the config change everyone would try first
would have done nothing. After the fix, two runs of 3,600 resets each: zero timeouts, `/health/live`
p50 **3.9 ms**.

Why had it never shown up before? Tailoring and exports enqueue one task per click, a person's pace.
Only a **burst** of concurrent enqueues, on the **production image** with real worker processes,
makes the garbage collector land on the loop often enough to collide. The dev stack, a unit test or a
single click can't reproduce it. **This is why we measure on the production image under load: some
bugs are a property of the traffic, not of the code you read.** One side effect: nothing in the
codebase reads a task result now, so the Redis result backend does no work. Whether to remove it is
left to the owner.

### The mutation that pointed the wrong way

AC-41 proves the sweep deletes exactly the expired rows. Expiry here is **inclusive**: a token that
expires at 12:00:00 is dead at 12:00:00, the same rule `Login` uses. So the code says
`expires_at <= now`. A mutation test breaks the code on purpose and expects red; the obvious
mutation is `<=` → `<`, which would spare the row expiring exactly now.

The spec had it the other way round, asking to mutate towards the code as it already was. A
"mutation" that leaves the behaviour unchanged can't go red, and an author following the spec
literally would have concluded either that the test was weak or that the proof had passed. The
implementer noticed, ran the right mutation (red: *"the row expiring exactly at as_of is expired
and must be swept"*) plus a second one (`<= now + 1s`, red: the count was 3, not 2), and the spec
row was corrected in writing. **A mutation is only a proof if it changes the behaviour. Before
running one, ask what the mutated code would do differently.**

### Seven routes that were eight

The spec said the `Origin` check now covers **seven** endpoints: 2.1's four, plus the three new
ones. The test that pins the set found **eight**. Account deletion has carried the check since 2.2,
and the spec's author had counted from 2.1's list and added 2.5's, skipping the slice in between.
The code was right, the test said so, and the spec and ADR-0021 were amended to eight. It's a small
thing. It's also the reason the walker test reads the routes rather than trusting a number someone
wrote down: **a count in a document is a belief about the code, and the code can always be asked.**

### Smaller ones

- **The spy that recorded its own setup.** A test spied on `history.replaceState` to prove no token
  ever went into a URL. It failed, because the *test's own helper* put the token in the URL to
  simulate opening the mail link. The spy is now cleared after setup, and a positive control checks
  the app did call it (at least twice), so the assertion can't pass by watching nothing.
- **The test that pinned a revision id.** Three 2.3 tests checked that the database was "at head" by
  comparing it with `03494836ce30`. The next migration would turn them red with every schema fact
  still true. They now ask Alembic for the current head.
- **The tests that couldn't see the file.** pytest runs inside the api container, which can't see
  the repo root, so it can't read `docker-compose.dev.yml` or the nginx config. The checks that
  Mailpit is wired correctly and that `Referrer-Policy` is set live in the git hooks instead, as
  small Python scripts that read the **staged** files, plus `make` targets to run them by hand.
- **Register's contract changed under eight test files.** Many old tests used `POST /register` only
  to get a signed-in user. Before the contract changed, one commit moved them to a helper that
  seeds a user directly and logs in through the real route, with no assertion changing meaning, so
  the RED and GREEN commits only touched tests that are actually about registration.

## The numbers

- **Enumeration timing** (production image, production argon2, n = 200 interleaved): register new
  vs. existing, medians 53.84 / 53.54 ms, Δ **0.56 %**; reset request known vs. unknown 6.00 / 6.10
  ms, Δ **1.63 %**; login wrong password vs. unknown email 51.74 / 51.96 ms, Δ **0.42 %**. Budget
  10 %.
- **The enqueue burst** after the fix: 2 × 3,600 resets, 0 probe timeouts, `/health/live` p50
  **3.9 ms**, max 13.4 ms. Before: 14 of 22 probes timed out and the process stayed stuck.
- **The LLM path didn't change**: the diff of the Gemini adapter and both tailoring layers against
  `main` is empty, so no paid re-measure is owed. One file with "tailoring" in its path did change,
  the queue adapter, for the `ignore_result` fix. That's how a run is *posted*, not how it's
  generated.

## The common thread, a fourteenth time

2.4 said *when ownership changes, change the name, not the thing.* 2.5 says something close: **make
the dangerous state impossible instead of guarding it.** An unverified account can't misbehave
because it doesn't exist. Registration can't leak through timing because it has no branch to time.
A token can't leak from the broker because it's never put there. A mailed link can't be dead
because the hash is committed before the mail leaves. And where something genuinely can't be made
impossible (a login racing a reset), the check happens at the last possible moment, under a lock,
and the lock is the strongest one needed, taken first.

## `/verify`: two rounds, and the bugs were not where the code was

The reviewer's first pass found one MAJOR, and it was the same *kind* of bug as the deadlock story
above, in a place nobody had drawn on the lock table. Mailing a reset link "issues" the reset row:
an `UPDATE` that writes the token's hash and attaches the account. That `UPDATE` locks the **reset
row** first, and only then does the foreign key's hidden trigger reach over and take a share lock
on the **user row**. Account erasure goes the other way: user row first, then a `DELETE` of every
reset for that address. Two people, two doors, each holding one and reaching for the other. A test
on two real connections reproduced it four times out of four, with Postgres's own deadlock counter
ticking each time. The fix is one line before the `UPDATE`: lock the user first, explicitly, like
every other actor already did. The lesson is uncomfortable: **a lock order is only as good as the
list of everyone who takes the locks, and a foreign key is someone.** The plan's own table had the
delivery row in the wrong order, and nobody saw it because the trigger never appears in the code.

There was a small trap inside the fix. SQLAlchemy's `with_for_update(key_share=True)` reads like
"take a key-share lock", and on PostgreSQL it renders `FOR NO KEY UPDATE`, a *stronger* lock. You
need `read=True` as well. The first draft fell into it and hung a test for ten minutes, and while
checking that, the agent found that 2.3's run insert had been taking the stronger lock since 2.3
shipped. It is still correct (the stronger lock still blocks the thing it was meant to block), so
it stays, written down. **Compile the query and read the SQL; a keyword argument's name is not
documentation.**

Then the manual pass, which is where this round earned its keep. Four things no test had seen:

- **The test suite was posting work to the dev worker.** Every `make check` quietly delivered about
  150 Celery tasks (tailoring runs, PDF renders, mails) to the dev worker, which looked each id up
  in the dev database, found nothing and shrugged. One test had been *written* to be isolated: it
  built its own Celery app pointed at a spare Redis database and even asserted that the URL didn't
  collide with a live one. But Celery prefers the `CELERY_BROKER_URL` environment variable over the
  URL you hand its constructor, so the "isolated" app talked to the real broker, and the guard
  checked a URL Celery never used. This is the `clear_redis` story from 1.6 again, one datastore
  over: **isolation you can trust is a property of the connection you actually hold, not of the
  string you passed in.** The guard now checks the URL Celery *uses*, and a recorder stands in for
  publishing during tests. Dev-worker deliveries per suite run went from 150 to 0.
- **A second link in the same tab did nothing.** Open an expired link, see "this link has expired",
  then paste the fresh link into the same tab. The page kept the old message, the confirm button
  never came back, and the token sat in the address bar, unstripped. Changing only the `#fragment`
  is not a page load, so nothing re-read it. The hook now listens for `hashchange`, and each screen
  keys its outcome on a counter (never on the token itself), so a new link gets a fresh screen.
- **Dev mail linked to a domain we don't own.** The API's `PUBLIC_BASE_URL` was pinned to
  `localhost:8080` in the dev override, but since 2.5 it is the *worker* that builds links, and the
  worker read `.env`'s `https://tailorcraft.app`. Pinned now for worker and beat too, and the
  pre-commit guard checks it.
- **A race test could hang instead of failing**: a cleanup `DELETE` waited for ever behind a
  session the failed test had abandoned. It now times out. A hanging test is worse than a red one,
  because it says nothing at all.

Round two: **PASS**. `make check` green three times, **3615 backend and 1027 frontend tests**.

## The release, or: three ways to be "deployed" and not working

2.5 merged as **PR #17 (`eeec430`)** and went live the same day. The code was fine. The release
still taught three lessons, none of them about code:

- **The settings check moved from "before merge" to "before approval".** The plan said
  `check-settings` must pass on the 2.5 image before the merge. But the image is only built *by*
  the merge. The real safety point is the manual approval that the deploy waits on, so the check
  runs between the two. It did its job straight away: it refused the first sender address.
- **A dead key looks exactly like a broken feature.** Every mail failed with SMTP **535**:
  authentication refused. The key had been rotated after it leaked earlier in the day, and the copy
  on the box was the old one. One bare login attempt from the box (no message, just `AUTH`)
  separated "the key is wrong" from "the code is wrong" in a second. Then the new key didn't take
  either, because `docker compose restart` does not re-read `env_file:`; only recreating the
  container does. That footgun was already in CLAUDE.md, from 1.6. It still bit.
- **nginx had been serving its first-day config for eleven days.** 2.5 added a `Referrer-Policy`
  header to nginx, and production didn't send it. nginx mounts its config as a single file, and a
  single-file bind mount is pinned to the file's *inode* when the container is created. The deploy
  copies the config with `scp`, which writes a new file (a new inode), and then `docker compose up
  -d` saw no change in the service definition and left nginx alone. So the container kept reading
  the original file, and **no nginx change had reached production since the first release**. 2.5's
  header was simply the first one anybody checked. **PR #18** recreates nginx on every release and
  then checks the config nginx has actually *loaded*, failing the deploy if it differs from what
  was shipped. That is the image-verification lesson from the very first slice, applied to config:
  **check what is running, not what you sent.**

## Phase 2, closed

Phase 2's gate had three clauses. Two were met on 2026-10-01 by proof. The third, *an account
survives a full deploy and migration cycle*, had no evidence, because no account existed on the
box during any release. So before 2.5 shipped, a canary account was made in production under 2.4:
one saved CV, one tailored run, three downloaded files. The release migrated the database from
`03494836ce30` to `b1b518fe84b1`. Afterwards the owner signed in with the old password, re-opened
the history entry and downloaded the files; then registered the same address and got *"You already
have an account"*, confirmed, reset the password by mail, and every message arrived with
`spf=pass dkim=pass dmarc=pass`. An hour later the token sweep's backlog read 0.

**Phase 2 is done**: registration, saved CVs, history, the guest-to-account claim, and now mail.
Five slices, five releases, and the gate met with evidence from production rather than from a test
alone.

## What's next

- **Phase 1's gate is still unrecorded** (OQ-7): someone who is not the owner tailors a real CV
  against a real posting and downloads a PDF. It is the one gate left open behind us.
- **Phase 3** starts with `/plan`: an application-tracking board (3.1, built on 2.3's history),
  a few PDF layout templates (3.2), and clearer rate-limit feedback in the UI (3.3).
- **Small, owned, triggered:** Resend's retention value goes into ADR-0026 when it's read; the
  `LogIn` rehash lock upgrade must be fixed before the argon2 parameters ever change; the Redis
  result backend is unused now, and removing it is the owner's call.

---

# Slice 3.1 — the corkboard, or: whose fact is it?

Phase 3 opens with the thing every job seeker ends up building in a spreadsheet: a list of where
they applied and how it's going. *To apply, applied, interviewing, offer, rejected, withdrawn.* Six
columns, one card per application, move the card when life moves. TailorCraft already knew which
CVs and cover letters a user had tailored (2.3's history), so 3.1 lets them pin any succeeded run to
a board at `/board` and push it from column to column.

It ships on `feature/tracking-application-board` as **4095 backend and 1137 frontend tests**, one
new ADR (0029), three amended ones (0024, 0023, 0006), one migration (`7e43a47327ec`) and no new
container, queue, volume or setting the box has to know about. It was **verified on 2026-10-06**
(the reviewer passed it in round 2, and a manual pass in a real browser found four things no test
had), and its PR is next. The review and the manual pass get their own section near the end,
because the most interesting bug of the slice was found there.

## Whose fact is it?

The quickest way to build this would have been two columns on `tailoring_run`: `stage` and
`stage_changed_at`. The run already exists, it already belongs to the user, the history page already
lists it. Done by lunch.

ADR-0023 had already said no, and 3.1 is where that "no" had to be justified with code. The test it
used is worth stealing: **ask whose fact a piece of data is.** A run's status (`queued`, `running`,
`succeeded`, `failed`) is a fact about a **paid call to Gemini**. Each value records money that was
or wasn't spent, and the rules around it are strict because of that. A card's stage is a fact about
**the user's life**: they sent the application, a recruiter called, they got turned down. Nobody
spent anything; somebody's week changed.

Two facts with different owners and different rules don't belong in one row, any more than your
bank statement should have a column for how you felt about each purchase. So `tracking` became the
codebase's **seventh bounded context**. It has its own aggregate, `TrackedApplication`, its own table
and its own little board.

There was a second, more practical reason. Every Phase 2 slice proved its privacy promise partly by
showing that `domain/tailoring`, `application/tailoring` and the Gemini adapter **didn't change**: an
empty `git diff`. If the board had moved into `tailoring`, that proof would have ended, and the
context that owns the most sensitive call in the product would have started owning a job search
too. That's how god-objects are born: one convenient column at a time. (3.1's diff over those three
paths is still empty. That's AC-41, and it holds.)

The owner tightened it further at approval: **`domain/tracking` imports no sibling context at
all**, not even tailoring's `TailoringRunId`. A card holds tracking's *own* reference to a run,
`TrackedRunRef`, and the two types meet in exactly one place, in the application layer:
`TrackedRunRef(run.id.value)`. Think of it as a library card catalogue that writes down a book's
shelf number but never keeps a copy of the book. An AST test pins the domain's imports to the
standard library, `domain/shared` and `domain/identity`, so the rule can't drift.

(A small honest footnote: ADR-0029 described those ids as `NewType`s. The code made them frozen
dataclasses, like every other id in the codebase, because a `NewType` would have been the odd one
out. The ADR now carries a dated correction rather than quietly disagreeing with the code.)

## A permissive machine next to a strict one

`TailoringRun` is a strict state machine. `queued` → `running` → `succeeded` or `failed`, and nothing
else; you cannot un-fail a run. That strictness is correct for it, because each state is a record of
something that happened to money.

A card is the opposite. **Any stage may move to any other.** *Rejected* back to *interviewing*?
Yes, recruiters do call back. *Offer* to *withdrawn* to *offer*? People change their minds, and
people misclick. A strict machine here would invent rules the user's life doesn't follow and turn
every correction into a support request. The board is a record of what the user **believes**, and
belief gets corrected.

So what does the aggregate still guard, if not order? **Time and concurrency.** `stage_changed_at`
never runs backwards and is never earlier than `tracked_at`. Every write carries the `version` the
client saw, and a stale one is refused. Moving a card to the column it's already in is a no-op: no
version bump, no event. And the order of those checks matters: the version is checked *before* the
no-op rule, so a stale tab is told it's stale instead of being told "fine, nothing to do".

The two aggregates look alike (both have a `version`, both refuse a stale write) and the temptation
is a shared base class. The codebase's rule says no: **shared shape is not shared behaviour.** A run
is editable only when it succeeded; a card always is. Each keeps its own six-line guard, and the card
carries a comment at the point of contradiction explaining why it isn't `TailoringRun`'s table, so
the next reader who spots the inconsistency finds a reason instead of "fixing" it.

## `UserId`, not `Owner`

Since 2.2, every table that holds user data has two owner columns, a guest one and a user one, with
a CHECK that exactly one is set; in Python that's the sum type `GuestOwner | UserOwner`. The board
breaks that pattern on purpose. Its owner is a plain **`UserId`**, and the table has **no
`guest_session_id` column at all**.

A guest session lives 24 hours. A job search lasts weeks. A guest card would be deleted before the
first recruiter called back, so the feature is for accounts only. The tempting design keeps the
shared shape anyway and has the use case refuse guests. But then the type allows a case that must
never happen, and the 24-hour purge has a column it must be **trusted** not to reach.

Without the column, the purge *cannot* reach a card, and 2.4's claim has nothing to re-key. Account
erasure is just the user row's `ON DELETE CASCADE`, under the lock it already takes. A test asserts
the column is absent. It's the 2.5 lesson again: **make the dangerous state impossible instead of
guarding it.**

## Deleting a history entry takes the card, with no foreign key

If you delete a history entry (2.3), its card should go too; a card pointing at documents that no
longer exist is a lie. The obvious tool is a foreign key from the card to the run with
`ON DELETE CASCADE`. The codebase deliberately doesn't fuse two contexts' tables with foreign keys
(ADR-0014, ADR-0016), so retention's history-entry adapter runs one more statement:
`DELETE FROM tracking_application … RETURNING id`.

Without an FK there's a race. A track request and a history delete can arrive together, and the
card could be inserted for a run that's being deleted. 2.3 met exactly this shape (a `NOT EXISTS`
can't see an uncommitted `INSERT`) and found the cure: **two locks, in the right order.** The
tracking repository INSERTs the card **first**, then locks the run `FOR KEY SHARE` and refuses if
it's gone. The history delete's run `DELETE` waits on that lock, and its card `DELETE`, a *separate*
statement, gets a fresh snapshot after the wait, so it sees the card that just committed. Why
INSERT first? The INSERT's foreign key to the user has already locked the user row, which is the
same row account erasure locks first. Lock the run first and you have two people reaching for each
other's keys again. Both orders are staged on two real database connections, with the overlap read
from `pg_stat_activity`, not assumed.

## The first optimistic update

Until now, every button in TailorCraft waited for the server before showing anything. That's
honest, and it's right for anything that costs money or deletes data. Moving a card is neither, and
a board where the card hangs in mid-air for 100 ms after you drop it feels broken. So 3.1 has **the
codebase's first optimistic update**: the card moves at once, and if the server refuses, it moves
back.

That one sentence hides four decisions, and each fixes a bug the naive version has.

- **Snapshot, then roll back only *your* card.** Before the move, the hook cancels in-flight board
  reads (so a late answer can't overwrite the optimistic stage) and snapshots the board. On refusal,
  the obvious move is to restore the whole snapshot. But suppose you moved card A, then card B, and
  A's move is refused. Restoring A's snapshot, taken *before B moved*, silently undoes B too. So
  the rollback takes **only card A** from the snapshot. A 404 removes the card instead (it's gone),
  and a 409 re-reads the board.
- **Report per move, not per hook.** TanStack's `mutate(…, { onError })` callbacks and
  `mutation.error` follow only the **latest** call of that hook. So if A is refused after B was
  issued, A snaps back with no message at all. Each move now carries its own "moved" and "refused"
  events.
- **Focus follows the card.** A keyboard user who moves a card with the *Move to* control has just
  had that control unmounted from one column and remounted in another. Focus would fall to the page
  body, and the user would have to tab through the whole board to find their place. The hook keeps
  "focus is owed to card X" in a ref, and an effect pays the debt once X's control exists in its new
  column **and is enabled**. That second condition was a real bug: the control is disabled while
  its move is in flight, and a disabled `<select>` can't take focus. A polite live region announces
  the move.
- **Refetch only when the last move settles.** After a move, you want to re-read the board from the
  server to be sure. But if you refetch when A settles while B is still in flight, the server's
  answer doesn't include B yet, and B's card visibly jumps back and then forward again. So
  `onSettled` invalidates the board only when it is the last move in flight
  (`isMutating === 1`). Nothing is awaited there either, so a slow refetch can't hold back the
  refusal message.

Retitling, removing and adding a card are **not** optimistic. Removal waits for the server on
purpose: a card that vanishes and then reappears is worse than one that takes 100 ms to leave.

## Drag is an enhancement; the select is the real control

Everybody pictures a Kanban board as drag-and-drop. But drag-and-drop is a mouse gesture. It's poor
on touch screens, useless to a keyboard, and hard to make sense of with a screen reader. WCAG 2.2
even has a rule for it (SC 2.5.7): anything you can do by dragging, you must be able to do without
dragging.

So the design starts from the other end. **Moving a card is a command**: "put card X in column Y,
I last saw version N". Every card has an always-visible **Move to** control, a native `<select>`,
which works for keyboards, screen readers and thumbs, for free, because browsers have spent twenty
years making `<select>` accessible. Then, **on top**, native HTML5 drag-and-drop lets a mouse user
drag the card to a column, and the drop sends the **identical request**. Dropping a card on its own
column sends nothing; a test proves that by pairing it with a drop that does send one, so it can't
pass by sending nothing ever.

The serious library option, `@dnd-kit`, was weighed and declined. It solves keyboard and touch
dragging, which the select already solves more plainly, and its other strength, reordering within
a column, is something this board doesn't have. The ADR records the trigger for revisiting it:
within-column reordering gets approved. It's a good habit in general: **build the plain, robust
control first, and treat the fancy gesture as a shortcut to it.** The fancy part can then break
without taking the feature with it. The whole board cost **4.96 kB gzipped** against a 15 kB budget,
with no new dependency.

## War stories

### The lock that was stronger than its name

The plan says the tracking repository takes the run `FOR KEY SHARE`, the weakest row lock
PostgreSQL has. It blocks deletion, and nothing else. The code said
`.with_for_update(key_share=True)`, which reads like exactly that.

It isn't. On PostgreSQL, `key_share=True` alone renders **`FOR NO KEY UPDATE`**, a much stronger
lock. You only get `FOR KEY SHARE` with `read=True` as well. If that sounds familiar, it should:
2.5's `/verify` hit the same trap, and this file even said *"compile the query and read the SQL"*.
3.1 fell in anyway, because a keyword argument's name feels like documentation.

What caught it was the right kind of test. `qa`'s T19 didn't just run the race and check the
outcome (the outcome was fine: the stronger lock still blocks deletion). It **captured the SQL
statements** the repository actually sent and compared the lock clause to the spec. The behaviour
was right and the mechanism was wrong. The mechanism mattered too: under the stronger lock, a user
editing a run's documents would have waited on someone tracking it. A test of the outcome alone
would have passed for ever.

There's a process detail worth keeping, too. `qa` writes tests and **never edits production code**,
so it couldn't fix the bug it found. It committed the test as `xfail(strict=True)`, a holding pen
that says "this is expected to fail, and if it ever passes, that's an error", and wrote the finding
into the commit body. The fix (`e93f4fd`) added `read=True` and removed only the marker. The same
defect still sits in 2.3's posting lock in `tailoring_run.py`. It's harmless there, only stronger
than it needs to be, and it's outside this slice, so it is **written down for the owner** rather than
fixed in passing.

### The RED test the implementer refused to satisfy

Two of the HTTP tests checked that a refused title is never echoed back. They sent a marker string
plus a newline, `marker + "\n"`, and expected a 422. But the spec (AC-2) says a title is **trimmed
first**, then refused if it contains a control character. Trim `"marker\n"` and you get `"marker"`,
a perfectly good title. The test was asking for a refusal the spec never promised.

The implementer had an easy way out at GREEN: make `ApplicationTitle` refuse before trimming, or
special-case newlines, and watch the test go green. That would have bent the domain to fit a wrong
test, the very failure red-first exists to prevent. Instead it **reported the conflict**, and the
correction landed in its own commit (`a437aca`): an **interior** newline, `marker + "\nx"`, which
trimming can't remove. The assertions didn't change, the tests stayed red against the skeleton, and
GREEN then edited no test. Same rule as always: **when a test and the spec disagree, fix one of them
on purpose, in the open, and never in the commit that makes it pass.**

### Smaller ones

- **An `EXPLAIN` that "failed" correctly.** The board-query test asked PostgreSQL to prove it would
  use the new index. With only one user's rows in the table, it chose a sequential scan, and it was
  right: when every row matches, reading the table is cheaper than the index. The test now seeds
  other users' rows first, so the predicate is actually selective.
- **`make test file=…` on a lone integration file** can die at collection with `ExportJob has no
  attribute '_id'`, because the fixture that loads the mappings never runs. `k=` works. And
  `make web.test file=…` quietly ignores `file=` and runs everything.
- **Two existing tests broke on a table that didn't exist yet.** The "autogenerate produces an empty
  diff" tests compare the migrated schema to SQLAlchemy's `metadata`, so the migration's commit had
  to land the `Table` definition too, or every commit in between would be red. The plan's order was
  rearranged on purpose and the commit says so.

## The numbers

Measured at T30, at the 500-card cap:

- **Board read**: p95 **48.0 ms** (budget 150); body **330 KiB** (budget 400 KB). This is the one to
  watch: the board is deliberately unpaginated (ADR-0024 amendment (a)), and the ADR says to add
  pages if the cap rises or the payload passes 400 KB.
- **Writes**: track **17.8 ms**, move **8.4 ms**, retitle **7.6 ms**, untrack **7.5 ms**.
- **Deleting a history entry** with its card and 20 files: **22.3 ms** (budget 250).
- **Bundle**: **+4.96 kB** gzipped (budget 15), no new dependency.
- **The LLM path didn't change**: the diff of the Gemini adapter and both tailoring layers against
  `main` is empty. The board makes no LLM call and queues no task. It works with the worker stopped
  (measured in T33: a move answered 200 in 51 ms with `worker` down).
- **In the browser, at 500 cards, production bundle** (T33, after the fix below): an optimistic move
  commits in p50 **23 ms**, p95 **51.9 ms** (budget 50, so the p95 is about 2 ms over, written down
  as measured rather than rounded into a pass); first paint, commit plus layout, p50 **245 ms**,
  p95 **270 ms** (budget 300).

## `/verify` and the manual pass

### The overlap nobody tested

The optimistic-update section above describes two careful decisions: roll back **only your own
card**, and refetch only when the **last** move settles. Both were implemented correctly. The
reviewer's round 1 asked a nasty question: *would any test notice if they weren't?* It mutated the
code both ways ("restore the whole snapshot on a refusal", "refetch on every settle") and the suite
stayed green both times. Every test moved **one** card. The decisions only matter when two moves
overlap, and no test overlapped them.

That's the one MAJOR (0 CRITICAL, 9 MINOR). It's a pattern worth naming: **a rule that exists for
the concurrent case needs a concurrent test, or it's a comment.** The fix (`471ad69`) holds card B's
request open, refuses card A's with a 409 and then a 503, and checks that B stays where it was put
and that no refetch fires while B is in flight. The three mutations (M1, M2, M3) were run against it
and each went red, which is the only proof the test can tell the difference.

The nine MINORs were small and real: refusals raised by a handler were missing `Cache-Control:
no-store`; the "board full" message hard-coded *500* instead of using the server's sentence; focus
could be stolen from wherever the user was, and a refused move didn't hand it back to the card's
*Move to* control; removing or retitling a card refetched
the board while a move was still in flight (the very jump the last-settle rule prevents, by another
door; now `invalidateBoardUnlessMoving`); *Edit title* stayed clickable while its own card was
moving; and the drop target had no hook a test could find. Round 2 passed clean. The suite went
green twice in a row (4095 backend, 1137 frontend), every RED commit carries the assertion failure it
recorded, and no GREEN commit touched a test. The two times a RED test itself was wrong
(`a437aca`, `ead86c4`), the correction got its own commit.

### A thousand renders to move one card

AC-44 says a move should show on screen within 50 ms at the 500-card cap. No unit test can check
that: jsdom has no layout, no paint and no real clock. So T33 measured it in Chromium, on the
**production** bundle, with 500 cards. **p50 162 ms, p95 179 ms.** Three times over budget.

First question: is it the network? Hold the `PUT` for two full seconds and measure again: still about
135 ms. The server wasn't even involved yet. It was all React. A temporary render counter gave the
answer: one move re-rendered **every card on the board**, all 500, *twice* (1000 renders), and then
500 more when the move settled.

There were two causes. The small one was ordinary: `BoardCard` wasn't wrapped in `memo`, and each
card got fresh inline callbacks and objects on every render, so even a memoized card would have
seen "new props" every time. The big one was hiding inside TanStack Query.

TanStack has a feature called **structural sharing**. When new data arrives, it compares it with the
old and keeps the old objects wherever nothing changed, so `memo` can skip them. It's a great
feature. But for arrays it compares **by position**: item 0 with item 0, item 1 with item 1. Picture
a theatre where the ushers check tickets by seat number, not by face. One person in row 3 stands up
and moves to row 9, everyone behind them shuffles one seat along, and the usher, walking the rows
with his seat-number list, decides that everyone from row 3 onwards is a stranger and checks every
ticket again. Moving one card re-sorts the board, so every card after it shifted position and came
back as a "new" object, and `memo` dutifully re-rendered all of them.

The fix (`54fae03`) tells the board query to recognise cards by face: a `structuralSharing`
function, `shareCardsById`, keeps each unchanged card's object across optimistic edits and
refetches. Add `memo(BoardCard)`, callbacks that take a card id and are created once, cached drag
props, and constant "removal" states. Result: **2 renders per move and 1 on settle**, instead of
1000 and 500. The move commits in p50 **23 ms**. The p95 is **51.9 ms**, about 2 ms over the
budget. It's written down as exactly that, not rounded into a pass.

### The stopwatch that slept

Measuring this nearly went wrong in a sneaky way. The usual trick for timing "until the browser
painted" is `requestAnimationFrame`. The first numbers for the board's first paint came out at about
**1.8 seconds**, absurdly slow, even though the page reported `visibilityState: visible`.

It turned out the browser window was **covered by other windows** on the desktop. Chromium throttles
`requestAnimationFrame` to about once a second for an occluded window, and it does this *without*
changing `visibilityState`. So the stopwatch was mostly measuring how long Chromium let it sleep.
The fix was to stop asking the browser "tell me when you paint" and instead watch for the DOM to
change (a `MutationObserver` fires at commit), then force the browser to do its style and layout work
right there (read `offsetHeight`) and time that too. Commit + layout at 500 cards: p50 **245 ms**,
p95 **270 ms**, inside the 300 ms budget. (The dev build gave 640–730 ms for the same thing, which
tells you nothing about production: development React does a lot of extra checking on purpose.)

The general lesson: **before you trust a timing, check what the clock itself is doing.** That's
1.6's event-loop lesson again, one floor up: the measurement can be blind to the thing it's
measuring.

### Sixteen pixels

Adding a *Board* link to the header made the signed-in navigation 16 px wider than a 360 px phone
screen, once the scrollbar took its share: `scrollWidth` 361 against a `clientWidth` of 345. Every
page that scrolled had a little sideways wobble. No test looks at pixel widths at 360 px; a person
dragging a window narrow does. The nav now wraps (`c1ac844`).

### The drag that grabbed the wrong card

This one is a good detective story, because the suspect was innocent. Dragging the **first** of two
cards in a column moved the **second** one. Three times out of three. That looks like a serious bug:
the board moving someone's application to the wrong column.

But a stepwise drag, moving the mouse by hand in small steps, moved the right card every time. So
what was different? Playwright's `dragTo` presses the mouse on card A, and **then** scrolls the page
(about 191 px here) to bring the tall target column into view. Chromium starts an HTML5 drag from
wherever the pointer is when the drag actually begins, and after that scroll the pointer was sitting
on card B. The robot's hand slipped; the app did what it was told.

The lesson: **verify the harness's gesture before you blame the app.** If the "user" is a script, the
script is a suspect too. Real Firefox drag wasn't exercised in this pass (the harness only had
Chromium), and that's written down rather than assumed.

### The 500 that the seed caused

Near the end, deleting the test account failed with a 500. Panic for a second: account erasure is
the most important delete in the product. But the culprit was the **seed script**, which had put
`file_key = 't33/<uuid>'` into a saved CV row to save time. The domain's `FileRef` type has a strict
grammar for file keys, and it refuses that one when the row is loaded. Real uploads can never
produce such a key. Repaired by id, the deletion answered 204 and every row was gone: user, cards,
runs, postings, CVs, logins.

The lesson is short: **seed data has to obey the same rules as real data.** Build it with the
domain's own value objects, or you're testing your shortcut instead of your code.

### The rest of the walk

Everything else behaved: register and confirm through Mailpit; two real Gemini runs (the second
about 5.1 s end to end); *Add to board* from the run page and from history; a drag sending exactly
`{"stage":"applied","version":1}`; a keyboard move with focus following the card and the live region
saying *"Moved … to Offer."*; a second tab winning a race and the stale tab getting the 409 and the
message *"This application changed in another tab — your board is up to date."*; *CV deleted* on the
cards after the saved CV went; a history delete taking its card; a removed card leaving its history
entry. Afterwards, 16 997 log lines from api, worker, beat and nginx were searched for the email, the
card titles, the posting text, the CV's filename and its body: **zero hits**. And because a search
that finds nothing proves nothing on its own, the positive controls were checked too: the user id
appeared 100 times and there were 90 tracking event lines, so the logs were really being read.

## The common thread, a fifteenth time

2.5 said *make the dangerous state impossible instead of guarding it*, and 3.1 leans on that twice:
no guest column means no purge can reach a card, and no sibling import means the domain can't grow a
dependency on tailoring by accident. But the slice's own lesson is about **asking the right
question before writing the first line**. *Whose fact is this?* put the board in its own context.
*What does the user's life actually allow?* made the machine permissive. *Who can't use a drag?* made
the select the real control. *What does the database actually receive?* caught a lock that was
stronger than its name. Each question took a minute, and each would have cost a slice to answer the
other way round.

`/verify` added one more question, and it's the one that found the most: *how would I know?* A
rollback rule nobody overlapped, a render budget only a browser can see, a stopwatch that slept, a
robot's hand that slipped. In every case the code or the claim looked fine until something checked
it in the conditions it was written for.

## What's next

- **The PR for 3.1**, then its release. Firefox drag is still unexercised, and AC-44's p95 sits
  about 2 ms over its budget; both are written down.
- **Owned and written down:** 2.3's posting lock still renders `FOR NO KEY UPDATE`; the
  `__Host-tc_guest` cookie becomes its own small security slice before 3.2 merges (OQ-14); Phase 1's
  gate is still unrecorded and production's purge is still off (OQ-15).
- **Then 3.2**: a small set of PDF layout templates, chosen rather than a layout engine.

---

# The `__Host-` slice — the cookie, or: who else can write on your door?

This is the smallest slice in the project so far, and it closes a hole that had been open since the
very first one. It is a cookie rename. It also teaches more per line of diff than anything since 1.6.

## The hole

Since slice 1.1, a guest's workspace has been named by a cookie called `tc_guest`. ADR-0010 made it
host-only (no `Domain` attribute), so the browser never *sends* it to a sibling site like
`blog.samolit.com`. That sounds like isolation, and it is half of it.

The other half is who may **write** it. Cookies are older than the same-origin policy and much
looser: any page on `anything.samolit.com` may set a cookie with `Domain=samolit.com`, and the
browser will then send that cookie to `cv.samolit.com` too, right beside our own. So an attacker
with a foothold on any sibling host (an XSS on a marketing page is plenty) can plant
`tc_guest=<a session the attacker owns>` in your browser. You arrive, upload your CV, and it lands
in *their* guest workspace, which they can open with the same token. That is **session fixation**:
the attacker doesn't steal your key, they hand you theirs before you lock the door.

The analogy that sticks: host-only stops your mail being delivered next door. It does nothing about
next door taping a fake key under your mat.

2.4's review wrote the finding down (ADR-0010 (b)) and gave it a trigger. 3.1's owner turned the
trigger into a merge order: this slice lands before 3.2.

## The fix is one word long

Browsers give a name prefix a meaning. A cookie whose name starts with **`__Host-`** is accepted
only if it is `Secure`, has `Path=/`, and has **no** `Domain`. So it can only have been set by this
exact host, over a secure origin, and no sibling can ever write it. The rename *is* the security
control: `__Host-tc_guest`.

## The interesting part: how to cross over

On release day there are live guests holding `tc_guest`. Three ways to treat them:

1. **Read both names for a day, then drop the old one.** Kind to the guests, and it keeps the hole
   exactly as wide as before for that whole day, because a planted `tc_guest` still works.
2. **Read the old one only to migrate it**: see `tc_guest`, re-issue it as `__Host-tc_guest`, clear
   the old. This sounds clever and is the worst option. It **launders** a planted cookie: the attacker's
   token goes in under the weak name and comes out under the strong one, now protected by the very
   prefix meant to stop it. And the server can't clean up after it either: a request's `Cookie`
   header carries only names and values, so the server can't see which `Domain` or `Path` the
   planted cookie used, and the sibling can simply plant it again.
3. **Hard cut.** From release on, `tc_guest` means nothing. A guest mid-session loses a workspace
   that was going to be deleted within 24 hours anyway.

We chose 3. The lesson generalises: **a migration path is also an attack path.** Any code that
upgrades an old credential into a new one has to ask who else could have written the old one.

## A test can't fail on a rename it imports

Most existing tests said `COOKIE_NAME`, the constant. Change the constant and they follow it
happily, so they can never catch "we renamed it to the wrong thing" or "we forgot". The RED tests
spell the literal `"__Host-tc_guest"`. That's the same idea as asserting a URL path as a string
rather than building it from the router: **a test that computes its expectation from the code under
test agrees with the code by construction.**

## The jar that kept the cookie and never returned it

`__Host-` forces `Secure` in every environment, including tests, which run over plain HTTP. httpx's
cookie jar does something sneaky with that: it **stores** a `Secure` cookie set over `http://` and
then silently never sends it back. No error. The second request just looks like a stranger. The
planner measured this in the container before believing it, and switching every test client to
`https://testserver` was its own commit (green on the old code, because a non-`Secure` cookie travels
over https too). The positive control: undo that switch on the finished code and **186 tests go
red**. A switch you can't show mattering is a switch you can't show is needed.

## What about dev on `http://localhost:8080`?

`Secure` sounds like it should break local development over plain HTTP. It doesn't, because
browsers treat `localhost` and `127.0.0.1` as **secure contexts**. We didn't assume that: a probe in
Chromium 145 set and read `__Host-` cookies on three dev origins, then a full guest → tailor →
register → claim walk watched the real cookie appear, survive a reload, and vanish at the claim.
Then a hand-planted `tc_guest` beside a fresh `__Host-tc_guest`: only the prefixed session's work
showed. Firefox wasn't available to the harness, which is written down rather than assumed.

## The sibling we left for later

Planning this found the same weakness in `tc_refresh`, and it's nastier: a planted refresh cookie
signs *you* into *the attacker's account*, and everything you upload is theirs to read.
`SameSite=Strict` doesn't help, because the cookie is genuinely set for our host. The fix is the same
prefix, but `__Host-` demands `Path=/`, and the refresh cookie is deliberately scoped to
`/api/auth`. That's a design decision, not a rename, so it is roadmap OQ-16 with the same trigger,
not a drive-by.

## The common thread, a sixteenth time

Ask **who else can write this**, not just who can read it. The cookie was safe to read and open to
write; a migration that looked kind was a laundering service; a test that imported its expectation
could never disagree. The smallest diff in the project, and three questions worth keeping.

---

# Slice 3.2 — the wardrobe, or: is this the same request?

Since 1.5, every PDF TailorCraft made looked the same: one sensible sans-serif stylesheet, take it or
leave it. That's fine until a user applies to a law firm and a design studio in the same week. 3.2
gives a PDF export a **layout**: *Classic* (clean and familiar — it's 1.5's stylesheet, moved over
byte for byte), *Modern* (an accent rule, a bit more compact) or *Formal* (serif, centred name).
Three outfits for the same body of text. You pick one in a small radio group above the export
buttons, each with a thumbnail, and the PDF comes out dressed accordingly.

It's deliberately small. The Constitution says *no layout designer*, and this isn't one: three
stylesheets someone wrote and checked in, not a font picker and a colour wheel. It ships on
`feature/export-pdf-layout-templates` as **4385 backend and 1196 frontend tests**, one new ADR
(0030), two amended ones (0016, 0017), one migration (`b10d1c777b0a`) and nothing new on the box: no
package, container, queue, volume, beat entry or setting. As of this writing it is **implemented,
not yet verified**, and its PR waits on purpose: the `__Host-tc_guest` cookie fix (3.1's carried
security item) must merge to `main` first. That ordering is AC-44, and the owner chose it at
approval.

## A closed set, in three places, pinned in all three

The interesting design question wasn't the CSS. It was: *what is a layout, to the code?*

The answer is a **closed set**: `LayoutTemplate`, a `StrEnum` in `domain/export` with exactly three
members. Not a free string, not a setting, not a row in a `layouts` table an admin could edit. A
closed set is the cheapest thing in programming to reason about: every `match` over it can be
checked for completeness (`assert_never`), and no value you've never seen can arrive.

But the set has to exist in three places, and that's where closed sets usually rot:

1. **The domain** — `LayoutTemplate`, the member order being the display order.
2. **The renderer** — `infrastructure/export/layouts.py`, one stylesheet constant per member and a
   `stylesheet_for` that maps one to the other. The port speaks `LayoutTemplate`; CSS never crosses
   it. The domain knows *that* a PDF can look Formal, never *how*.
3. **The browser** — `web/src/features/export/layouts.ts`, the ids, names, descriptions and
   preview images.

Three copies of one list is a classic way to ship a button that sends a value the server has never
heard of. The cure here isn't a catalogue endpoint (an extra request to fetch a list that changes
once a year). It's **a pin on each side**: a Python test that knows the exact members and their
order, and a TypeScript test that knows the same and names the Python file it mirrors. Change one
without the other and something goes red with a sentence telling you where to look. It's the same
idea as a ship's manifest checked at both ports: nobody trusts the cargo to stay the same by itself.

One more rule rides on the enum's docstring: **a member is never deleted, only retired.** Old export
rows still say `formal`, and a row that can't load is worse than a layout nobody can choose any more.

## Is this the same request? Is this file out of date?

Since 1.5, an export has answered two questions, and before this slice they happened to have
almost the same answer:

- **"Is this the same request?"** — if you click *PDF* twice, you get the job you already have, not
  a second render. That's the idempotency key: (run, document, format, run version).
- **"Is this file out of date?"** — if you edit the CV after exporting, the old PDF is *stale* and
  the button says so. That's a comparison of the job's run version with the run's current one.

A layout pulls them apart, and the slice is mostly about noticing that. Ask for *Modern* after
*Classic* and it is clearly **not the same request**: the key gains the layout. But is the Classic
PDF now **out of date**? No. Nothing about the CV changed; it's the same text in a different outfit.
So staleness stays exactly what it was, `run_version` alone. Switch layouts and nothing goes stale;
edit the CV and **every** layout goes stale at once.

It's the difference between "did you already order this?" and "is the milk you bought still good?".
Ordering oat milk doesn't spoil the cow's milk in your fridge.

The key comparison is `IS NOT DISTINCT FROM`, not `=`, because a DOCX has no layout (`NULL`) and in
SQL `NULL = NULL` is not true. Plain `=` would have quietly stopped DOCX idempotency from working;
the null-safe comparison keeps 1.5's behaviour byte for byte. And the caps (40 jobs per guest
session, 20 per user run) count **every** layout. A layout is a new key, not a new budget.

## The invariant, held twice

*A PDF has a layout; nothing else does.* That rule lives in two places on purpose.

The **aggregate** holds it: `ExportJob.request` refuses a PDF with no layout
(`LayoutTemplateRequired`) and a DOCX with one (`LayoutTemplateNotApplicable`, which reaches the
user as a 422), both *before* the object exists. And the **database** holds it:
`ck_export_job_layout_template_only_for_pdf`, a CHECK that pairs the column with the format.

Why both? Because they guard against different things. The aggregate guards the code path every
request takes. The CHECK guards everything else: a raw-SQL seed, a hand-run fix on the box, a future
migration, a test that builds a row by hand. Belt and braces — and, as you'll see, the braces were
the ones that caught something first.

The default, Classic, is also a deliberate non-decision: it's `DEFAULT_LAYOUT_TEMPLATE` in the
domain, applied by the use case, and **never a setting**. A setting is something one box can have
different from another, and nobody wants production's PDFs to look different from dev's because of
an environment variable.

## The picker remembers nothing, and still remembers

On the frontend, the choice is a native radio group, `LayoutPicker`, with a thumbnail per layout.
Arrow keys work because it's a real `<fieldset>` of real radios, not divs pretending.

Where does the choice live? Not in `localStorage`, not on the server, not in the URL. It's lifted to
`RunPage` (which, it was checked, survives switching between the CV and cover-letter tabs, so both
tabs share one choice) and is **stored nowhere**. Yet when you come back to a run, the picker
already shows the layout you used last. How? It's **derived**: the pre-selection is the layout of
the run's newest PDF job, else Classic. The server already knows what you exported; copying that into
browser storage would just make a second copy that could disagree with the first. That's the
codebase's React rule ("server state is never copied into `useState`") applied to a preference.

The thumbnails are real: `make layout.previews` renders a **synthetic** CV (no real person's data)
through the real renderer, rasterises page one in a throwaway container and commits three small WebP
files plus a manifest of each stylesheet's SHA-256. A test goes red if a stylesheet changes and its
preview doesn't, so a picture can never quietly lie about the PDF you'll get.

## War stories

### The crash only the whole corpus could find

The Modern layout wanted en-dash bullets instead of dots. The textbook CSS for that is
`li::marker { content: "– "; }`. It looked fine in the head of whoever wrote it. Then T13 rendered
**every document in the test corpus in every layout** and WeasyPrint 70 died on the first `<ul>` it
met:

```
TypeError: min-content width for TextBox not handled yet
```

Not a refused rule, not a warning: a crash inside the layout engine, in the worker, which 1.5's
`except Exception` floor would have turned into a failed export saying `render_error` and nothing
else. A unit test with one paragraph and no list would never have met it. The fix is the older,
plainer spelling, `list-style-type: "\2013  "` (a string value), which WeasyPrint supports fully.
**Render the whole corpus, in every variant, through the real library** — the cheap fixture is the
one that has no lists.

Two smaller surprises came from reading the PDFs back. Formal's `small-caps` and `text-transform`
change the **case of the text you extract** from the PDF, so "does the name appear?" must compare
case-insensitively. And WeasyPrint writes embedded font names hyphenated (`Liberation-Serif-Bold`),
not as CSS spells them (`Liberation Serif`). The test that proves Formal really embeds a serif font
now tolerates both, and a mutation (Formal switched to sans) turned exactly the two Formal cells red.

### The CHECK that broke 198 tests

The plan had a rule from 2.3: **a migration lands before its mapping**, because a mapped column the
table doesn't have breaks every load. So T11 (migration) was supposed to land, green, before T12
(mapping).

It couldn't. The migration adds a nullable column *and* the CHECK. Until the mapping writes the
column, every PDF the ORM inserts leaves it `NULL`, and the CHECK, doing its job perfectly, refuses
every one of them. **198 failures.** There was no order in which T11 alone was green. 2.3's rule is
true for a bare nullable column; it stops being true the moment a constraint demands that the
mapping fill it. So T11 and T12 became one commit (`37c7424`), and the commit body says why — the
codebase's rule is to reorder on purpose and say so, never to commit something red and hope.

(The task list had also predicted that two raw-SQL seeds would need the column. One did; the other
turned out to insert a Markdown row, which the CHECK correctly leaves alone. Read the seed, not the
prediction.)

### Two tests that argued with the spec

T8's RED included two cap tests: fill a user's run to the 20-job cap, then ask for another PDF in
every layout and expect `TooManyExportJobs`. They went red, as REDs should. But the reason was
wrong. The seed filled the cap with jobs on the very layout the loop then asked for, and the spec's
order says the **idempotent lookup comes before the cap**: asking for a job you already have
correctly returns it, cap or no cap. The tests were demanding a refusal the spec forbids.

The fix (`cc1bd0e`) seeds the cap with cover-letter PDFs across every layout, so no CV request can
match an existing key and only the cap can answer. Same meaning ("the cap counts every layout"), in
its own commit, before GREEN, so GREEN still edited no test. It's 3.1's lesson again from the other
side: **a RED test is a claim about the spec, and it can be wrong.**

### Five tests that clicked too early

T24's frontend tests found the PDF button with `findByRole` and clicked it. Nothing was sent. The
spec itself (AC-32) says the buttons exist but are **disabled** while the export list loads, so they
don't jump around. `findByRole` happily resolves on a disabled button, the test clicked it at once,
and a disabled button does nothing. The tests were racing the loading state they were meant to
respect. A small `enabledButton()` helper (find it, then wait until it's enabled) fixed five tests
in their own commit (`6cf4628`). 1.5's export tests had written down the same trap; it's the kind
that needs writing down more than once.

### Vite, helpfully, inlined the pictures

The previews are about 2 KB each. Vite's default `assetsInlineLimit` is 4 KB: anything smaller is
turned into a `data:` URI and **baked into the JavaScript bundle**. So the three thumbnails, meant
to be separate, cacheable, lazily-loaded files, were silently riding in the main chunk that every
page downloads. No error, no warning; the bundle was just a bit bigger than it should be. One line in
`vite.config.ts` keeps `.webp` out of inlining, and AC-38's test now asserts the images come out as
hashed files. The main bundle grew **+0.88 kB** gzipped in the end (budget 3).

## The numbers

Measured at T27 in the **production image** (its own tag, not the dev one), n = 40 per cell:

- **Render p95** per layout × document: Classic 98 / 80 ms (CV / letter), Modern 93 / 82, Formal
  105 / 82. Budget 1 000 ms and ≤ 2 × Classic; the worst ratio is **1.07**.
- **A 20 000-character CV** (19–23 pages): p95 759 / 771 / 807 ms (budget 5 s).
- **File sizes**: 10–14 KB for the fixture, 36–49 KB for the 20k CV (budget 200 KB).
- **`POST` → `ready`**: p95 **178 ms** (budget 10 s) — on the dev worker, written down as such.
- **Bundle**: **+0.88 kB** gzipped.
- **Production** (T28, read-only): `export_job` held **3 rows, 2 of them PDFs**, so the back-fill
  and `ADD CONSTRAINT` are milliseconds and the revision didn't need splitting.

## The common thread, a sixteenth time

3.1 asked *whose fact is it?* 3.2 asks a cousin: **which question is this code answering?** "Same
request?" and "out of date?" had lived in one line of thought for two years because they used to
agree. A new dimension (the layout) made them disagree, and the right design kept them apart:
widen one, leave the other alone. Most "small feature, surprisingly fiddly" moments are two
questions that used to have the same answer.

And the bugs share a shape too: **the default that does the wrong thing quietly.** Vite inlines small
files by default. `findByRole` resolves on disabled buttons by default. `=` treats `NULL` as unknown
by default. A one-paragraph fixture has no list by default. None of them is a bug in the tool; each
is a sensible default that was wrong *here*, and the only way to see it was to look at what really
happened (the bundle, the request, the rows, the whole corpus) rather than what should have.

## What's next

- **The `__Host-tc_guest` slice merges first** (AC-44), then 3.2's `/verify` and a manual pass on
  `:8080` with real Gemini: every layout opened by eye against its thumbnail, a layout switched
  mid-render, an edit staling every layout at once.
- **Carried for `/verify`:** the account 429 on export requests has no `no-store` (it's raised in
  the shared handler, not through `translate`); T14's migration tests were not mutation-tested.
- **Then 3.3**: rate-limit and retry feedback the user can actually see.

---

# Slice 3.3 — the honest "not yet", or: when can I try again?

## What the user sees now

Before this slice, three different things in TailorCraft said "no" and all of them were vague about
it. Our own rate limiter answered *"a few minutes"* when the truth could be fifty-nine. Gemini
being busy produced *"Give it a minute"* next to a *Try again* button that was enabled at once. And
when the network wobbled, the run page silently retried three times and then announced *lost
contact*, so the user saw nothing, nothing, nothing, then failure.

Now every "no" carries its horizon. A refused button stays disabled and says *"You can try again at
16:01"* (or *"in 45 seconds"* when it's close), then quietly comes back with *"You can try again
now."* After Gemini says busy, *Try again* waits 60 seconds. And while the run page is retrying it
says so: *"Connection trouble — trying again (attempt 2 of 4). Your run is still working."*

## The roadmap said "exponential backoff". The code had four kinds of retry, and none of them was it

The brief was one line: *rate-limit / retry UI feedback with exponential backoff surfaced to the
user*. The planner read the code first and found four mechanisms, none of them exponential where the
brief assumed. Our limiter uses fixed one-hour windows. The worker retries Gemini once, a fixed
second later, and is done before the screen could show it. The only real exponential backoff in the
system was TanStack Query's 1-2-4 second retry on the status polls, and nobody could see it.

So the slice didn't invent a backoff. It **surfaced the one that exists** and was honest about the
rest. ADR-0031 says it in its title: *a refusal is surfaced with its horizon; reads retry, writes
hold.*

## Reads retry, writes hold

This is the rule worth stealing. A **read** (asking "is my run done?") is safe to repeat, so it
retries by itself and the UI says it's doing so. A **write** (start a run, export a PDF, log in)
might cost money or change something, so after a refusal it **waits for the user**. The button comes
back; it never clicks itself.

The tempting alternative was the one every HTTP client library offers: retry the refused request
automatically after `Retry-After`. It sounds helpful. But picture someone who started a run, got
refused, gave up and opened another tab. An hour later the first tab quietly fires a paid Gemini
call they no longer want. This product's oldest rule is that a user who can't tell "still working"
from "failed" refreshes and pays twice; an invisible retry is the same blur in a new costume.

There is exactly one named exception: autosave. It already retried after a 429, and that's fine,
because every save carries the document's version. A repeat can be refused, but it can never land
twice, and it costs nothing. A test now scans every `useMutation` in the codebase and fails if any
other one grows a `retry` option. Adding `retry: 1` to the tailoring request turned it red at once.

## Where does a deadline live in React?

This was the slice's learning question. A 429 tells you "come back in 120 seconds". Where do you
keep that?

- **A global store?** It would have to know which buttons share a budget, and only the server knows
  that. The client would be guessing, a second authority that drifts.
- **The TanStack cache?** It isn't server state; it's a fact about one response.
- **`useEffect` copying the error into state?** That's the anti-pattern React's own docs warn about.

The answer is boring and correct: keep `(error, whenItArrived)` in the component, update it **during
render** when the error object changes (React's documented "adjusting state when a prop changes"
pattern), and derive everything else. The only effect is the clock tick, because time really is
something outside React. That's `useErrorHold`, and it replaced a private copy the claim button had
grown on its own in 2.4.

## War stories

### Four tests that were wrong, and one rule that kept them honest

The cycle here is strict: tests are written first and must fail, then the code makes them pass, and
**the commit that makes them pass may not edit a test**. That rule is what makes the next four stories
worth telling. Each time the implementer said "this test is wrong", it couldn't just bend it. The
test had to be corrected in its own commit, re-checked against the spec, and shown to still fail
against the old code.

- **The clock that ran 80 ms fast** (`148f4e1`). A test helper advanced the fake clock 80 ms every
  time it "settled" the page. So the check "still disabled 1 ms before the deadline" actually ran
  80-160 ms *after* the deadline, when the spec says the button must already be enabled. The app was
  right; the test was measuring at the wrong moment.
- **The millisecond TanStack keeps** (`60fba47`). TanStack tells components about new data through
  `setTimeout(0)`. Under Vitest's fake timers, a zero-delay timer created inside a tick lands at
  **+1 ms**. So a poll that failed at 1000 ms rendered at 1001, and the test looked at 1000. One
  `advance(1)` instead of `advance(0)`. It also explained a scary-looking side observation ("a 404
  leaves the run stuck on working"): it wasn't stuck, it was one millisecond from updating.
- **Two Export again buttons** (`a8b626f`). The test gave Word a 503 to prove only PDF was held, and
  1.5's own rule shows *Export again* on a 503 too. So "find the Export again button" found two.
- **Old tests stating old copy** (`a8b626f`, `ae4c970`). Several 1.x and 2.x tests asserted *"try
  again in a few minutes"*, the very sentence this slice exists to replace. Updating them is the spec
  superseding an old row, so each correction names the AC that superseded it.

### "HH:MM" and the 10:16 PM problem

The spec said the wait reads *"at HH:MM"*. The jsdom test environment is en-US, so the real output
was *"at 10:16 PM"* and the anchored tests failed. The quick fix was to force 24-hour time. But the
same spec says the time is shown **in the browser's locale**, which is the entire reason the
function takes a locale parameter. Forcing `h23` would have made the tests pass by telling an
American user the time in a format their own clock doesn't use. The tests were loosened instead
(`\d{1,2}:\d{2}` with an optional AM/PM), and the pure function's own tests still pin `en-GB` so its
exact output stays checked. **When a test and the spec's intent disagree, read the whole sentence of
the spec, not the example in it.**

### The nginx page that pretended to be your Wi-Fi

When the api container restarts, nginx answers with an HTML 502 page. The client did
`response.json()` on it, got a `SyntaxError`, and the UI said *"check your connection"*: blaming the
user's network for our own restart. A single `errorFrom()` helper now reads every refused body for
both request paths, so an HTML or empty error becomes a proper `ApiError` with its status.

### 183 bytes over

The bundle budget was +2 kB gzipped. The measurement was **+2.18 kB**: twelve surfaces changed, each
with a few new sentences. The owner amended the budget to 2.5 kB and recorded the overshoot as
measured, the same way 3.1 recorded a 2 ms overshoot. A budget's job is to make the cost visible and
the decision deliberate, not to be met at any price.

## The numbers

- **Run-detail `GET` p95**: within **0.08 ms** of `main` (n = 200, three interleaved rounds). The new
  field is one `match`.
- **Bundle**: +2.18 kB gzipped (budget amended to 2.5).
- **Untouched, proven by `git diff`**: the domain, the application layer, the LLM adapter, the rate
  limiter, settings and migrations. No migration, no new setting.
- **Tests**: 4454 backend, 1325 frontend.

## The common thread

3.2 asked *which question is this code answering?* 3.3 asks *who is allowed to try again?* The
answer splits cleanly: the machine may repeat a question, and only the person may repeat a request.
Almost every design choice in the slice follows from that sentence, and so did most of the tests.

## What's next

- **`/verify`**, carrying two findings from the manual pass: after a hold ends, the old *"…at 16:01"*
  alert still sits beside *"You can try again now."*; and in dev, `up -d api` alone leaves nginx
  pointing at the old container (502 until `restart nginx`), which is older than this slice.
- **Watch** the share of runs failing `llm_rate_limited` (the trigger for a growing cooldown), and
  complaints about long waits (the trigger for revisiting the hourly limits).

---

# Slice 4.1 — a door that looks like a wall

## What the user sees now

Almost nothing, and that is the point. A normal account sees exactly what it saw yesterday, plus
one honest sentence near the CV upload: the people who run the site can read what you store.
An **admin** sees one more link in the header, *Admin*, between Board and Account, and behind it a
page that says *Nothing to manage here yet.* Phase 4 fills that page. 4.1 builds the door and the
lock, and makes sure everyone without a key sees a plain wall.

You become an admin in exactly one way: someone with a shell on the box runs
`python -m tailorcraft.cli grant-role --user-id <uuid>`. There is no button for it and no endpoint
for it. The most dangerous write in the system is also the hardest one to reach.

## Role-as-row, not role-as-claim

The tempting design puts `"role": "admin"` into the access token. Every request then knows the
role for free, with no database read. It's fast, and it's the design in half the tutorials online.

The trouble shows up the day you **revoke** someone. A token is a signed promise that lasts 15
minutes, and you can't take a promise back. The demoted admin keeps admin powers until it expires.
For a hotel, that's like the front desk changing a guest's room but letting the old key card keep
working until checkout.

So the role is a column on `identity_user`, and every `/api/admin/*` request reads it. That costs
one primary-key lookup, measured at a p95 of **under 3 ms**. In return, a revoke works on the very
next request and signs nobody out. The token still carries its five claims and nothing else, and a
test decodes a real token to prove it.

## Why the 404 is Starlette's and not ours

A non-admin who visits `/api/admin/access` gets a 404, not a 403. A 403 says "this exists, and it's
not for you," which is information. A 404 says nothing.

But *which* 404? The app has its own error envelope, `{"error": {"code": …}}`, and
every other refusal uses it. Use it here and the 404 is subtly different from the one a typo
produces (`{"detail":"Not Found"}`, which comes straight from the router). A curious user comparing
the two would see that one of them is a real place. So `require_admin` raises **Starlette's**
`HTTPException(404)`, which FastAPI renders exactly like an unmatched route. It's the one raise in
the codebase that skips the envelope, and it has a comment saying so, because the first tidy-minded
refactor would otherwise "fix" it.

The test for this doesn't compare against a string literal. It sends two real requests, one to
`/api/admin/access` as a plain user and one to `/api/admin/no-such-route`, and asserts that the bytes
and headers match. A literal would only prove that the code agrees with the test author's belief.
Comparing against the router itself proves the thing that matters: nobody can tell the two apart.
Mutation 1 (swap in FastAPI's own `HTTPException`) turned exactly that test red.

The honest residue is recorded in ADR-0032. Without a bearer you get a 401, and a wrong method
gets routing's 405. Both tell a determined prober that *something* lives under `/api/admin`. That
was accepted on purpose rather than bought back with a second, bigger lie.

## The first code split

`/admin` is the first page in the app that is downloaded **only when you go there**:
`lazy(() => import('./AdminPage'))`. Ninety-nine visitors in a hundred will never see it, so it
shouldn't be in their bundle. It builds as its own 0.81 kB chunk, and the main bundle grew by
1.24 kB for the route, the link and the fallback.

One import nearly undid it. The route and its fallback live in the main bundle, and they needed a
couple of strings from `adminCopy.ts`. Importing that file would have pulled *all* the admin copy
into the main chunk. The fix was a tiny `lazyCopy.ts` holding only what the main bundle needs, and
the proof is a grep: `Nothing to manage here yet` appears 0 times in `index-*.js`.

Code splitting also brings a new way to fail. A tab opened before a deploy asks for a chunk whose
hashed name no longer exists. `LazyBoundary`, an old-fashioned class component (React 19 still
has no hook for error boundaries), catches the failed import. Instead of a blank page it says
*Couldn't load this page. Reload to get the latest version.* The manual pass reproduced it: build,
open the tab, rebuild, click. It got the Reload view, and Reload brought up the shell.

## War stories

**The spy that watched the wrong door.** A test wanted to prove the admin handler never *runs* for a
plain user, so it wrapped `route.dependant.call`. Its own positive control failed: the spy saw
nothing even when the admin got a 204. FastAPI 0.141 doesn't serve the `APIRoute` you register. It
builds a fresh "effective" copy from `route.endpoint` and serves that, so the patched object was a
museum exhibit. The implementer found it, said so, and didn't touch the test. The correction landed
in its own commit, still red against the skeleton. Notice that the positive control is what caught
it. Without one, a broken spy reads as "the handler never ran", which is exactly what the test
hoped to see.

**The event that went to the wrong address.** The demotion test simulated "the user came back to the
tab" by dispatching `visibilitychange` on `document`. TanStack listens on `window`, and the event
doesn't bubble up to it, so nothing happened. A one-word fix: `window`.

**`undefined` is not an answer.** The access probe's 204 has no body, so the query function resolved
`undefined`. TanStack v5 treats that as a programming error, so every admin saw *Couldn't check admin
access.* The probe now returns `true`. It's a small thing, and it would have hidden every admin page
behind an error.

**F-1, the one only a human could find.** Every test was green. Then the manual pass did the
obvious thing: grant, open `/admin`, revoke, come back to the tab. The page stayed. No request was
sent at all. The app's query client turns `refetchOnWindowFocus` **off** for everything (2.1 chose
that, for good reasons). The demotion test had built its own client with TanStack's defaults, where
it is **on**. So the test was checking a different app from the one users get.

The fix went red-first, in three commits. First, the app's client moved into
`createAppQueryClient()` so a test could use the real one. Next, the test switched to it and went
red. Last, the probe got `refetchOnWindowFocus: 'always'`. It had to be `'always'`, not `true`,
because `true` still skips a refetch while the cached answer is under 30 seconds old. A mutation
proved that too: `true` turns the test red.

The lesson is worth more than the fix. **A test harness that quietly differs from production is
testing a sibling product.** This is the third time a hand-built TanStack client has bitten this
codebase (`gcTime: 0` did it twice in 2.1/2.2). The rule now is: when the behaviour depends on a
default, build the client the way the app does.

## The numbers

- **`/api/admin/access` p95**: **2.76–2.95 ms** on the production image (budget 30). `/me` is
  within 1 ms of `main`.
- **Bundle**: main +1.24 kB gzip (the budget was amended from 1.0 to 1.5 kB by the owner). Admin
  chunk 0.81 kB.
- **Mutations**: five, all recorded. The 404 swap turned 1 test red, removing the router guard 17,
  the lock swap 4, `is_admin → True` 10, and the view-order swap 1.
- **Tests**: 4566 backend, 1360 frontend. Green twice in a row.

## The common thread

3.3 asked *who may try again?* 4.1 asks *who may know?* The answers to "is this an admin?" and "does
this page exist?" were designed to be **indistinguishable** to anyone who shouldn't know. The
404 is the router's own, the role never leaves the server inside a token, and the link in the
header is only a hint. And the bug that got through was the same idea one level down: a test that
couldn't tell its own client from the real one.

## What's next

- **`/verify`**: re-walk T26's demotion step in a real browser now that F-1 is fixed. Firefox
  hasn't been exercised.
- **4.2**: the admin page gets something to manage. Its plan has to close OQ-16, the gap between
  "is this an admin?" and a destructive action taken a moment later.

# Slice 4.2 — the off switch, or: a key card that stops working mid-corridor

*Implemented 2026-10-11. Not yet verified or released: `/verify` is next, then the owner's release.*

## What the admin sees now

4.1's empty page has something on it. `/admin` is a list of accounts, newest first, with a search
box that takes any piece of an email and a *Load more* button. Click an address and you get the
account's page: its role, when it signed up, whether it is disabled and since when, and how much it
keeps (saved CVs, runs, postings, exports, board cards, active logins). Below that are three
buttons: **Disable**, **Enable**, **Erase**. Each asks before it acts.

Erase isn't new. It's `EraseAccount`, the same use case behind `erase-account` on the command line
and behind a user's own *Delete my account*. What's new is *disabled*: the account stays, its data
stays, but nobody can use it until an admin turns it back on.

## Why disable does two things

The owner's decision was short: a disabled user can't log in, their logins are revoked, and their
open tab is sent home with a message. The first two sound like one job. They aren't, and the gap
between them is the most interesting design question in the slice.

Remember how sign-in works here (2.1). A **login** is a row, the refresh-token family, and revoking
it means deleting it. But a tab doesn't show the login row on every request. It shows a 15-minute
**access token**, a signed note that says "this is user X" and nothing else. The server checks the
signature and believes it. It doesn't look anything up.

So imagine disable did only the obvious thing and deleted the logins. The user's open tab would
keep working for up to 15 minutes, still allowed to start paid tailoring runs. Then the token would
expire, the silent refresh would find no login row, and the tab would quietly fall back to *signed
out* with no reason given. The user wouldn't know they'd been disabled. They'd think the site had
logged them out and try to sign in again.

It's the hotel again, from 4.1. Deleting the logins is like cancelling the reservation at the front
desk. The guest's key card still opens the room until checkout. 4.1's answer for roles was "don't
put the role on the card". 4.2's answer is the same idea from the other side: the door reads one fact
from the front desk every time.

That's OQ-1, and the owner chose option B. **Every bearer request now reads one bit**, `disabled_at
IS NOT NULL`, with a single primary-key lookup after the signature check. A disabled account gets
**403 `account_disabled`**, not 401. A 401 would make the client try a refresh first, spend a call,
and end up on the wrong reason (`expired`). A 403 says "your credential is fine, the account isn't
allowed", and the client signs the tab out at once, tells the other tabs, and puts up *Your account
has been disabled, so you were signed out.*

What does the extra read cost? On the production image with 10 000 users: **+0.51 ms p95** on
`/me` and **+0.69 ms** on `/board`, against a budget of +2. The ADR adds one warning for the future:
if this read is ever too slow, fix the query, never add a cache. A cached "enabled" is exactly the bug
this column exists to stop.

Three smaller choices follow from the same thinking:

- **Login says "disabled" only to someone who knows the password.** A wrong password still gets
  the ordinary 401, byte for byte. Otherwise the login form would become a way to check whether an
  address belongs to a disabled account. It also keeps 2.1's timing equality between "wrong
  password" and "no such email", because the disabled check only runs after a correct verify.
- **Disable locks the user row first, then deletes the logins.** That's the lock order the
  codebase already follows (2.5: the user before any login or reset). Mutation 3 swapped the two
  statements. Four tests went red, and two of the race tests didn't just fail, they **deadlocked**
  into a 503. The rule isn't paperwork.
- **A password reset still works and doesn't re-enable.** Otherwise "forgot my password" would be a
  way out of a ban.

## A search with nothing to escape

The admin search box takes "any piece of an email". The SQL everyone writes first is
`WHERE email LIKE '%' || :term || '%'`. It looks safe, since the term is a bound parameter and
there's no injection. But inside `LIKE`, `%` and `_` are wildcards, so a search for `a_b` also
matches `axb`, and a search for `%` matches everyone. The usual fix is an escape function, and the
usual bug is an escape function that misses a case (the backslash, usually).

The directory uses `strpos(email, :term) > 0` instead. `strpos` has no wildcards. It finds a
literal substring, so `%`, `_` and `\` are just characters and there's nothing to escape and nothing
to forget. A test searches for each of the three literally, and mutation 4 (back to `LIKE`) turns it
red. The lesson isn't really about SQL: **when a tool needs careful escaping, look first for a
tool that doesn't interpret the input at all.**

The rest of the query follows the house pattern from history (2.3). It's one statement that never
selects `password_hash`, and it pages with a **keyset** on `(created_at, id)` rather than `OFFSET`,
so a user who signs up while you page doesn't push a row onto the next page twice. The base64url
cursor codec that history already had was **lifted into one shared module** rather than copied, in
its own commit, with history's tests passing unedited. With 10 000 users the list has no index and
scans all of them. That was planned (OQ-9): the scan plus a top-21 sort takes about 3 ms, and page 1
answers at **10.3 ms p95** against a budget of 100.

## Descendant routes in a lazy chunk

4.1 made `/admin` the app's first lazily loaded page. 4.2 needs pages *inside* it: the list at
`/admin` and an account at `/admin/users/:userId`. The natural React Router code is a `<Routes>`
block with `<Route>` children, and that cost **+0.69 kB gzip on the main bundle**, over the
0.5 kB budget, for three routes nobody but an admin will visit.

Why would code inside a lazy chunk grow the main bundle? React Router itself already lives in the
main bundle, and `<Routes>` JSX needs a helper, `createRoutesFromChildren`, that the main app never
used. Pulling it in from the admin chunk made the bundler put it with the rest of React Router. The
fix is to describe the same three routes as plain objects and hand them to `useRoutes`, which the
main bundle already had. The main chunk grew by **+0.20 kB** in total and the admin chunk is
**4.04 kB**. It's a small number, but it's a habit: in a lazy chunk, check what your imports drag in
*outside* it.

## War stories

**The race that never started.** AC-9 stages a disable landing mid-login, on two real database
connections. The test was red, as a RED should be, but for the wrong reason. The seed registered
its user with a private clock set to 2026-10-11, while the disable ran on the test suite's shared
clock, set to 2026-09-04. So the domain was asked to disable a user **five weeks before it existed**,
and `User.disable` refused, correctly. The race was never staged. The correction (`ab88358`) seeds on
the same clock, in its own commit, with no assertion changed. It's the time-travel version of an
old lesson: a test that shares no clock with the code it tests can be refuted by its own setup.

**"Waiting for nothing" isn't NULL.** The same race test proved the overlap by reading
`pg_stat_activity`: the login's connection should be sitting inside its open transaction, waiting.
The test expected `wait_event_type` to be empty. PostgreSQL reports an idle-in-transaction
backend as waiting on **`Client`**, because it *is* waiting, for its client's next statement.
The check now asserts the state (`idle in transaction`) and nothing more (`618af74`).

**One extra read, one broken test that wasn't broken.** When the bearer check went in, the full
suite turned one unrelated test red: the per-user save limiter, failing with `MissingGreenlet`. The
production code was fine. The cause was the test harness. Tests share one database session across
requests, wrapped in a savepoint that rolls back when a request fails. Before 4.2 the limiter's 429
came before any database read, so no savepoint was open. Now `require_user` reads the disabled bit
first, so the savepoint opens, the 429 rolls it back, and SQLAlchemy **expires every object the test
had loaded**. The test's next `run.version` was a lazy load on an async session, which fails.
Production has a fresh session per request and can't meet this.

The fix (`b1cc08f`) reads the values into locals before the requests. That edits a pre-existing
test, which AC-29 forbade ("every existing test passes unedited"). Rather than bend the rule
quietly, the owner amended it: harness-only fixes are allowed **if each one is listed**, and this is
the only one on the list.

**The search term in the logs.** This is the one no test found. The privacy-marker test (AC-27)
planted unique markers in the target's email, the search term and the cursor, ran the routes, and
checked that no **application** log record carried any of them. It passed. Then T26's manual pass
did its usual last step, a grep of every container's logs for the test accounts. No full email
appeared, but there were **2 hits** on the search term. The search is a `GET`, so the term rides in
the query string: `GET /api/admin/users?q=t26-user-k7q2xm`. Both nginx's and uvicorn's **access logs**
write the request line, query string included, by default. They aren't application log records,
so a test that captures the app's logs can't see them.

The owner chose the broad fix: **no access log records a query string, on any route.** uvicorn's
lines go through a small `logging.Filter` that cuts everything from the first `?` (`abef0a2`,
mutation-proven), and nginx logs `$uri` instead of `$request` (`f77b1d6`). A marker re-check read 0
hits in both. One gap is left and recorded: **Traefik**, which belongs to the other stack on the
box, has its own access log that nobody has looked at. That's a manual check for the release.

It's a good reminder of why the manual pass greps *everything*. The privacy test proved what it
looked at. The leak was somewhere it didn't look.

**The third copy: Sentry.** The access-log fix closed two places the search term was written down.
`/verify`'s reviewer found a third by reading the installed Sentry SDK, not our code. Its ASGI
integration copies the query string into every event's `request` block, and
`send_default_pii=False` doesn't cover it. Production has a DSN, so after release about one admin
search in ten (the trace sample rate), and every error on that route, would have sent part of a
stranger's email to a third party. Reading further turned up an older leak: the SDK also records the
query string of every **outgoing** httpx call on breadcrumbs and spans, regardless of PII settings.
The posting fetch requests a URL the user supplied, so those query strings had been reaching Sentry
since slice 1.2.

The fix (`9984003`) is one function, `strip_query_strings`, passed as **both** `before_send` and
`before_send_transaction`, because a transaction never goes through `before_send`. Forget the
second hook and the sampled traces leak while the error reports look clean. The test drives the
real SDK with a capturing transport and was proven twice by mutation. With the hooks removed it went
red on the incoming request. With only the outgoing branch removed, it went red on the httpx
breadcrumb. That second mutation matters: the first red stopped at an earlier assertion, so until
it ran, the outgoing half had never been seen failing. Left as a recorded gap: the outgoing URL's
**path** still reaches Sentry, and nginx's `error_log` still writes the full request line
(owner-accepted).

The lesson: "where does this request line get written down?" has more answers than the logs you
configured. Every library that observes requests keeps its own copy.

**A small one.** The `commit-msg` hook rejects a subject over 72 characters, but it runs after the
pre-commit hook, and that one runs the whole suite. So a 74-character subject costs about four
minutes before you find out. Count first.

## The numbers

- **Bearer check**: `/me` +0.51 ms p95, `/board` +0.69 ms (budget +2), production image, n = 200
  interleaved against `main`.
- **Admin routes** (10 000 users, p95): list page 1 10.3 ms, page 20 10.6, search for `e` (every
  row matches) 11.7, for `z` (none) 7.5, account overview 8.7 (budgets 100); disable with 50
  logins 9.8 ms (150); erase of a full account with 1 005 files 415 ms (2 000).
- **Bundle**: main +0.20 kB gzip (budget 0.5), admin chunk 4.04 kB (budget 8).
- **Mutations**: eight, all recorded. Bearer check off: 4 red. Disabled check before the locked
  re-check: 1. Login `DELETE` before the user lock: 4, plus 2 deadlocks in the race tests.
  `strpos` back to `LIKE`: 2. The target's 404 through the global 401 map: 4. Login's disabled
  branch removed: 3. Client refreshing on `account_disabled`: 1. `AdminPage` error-first again: 1.
- **Tests**: 4777 backend, 1409 frontend after the log fix; 4778 / 1410 after `/verify`'s fixes,
  green twice in a row.

## The common thread

4.1 kept the role off the token so a revoke would land on the next request. 4.2 finds the same
problem at a larger scale: a stateless token is a promise you can't take back, so anything that has to
take effect *now* has to be read *now*. And the bug that got through is a cousin of 4.1's. A test
checked the logs it captured, and the leak went to a log it didn't capture. The test was correct
about what it covered. It just didn't cover the access logs.

## What's next

- **Done**: `/verify` passed in round 2 (round 1: the Sentry MAJOR, three MINORs). Merged as PR
  #30 (`16fbe47`) and released 2026-10-11, deploy run 38161380305. Firefox still hasn't been
  exercised.
- **4.3**: user content across accounts. The admin will be able to read CVs, so the
  privacy sentence 4.1 added becomes something the code actually does.

# Slice 4.3 — the master key that is just a copy of yours

*Implemented 2026-10-12. Not yet verified or released: `/verify` is next, then the owner's release.*

## What the admin sees now

Open an account in `/admin` and, below the counts and the three buttons from 4.2, there are now
three more sections: **Saved CVs**, **History** (with *Load more*) and **Job postings** (the 20 most
recent). Click a CV and you read its extracted text. Click a run and you read both tailored
documents, download them as Markdown or text, and fetch any PDF or DOCX the user rendered, with
*older version* on the ones made before the last edit. Click a posting and you read what was pasted
or fetched. Two things can be deleted: a saved CV and a history entry, each behind a dialog that
says what goes with it.

Until now, a support question like "my cover letter came out wrong, can you look?" meant SSH,
`psql` and a hand-written `SELECT` against a table full of other people's CVs. Now it's a page, and
the page writes one log line saying who looked at what (ids only).

## The hexagon pays off

This is the slice the architecture was built for, even though nobody knew it at the time.

Here is the whole backend change, in one sentence: **eleven new routes call use cases that already
existed, with an owner taken from the URL.** No new use case. No domain change. No migration. AC-1
checks it the blunt way: `git diff main --stat` over `domain/`, `application/`, `alembic/` and the
LLM code is empty.

Think of the use cases as a bank vault with a very particular teller. The teller doesn't care who's
standing at the counter. They care about one question: "whose safe-deposit box is this, and does
the slip in your hand name that owner?" The user's app has been handing the teller a slip that says
`UserOwner(me)` since slice 2.2. The admin page walks up to the same teller with a slip that says
`UserOwner(<the user id in the path>)`. The teller runs the same check, opens the same box, and
applies the same rules: a history entry can't be deleted while its run is working (409), rows are
committed before files are unlinked, and an unlink that fails is left for the orphan sweep.

In hexagonal terms, the admin UI is a **second driving adapter** over an unchanged core. The first
adapter was the user's `/api/me/` routes. If the business rules had lived in those routers, the
admin would have needed a copy of every one, and copies drift. They didn't, so it doesn't. The
admin's "delete a history entry" isn't *like* the user's. It *is* the user's, and a race test (F-20)
proves it: admin and owner delete the same entry at the same moment on two real connections, and
one wins, one gets a 404, and the file is unlinked exactly once.

The routers did need a little rearranging. The shared handler bodies from 2.3 (`_tailoring_handlers`,
`_export_handlers`) gained a `translate=` keyword, so the admin twin can word a refusal its own way.
A few wire mappers moved out of the `/api/me/` routers into shared modules. Both refactors landed
first, on their own, with every existing test passing unedited.

## Authorization as a value

The tempting design was an `AdminOwner`: a third kind of owner that matches everything. It would
have touched every use case, every repository query and every "is this yours?" check, and each of
those would have needed a new test. It would also have made "an admin can see anything" a property
of the *data*, everywhere, forever.

Instead, authorization is split into two questions answered in two places:

1. **May this person act as an admin?** That's `require_admin`, on the router, before anything else.
2. **Is this item this user's?** That's the use case's existing equality,
   `item.owner == UserOwner(requester)`, with `requester` taken from the path.

Ownership is a value, so the admin doesn't need a special path through the domain. It just
supplies a different value. An AST scan (AC-31) makes sure only the two admin routers ever build a
`UserOwner` from a path parameter. Anywhere else, that would be a hole.

One trap was named before anyone fell in. If the user in the path doesn't exist, the use cases
raise `UserNotFound`, and the global error map turns that into **401**, which means "you're not
signed in." The admin's tab would sign itself out because the *target* was erased. So every admin
handler translates it locally to 404 `user_not_found`. Mutation 3 put the global mapping back, and
12 tests went red.

## Showing untrusted text by not rendering it

The admin now reads text that strangers wrote: CV bodies, pasted job postings, and LLM output
produced from both. Any of it could contain `<script>`, or `<img onerror=…>`, or a link that goes
somewhere bad. It's being shown to the one person in the system with the power to erase accounts.

The defence is the boring one, and that's why it works: **don't render it.** `BodyText` puts the
text in a React text node inside a `white-space: pre-wrap` block. React escapes text nodes, so
`<script>` shows up as the characters `<`, `s`, `c`… and does nothing. A posting's source URL is
shown as text, not a link. No sanitizer, no allow-list, no Markdown renderer in the admin chunk
(T15 checked: no TipTap, ProseMirror or markdown-it code in it).

Mutation 6 swapped the text node for `dangerouslySetInnerHTML`. Four tests went red, including the
security grep that looks for that name anywhere it isn't allowed.

## War stories

**The erase that forgot the details.** T14's job was to test the query cache: content lives under
the account's key, sign-out drops it, a delete refetches the lists. One test said: after 4.2's
*Erase account*, every CV text and document body for that account is gone from the cache. It
failed, and the cause wasn't in 4.3's code. It was in 4.2's.

The erase removed the account's detail key with `removeQueries({ queryKey, exact: true })`. `exact`
means *only this key*, not its children. So the account's summary went away, but every CV body,
posting text and tailored document nested under it stayed in memory for its five-minute `gcTime`.
That was harmless in 4.2, because nothing was nested under the key yet. 4.3 nested a stranger's CV
under it. It's like shredding a folder's label and leaving the folder's pages in the tray.

`qa` doesn't touch production code, so the test went in as `it.fails` with the finding in its
docblock (3.1's strict-xfail habit, in Vitest). The fix (`301c75a`) dropped `exact: true` and
removed only the marker. The lesson: **a cache removal is a statement about a tree, so decide if
you mean the leaf or the branch.** 4.2's choice was right when the tree had one leaf.

**The guard that guarded twice.** Mutation 1 was supposed to prove the firewall: remove
`require_admin` from the router and watch the tests go red. Zero went red. The code wasn't broken.
The mutation just didn't change anything, because every handler also takes `actor: AdminDep`, which
*is* `Depends(require_admin)`. Two locks on one door: take one off and the door is still locked.
That's an **equivalent mutant**, a change that can't alter behaviour, and no test can catch it.

So the question became: what does the router-level dependency buy us? A future handler that forgets
`AdminDep` would still be protected. To keep that true, AC-30(a) now pins the router's
`dependencies` list directly (1 red when removed). 4.2's `admin_users.py` has the same shape, so
the same blind spot was there all along.

**Tests that tested the harness.** Six tests, each wrong in a way that had nothing to do with the
app:

- *Fault injection that missed.* An "the database fails → 503" test injected the fault at
  `AsyncSession.execute`. But `AsyncSession.get` doesn't go through there. It reaches the sync
  `Session.execute` underneath, so repository `get`s never saw the fault. The fault moved down a
  layer, where both paths meet (`f5b461f`). It's the old rule again: inject below the floor.
- *An oracle that compared the wrong things.* AC-5 compared the admin's posting list (20 per page)
  with the user's own list at its default page size, 1. The same commit also stopped asserting the
  seed's raw string, since the domain trims text.
- *A loading test that couldn't fail.* `findByText(/^Loading/)` found the lazy route's Suspense
  fallback, which also says "Loading…" and is also a `role="status"`, before the page had rendered
  anything. The test passed against a page with no loading line at all. Now it waits until the
  page has called its item route, then looks for the page's own line inside `<main>`
  (`e7f68c2`; dropping `role="status"` now turns exactly those 3 tests red).
- *Two `<h1>`s.* "One heading per page" counted App's shell `<h1>TailorCraft</h1>` as well. Scoped
  to `<main>`.
- *The wrong way to fail a section.* A test failed one section with 403 `account_disabled`. But by
  4.2's design, that response signs the whole tab out, so the page unmounted. A 503 fails one
  section and leaves the rest working.
- *A grep that found the bundler.* AC-33 greps the admin chunk for `tiptap`. It hit, and the cause
  wasn't the editor. React's runtime happens to live in a manual chunk *named* `tiptap`, so every
  chunk imports a file with that word in its name. The fix was to grep for library identifiers, not
  the file name.

Each correction landed in its own commit, before the GREEN, with the assertion's meaning unchanged.
The pattern from 4.2 holds: when a test fails, first make sure it's testing the app.

**One edit to an old test, on the list.** 4.2's `UserPage` test fake didn't serve the three new
content lists, because they didn't exist yet. The owner allowed one listed harness edit (`ce358e4`)
rather than a quiet one. The owner also amended AC-26 so that each section has its own loading
sentence (*Loading saved CVs…*), because a plain *Loading…* collided with the page's own.

## The numbers

- **Reads** (production image, one user at every cap, n = 200 interleaved, admin p95): CV list
  13.9 ms, one 250 KB CV 12.1, postings list 44.0, one posting 9.3, history page 1 9.2 and page 20
  9.3, one run 10.9, inline Markdown 11.3, export list 12.3, a 200 KB export 12.6.
- **Deletes** (n = 20, reseeded each time): a CV 15.2 ms, a history entry with 20 files 23.9.
- **Admin vs. the user's own route** on the same data: at most +2.3 ms p95 (limit +5). The admin
  route is the user's route, plus one log line.
- **Bundle**: main +0.06 kB gzip (budget 0.3), admin chunk 7.91 kB (budget 10).
- **Mutations**: owner from the actor instead of the path 48 red; `UserNotFound` through the global
  map 12; `no-store` off refusals 27; one access line removed 1; `dangerouslySetInnerHTML` +4;
  content keys outside the account's key 7; a delete that never commits 2. The router-level
  `require_admin`: an equivalent mutant, now pinned directly.
- **Tests**: 4892 backend, 1484 frontend, green twice in a row.
- **Manual pass**: one real-Gemini run, markers in every body and name field, 6 272 log lines, 0
  hits. Not covered: the 409 was staged on a *queued* run, not a running one, and Firefox wasn't
  exercised.

## The common thread

4.1 built a door that looks like a wall. 4.2 put an off switch behind it. 4.3 is the first slice
where the admin can *read* the most private data the product holds, and the backend change was
almost nothing, because the right questions were already in the right places. The use cases always
asked "is this yours?", so the admin only had to say whose it was.

The defect that got through was 4.2's, and it came from a choice that was right when it was made.
`exact: true` was correct for a key with no children. Nothing changed in that line. What changed
was what got nested under the key, and the line didn't know.

## What's next

- **`/verify`**: the eight mutations, every RED with its recorded failure, no GREEN editing a test.
- **Release**: no migration or setting; after it, a browser-only walk on `cv.samolit.com` with a
  throwaway account.
- **4.4**: guest sessions and storage, the last things that still need SSH.

# Slice 4.4 — the janitor's keys, not a second janitor

*Implemented 2026-10-15. Not yet verified or released: `/verify` is next, then the owner's release.*

## What the admin can do now

Two new tabs sit beside *Users* in `/admin`: **Guests** and **Storage**.

*Guests* lists every live guest session, newest expiry first, with how many CVs, postings, runs and
exports each one holds. Open one and you see the same three lists the guest sees in their own
browser. Click through and you read the CV text, the posting and the tailored documents, and
download the files, using the same pages 4.3 built for accounts. There's one button, *Delete guest
session*, for the case where someone writes in and says "I uploaded my CV by mistake, please get rid
of it now, not tomorrow."

*Storage* answers a question that used to need SSH and `du`: what is on the uploads volume, and
whose is it? A table splits it into five buckets (guest, user, unreferenced, half-written `.part`
files, and names the system can't explain), each with a file count and bytes. Below it are two
panels, **purge** and **orphan sweep**, each with *Preview* and *Run*, and a job-health block that
shows `/health/ready`'s facts in words.

That was the last routine job that needed a terminal. Phase 4's gate is "two weeks of operating
from `/admin` with no SSH", and the clock can only start once this ships.

## Extract a step, don't fork a use case

The spec's owner decision (OQ-E) was short: deleting one guest session uses **the existing purge,
narrowed to that session**. There were two obvious ways to do that, and one of them is a trap.

The trap is to write a fresh `DELETE FROM identity_guest_session WHERE id = :id` and unlink the
files after. It looks like five lines. It's actually a second copy of three hard-won rules from
slices 1.6 and 2.4: commit the rows **before** touching files; unlink only if **this** `DELETE`
actually removed the row (because if it didn't, a user may have just *claimed* that session, and
those files are now theirs); and a refused `DELETE` keeps its files. A copy gets those rules right
on the day it's written and drifts the day someone fixes the original.

So T2 did something boring first. It took the body of the purge's per-session loop and lifted it
out into a function, `purge_one(data, files, candidate)`, with no change in behaviour. Every
existing retention test passed untouched. Then the new `EraseGuestSession` use case was written as
*"look up this one session, then call `purge_one` on it."* The batch and the single erase now run
the same step, so they can't disagree.

Think of a bakery. The purge is the end-of-day clear-out: everything past its date goes in the bin.
The admin's erase is a customer saying "throw out that one loaf, now." You don't hire a second
person with their own idea of how to bin bread. You hand the same person a single loaf.

Two mutations proved it. Unlinking the files even when the `DELETE` removed nothing turned 1 test red
at T9, then 3 once T17's race tests existed (a real claim racing a real erase, on two real
connections). Unlinking *before* the `DELETE` turned 6 red.

One honest footnote. The lift moved where one kind of exception lands: a file-store error that
*isn't* `FileStoreUnavailable` now gets caught by the batch's per-session `except` instead of
ending the run. Today that can't happen, because the real file store already turns every failure
into `FileStoreUnavailable`. It's written down and carried to `/verify` anyway. "Behaviour-neutral"
is a claim, and a claim with an exception should say so.

`/verify` showed the footnote was wrong, and the honesty of writing it down paid for itself. The
reviewer read the file store rather than the comment and found the case: if a shard directory is a
symlink pointing out of the volume, `_resolve_contained` raises a plain `RuntimeError`, which the
file store does not translate. In that case the batch's catch was telling a lie. The session's row was
already deleted and committed, but the report counted the session as *failed*, skipped its remaining
files, and the CLI exited 0. Before the lift, the same fault ended the run with exit 1. The fix
(owner's choice) puts the old shape back. The batch's `try` wraps **only** `delete_session`, the
unlinks run outside it, and `purge_one` stays as the erase's two-step body. A RED test went first
(`DID NOT RAISE _UnlinkBug`) and the fix edited no test. The lesson is a general one about broad
catches: an `except Exception` is justified by the one `await` it was written for, and once it
covers a second step it starts recording the wrong fact about whichever step actually failed.

## An entry point owns its refusal codes

The purge now has **three** front doors: beat's hourly timer, the CLI, and the admin's *Run purge*
button. All three call the same use case under the same Redis lock. What they *don't* share is how
they say "someone else is already doing this."

- **Beat** skips quietly. Another run has it covered, and nobody is watching.
- **The CLI** exits with code **3**. Since 1.6 that's been the point: a run that did nothing because
  the lock was held must not exit 0, or a script that checks for success is fooled.
- **The browser** gets **409 `purge_in_progress`**, and the page says *"A purge is already running.
  Nothing was deleted by this request."* Never a green tick.

Same fact, three languages. The use case reports what happened; each entry point translates it for
its own audience, the same way a Celery task and an HTTP route are both thin adapters over one use
case. The 409 test held a real lock with a stranger's token and checked three things: nothing was
deleted, no heartbeat was written, and the other holder's lock was still there afterwards.

The two failure directions from 1.6 carried over unchanged, deliberately. **The purge lock fails
open**: if Redis is down, the purge runs anyway (200, with `lock: "unavailable"` in the body),
because a skipped purge breaks the 24-hour privacy promise and an overlapping one just repeats
idempotent work. **The orphan sweep fails closed**: if it can't ask the database whether a file is
referenced, it deletes nothing and says 503. Deleting a file because you couldn't check is the one
mistake you can't undo.

## Measuring a volume without reading it

The storage table could have been built the naive way: open every file, look inside, guess. That
would be slow, and it would mean the admin page reading strangers' CVs just to count them.

Instead it reuses two things that already existed. The orphan sweep's directory walk already calls
`lstat` on every entry, to check its age, and `lstat` also returns the size. So `ScannedFile` gained
one field, `size_bytes`, and the walk now does the measuring for free. Then **one** SQL statement,
`owners_of`, takes all the keys at once (in chunks of 1 000) and says which belong to a guest row,
which to a user row, and which to nothing. No file is opened. No file name or key goes into the
response, only counts and bytes.

It's like a building manager counting boxes in the storeroom by their labels and checking the labels
against the tenant list. They never open a box.

The walk runs in a worker thread, because 10 000 `lstat` calls on the event loop would freeze every
other request. T26 measured that the way 1.6 taught us: time the turnaround of `/health/live` while
the storage page and a sweep preview run over 10 000 files. Healthy p95 was **1.82 ms**. With the
walk moved back onto the loop (mutation 11), it was **379.87 ms**. Both numbers are written into the
test, so the test is known to be able to fail.

## Reaching a guest by path

Guest reads use 4.3's trick exactly. The admin's route builds `GuestOwner(<session id from the
URL>)` and hands it to the guest's **unchanged** use cases, which run their usual "is this yours?"
equality. The admin's own browser might have a `__Host-tc_guest` cookie for an unrelated session.
It's never read, and no session is ever created for the admin. The URL names the guest; the cookie
names nobody here.

Trap from 4.3, again: a gone guest session raises `GuestSessionNotFound`/`Expired`, which the global
error map turns into **401**, and a 401 makes the admin's tab try to refresh its own login. So every
guest handler translates locally to 404 `guest_session_not_found`. Putting the global mapping back
(mutation 3) turned 5 tests red.

## War stories

**The fake that lied.** T28 was the manual pass: two browser contexts (a guest and an admin), a real
Gemini run, markers planted in every field. It seeded an expired session and clicked *Preview
purge*. The page said: *Would delete 0 session(s) and 1 file(s).*

Zero sessions and one file is nonsense. The spec (AC-16) is clear: a dry run always reports
`sessions_deleted: 0`, because it deleted nothing, and the number it *would* delete is `examined`.
The panel read the wrong field. So why were all the tests green? Because the test fake said
`sessions_deleted: 3`. The fake had been written to match what the UI expected, not what the API
returns. The test and the code agreed with each other, and both were wrong.

It's like checking your translation with a dictionary you wrote yourself. Every word matches.

The fix went in two commits, in the order this project insists on. First `qa` corrected the fake to
the real shape and added a guard test pinning it (`cf65a91`): 3 tests went red, recorded. Then the
panel and its confirm dialog read `examined` (`d3ea89b`), and no test was edited. The lesson: **a
fake is a claim about the API. Build it from a real response, or it will happily confirm whatever
the UI already believes.**

**The 32 ms response that took 2.2 seconds.** Same pass. The admin clicked *Run purge*, the network
tab showed the response back in 32 ms, and the page said *Running…* for over two seconds before
showing the result.

The cause was one word in TanStack Query. After a run, the mutation's `onSettled` refreshed three
things (readiness, storage, the guest list) and **returned** those promises. When `onSettled`
returns a promise, TanStack waits for it before it considers the mutation finished. One of the three
was `/health/ready`, which takes about 2 seconds because of 1.6's Celery ping. So the result was
ready, but held back until a health check came home.

It's like a waiter who has your food but won't bring it until the kitchen finishes restocking the
fridge. The fix (`4c7df0b`) fires the refreshes without waiting for them. A guard test (`885fa1c`)
holds those refetches open on purpose and checks the result shows anyway. Reverting the fix turns
it red (2 tests). **Return a promise from `onSettled` only when the UI really needs to wait for
fresh data.**

**A test that passed by being early.** Mutation 15 made *Delete* appear on a guest's pages (only
accounts have it). The CV page's test caught it; the run page's didn't. The "no Delete button" check
ran as soon as the document text appeared, but the button waits for the posting query, which hadn't
landed yet. The test was checking an absence before the thing could possibly be present. Now it
waits for the posting link first (`055857f`), and the mutation turns it red. An absence assertion
needs a moment when the presence was possible.

**A mutation with no test to catch it, yet.** Mutation 14 (removing the guest's cache key with
`exact: true`, 4.3's bug in a new place) turned **0** tests red at T22. That wasn't a failure; the
key tests were T23's job. T23 wrote them and re-ran the mutation: 1 red. Writing down "0 red, not
covered yet" is better than skipping the mutation and assuming.

**Flaky, not broken.** Three tests misbehaved once each and passed on re-run: AC-20's login
event-loop fraction (0.908 against a bound of 0.88; 2.1 said to watch that thin margin), one
tracking test answering 401, and the first admin Vitest test in a file timing out under load. None
recurred. They're written down so the next person recognises them, and so a second appearance gets
treated as a finding.

## The numbers

- **Reads** (production images, n = 200 interleaved, p95): the guest list over 10 001 live sessions
  7.6 ms, page 50 7.9; a capped session's overview 28.9, with heavy bodies 56.5. Guest reads through
  the admin vs. the guest's own routes: at most +2.9 ms (limit +5).
- **Storage and retention over 10 000 files**: storage 486.7 ms (budget 1 500), sweep preview 427.5
  (3 000), purge preview 141.5 (300). Purge run, 100 capped sessions and 4 500 files: 1 766 ms
  (10 000). Sweep run reclaiming 1 000 orphans: 968 ms (5 000). Erase one capped session, 45 files:
  23.6 ms (300).
- **Event loop**: `/health/live` p95 1.82 ms during a storage read and sweep preview; 379.87 ms with
  the walk inlined.
- **Bundle**: main +0.01 kB gzip (budget 0.3), admin chunk 12.33 kB (14).
- **Mutations**: fifteen, all recorded. A few: owner from a fixed id 15 red; `no-store` off
  refusals 36; unlink before `DELETE` 6; gone session through the global map 5.
- **Tests**: 5100 backend, 1564 frontend.
- **Manual pass**: one real-Gemini run, every guest download sha256-identical to the guest's own,
  7 367 log lines, 0 marker hits. Firefox not exercised.

## The common thread

Nothing in this slice is a new way to delete. The erase is the purge's step. The admin's purge and
sweep are the CLI's use cases behind a button. The storage table is the sweep's walk plus one
lookup. The guest pages are 4.3's pages with a different subject. The new code is almost all
*entry points*: new ways to reach old rules, each translating the result for its own audience.

And the two bugs that got through were both about the edges, not the rules: a fake that described
the API wrong, and a promise that made the UI wait for something it didn't need. Both were found by
a person clicking through the real thing. The suite was green, but nobody had actually looked at the
page.

## What's next

- **Done:** `/verify` passed in round 1, and the footnote above turned out to be its one real
  finding. The slice was released on 2026-10-15 as PR #34. The production purge was then rehearsed
  from the browser. The preview showed two overdue sessions, a run with a limit took one, and a full
  run took the other: `overdue` went 2 → 0 with `last_outcome: ok`, and nobody opened SSH. Before
  this slice, that whole check was a terminal session.
- **Still separate:** flipping `GUEST_PURGE_ENABLED` on in production. That is a deliberate step for
  the owner.
- **Phase 4's gate:** two weeks of operating from `/admin` alone, which runs to 2026-10-29.

# Interlude — the smoke detector that went off on a clean kitchen

The release after 4.4 changed nothing but docs, and it failed: *loaded nginx config has no
Referrer-Policy*. The header was there. `curl -I https://cv.samolit.com/` showed it, the config file
hadn't changed since 4.2, and eight earlier releases had passed the same check.

The check was `nginx -T 2>/dev/null | grep -q 'Referrer-Policy'`, in a script running
`set -o pipefail`. `grep -q` is impatient on purpose: it leaves at the first match. If the program
writing into the pipe is still talking at that moment, its next write hits a closed pipe, it dies
of `SIGPIPE`, and `pipefail` reports *that* as the pipeline's result. So the check could fail
**because it found what it was looking for.** It's a race, which is why it passed eight times
first. And `2>/dev/null` threw away nginx's own explanation, so a real failure would have looked
exactly the same.

The fix is to read everything first and then search it: `loaded="$(nginx -T 2>&1)"`, then
`grep -q … <<<"$loaded"`, and print `$loaded` if `nginx -T` itself failed. The queue check a few
lines below already worked this way, which is probably why it never flaked.

**Lesson:** under `pipefail`, never pipe into something that exits early (`grep -q`, `head`). And a
guard that can fail on a healthy system teaches people to ignore it. That is worse than having no
guard, because the next real failure gets waved through as "the flaky one again".

# web-design-refresh — new paint, same plumbing

Every slice so far added something the product could *do*. This one adds almost nothing it can do,
and it touched more files than any of them. The owner came back from Claude Design with four canvases
of mockups (Intake, Editor, Dashboard, Marketing) and one instruction: **make it look like this, and
change nothing else.** Warm off-white surfaces instead of flat white, a display font with some
character, a dashed "stitch" line like a seam on a jacket, the document shown as an actual page on a
grey desk, a bottom tab bar on the phone, and a front page that says what the thing is and what it
costs.

A reskin sounds like the easy job, and in one sense it is: no migration, no endpoint, no new state
machine. It's like repainting a house while the family still lives in it, though. The walls can
change colour, but every light switch has to stay where people's hands expect it, and in this app
the light switches are **accessible names, roles and test queries**. The suite has about 1 600
frontend tests, and most of them find things the way a screen reader does: "the button named
*Download PDF*", "the tab named *Job posting*". Repaint carelessly and the house looks lovely while
half the switches stop working in the dark.

## The mockups lie, politely

Design mockups are written to sell a feeling, and some of their sentences were simply false for this
product. Step one said "PDF or DOCX" (TXT works too). The guest pricing card said work is deleted
"after a while" (it's 24 hours, enforced by a job that has been rehearsed in production). Step two
promised "we pull out what the role is asking for", which is a feature that doesn't exist. The sign-up
screen had a **pre-ticked** "move these into my account" box, which this project's privacy rules
forbid outright: guest work moves into an account only by an explicit offer that names it, never by
a default. On a shared library computer, a pre-ticked box files a stranger's CV in your account.

So the spec carried a copy table, C-1 to C-10: every string that changes, and a list of rejected
mockup lines with the reason for each. Anything not in the table keeps its current wording. This
sounds bureaucratic until you notice what it prevents. A designer's placeholder sentence can't
become a promise the product breaks without anyone deciding it should.

The *Go Pro* card is the interesting compromise. The owner wanted the $9 tier shown as designed,
though there is no billing. The button is there and **disabled**, and it points (through
`aria-describedby`) at a visible note: *Coming soon — nothing is charged*. The page shows the plan
without pretending to sell it.

## One DOM, every screen size

The tempting way to build "a header nav on desktop, a bottom tab bar on mobile" is to write two navs
and show one with a media query, or worse, with `window.matchMedia` in JavaScript. It works on
screen, and it quietly doubles every link: a screen reader user hears *History* twice, and every
test that asks for "the link named History" now finds two and fails.

This slice keeps **one** `<nav>` and lets CSS move it. Below the `sm` breakpoint, `max-sm:fixed
max-sm:bottom-0` pins it to the bottom of the screen; above it, the same element sits in the header.
The export bar on the run page works the same way: on a desktop it's an inline band, on a phone it's
a bottom sheet behind a *Download* button. The sheet is still the same single `ExportBar`, with its
four per-format state machines, holds and polls, mounted once. Two copies would have meant two sets
of export state that could disagree.

There's one subtle choice inside that. A closed sheet on a phone must leave the keyboard's tab order,
or a keyboard user tabs into invisible buttons. The obvious tool, `hidden`, would also hide the bar
on desktop. `max-sm:invisible` hides it from focus and from screen readers **only below `sm`**, so
the desktop bar stays exactly as it was. It's a one-word difference that the tests can't see, since
jsdom has no layout, which is why it's on the manual pass list.

## A reskin exposed a real bug

While planning, `/plan` read `DocumentTabs`, the *CV / Cover letter* switch on the run page, and
found that it was a proper ARIA tablist with roving `tabIndex` and **no key handler at all**. The
selected tab was focusable, the other one had `tabIndex=-1`, and nothing moved focus between them.
A keyboard user could reach the CV and never the cover letter. It had been like that since slice
1.4, and no test noticed, because every test clicked.

The mockups restyle that control as a segmented pill. Restyling a control that a keyboard can't
operate would have meant shipping the bug in nicer clothes, so the fix went in first, red-first:
`qa` wrote the test (ArrowRight goes to the cover letter, focus follows, the guest run stays under
`/runs/`, the history run under `/history/`), watched 14 of 16 cases fail on *expected
`/runs/r1/cover_letter`, got `/runs/r1/cv`*, and only then did the fix land. It also checked that a
key switch with unsaved text doesn't trigger the "leave this page?" prompt, because the existing
leave-guard already exempts the run's own two document URLs.

The lesson generalises: **a visual pass is a good time to test the controls you're restyling.** You're
looking at every one of them anyway.

## The fonts, and the leak nobody would have noticed

The mockups load their fonts the standard way, a `<link>` to Google Fonts. That works, and it means
every visitor's browser tells Google their IP address and which page they're on, on every load. For
a site where unemployed people upload their CVs, that's a leak with no upside, and nobody would ever
see it in a test, because jsdom fetches nothing.

ADR-0036 makes fonts a dependency like any other: `@fontsource` packages, pinned exactly, served from
our own origin. Then a small build script, `check-dist-hosts.mjs`, reads the finished bundle and fails
the build if anything in it would make a browser talk to another host. Its mutation test is the fun
part: add a Google Fonts `@import` to the stylesheet, run the build, and watch it go red naming
`fonts.googleapis.com`. Think of it as a smoke detector in the shipping container rather than in the
kitchen: it checks what actually leaves the building.

Fontsource had one surprise. Its ready-made CSS files list a `.woff2` *and* a `.woff` for each face,
and Vite dutifully bundles every `url()` it sees, so seven faces would have shipped fourteen files.
The fix was to write the seven `@font-face` rules ourselves, pointing only at the `.woff2` files.
The measured result is seven files and 112 KB in all, of which a cold load of `/` fetches five
(78 KB).

## Old fences in the new garden

Two of the hook failures this slice hit weren't bugs at all. They were **fences put up by a previous
slice**. Slice 3.2's tests pinned the exact list of dependencies in `package.json` ("no new
dependency"), and the exact source shape of the inlining rule in `vite.config.ts`. Both were good
fences when they were built, and both stood squarely in the path of this slice's planned font
packages and `.woff2` rule, and the spec hadn't seen either.

The wrong fix is to tear the fence down. The right one is to move it: the dependency pin now lists
the three planned font packages, and the source pin now *requires* the `.woff2` rule, so it guards
one more promise than it used to. Each edit landed in the commit that needed it and is listed in that
commit's body. The planning lesson goes in LESSONS.md: before changing a dependency or a config file,
grep the tests for that file's name.

## Numbers, and an honest miss

The main bundle grew **3.91 kB** gzipped against a budget of 3. Nothing heavy leaked in: the
marketing page lives in its own 3.4 kB chunk and none of its text is in the main bundle. The growth is
just more class names across sixty always-loaded components. The owner amended the budget to 4 KB,
in the spec, with the reason, rather than lazy-load the run page, which would add a loading fallback
and a chunk-failure path and so belongs in a slice of its own. A budget that gets amended in the open
is still doing its job. One that gets quietly ignored isn't.

Contrast was computed rather than eyeballed: every text colour on every surface, from the token
values, against WCAG's 4.5:1. That's how the rule "slate-500 is fine on the off-white page, never on
the sunk grey" came about. It's 4.57 on one and 4.29 on the other, a difference nobody would ever
spot by eye.

## The test that could not fail

`/verify` found a test that could never fail. The `/welcome` page promises to write nothing to your
browser: no cookie, no `localStorage`. The test took a snapshot of storage, rendered the page, took
another snapshot and compared the two. It was green. The reviewer asked the awkward question: *had it
ever been red for the right reason?* Back in the RED commit, every one of those tests had failed for
one reason only: the empty skeleton had no heading. Not one of them had failed on its own assertion.

So `qa` broke the page on purpose: a `localStorage.setItem` slipped into the marketing component.
The test stayed **green**. An earlier test in the same file had already rendered the page, so the
key was in storage before the "before" snapshot was taken. Both snapshots agreed because both were
already contaminated. Picture a smoke detector tested by holding a match to it in a room already
full of smoke. Clearing storage in a `beforeEach` fixed it, and the same mutation then failed with
the stray key printed in the diff.

The lesson is in the project's rules for a reason: **a RED that fails on the wrong line proves
nothing about the right line.** Until you've watched an assertion go red on its own, you only
believe it guards something; you haven't shown it.

## What a good engineer takes from this one

- **A reskin has a contract**, and it's the accessibility tree, not the pixels. Keep names, roles and
  order, and the suite will tell you the moment you break one.
- **Responsive design is CSS's job.** One element moved by breakpoints beats two elements toggled by
  JavaScript, for screen readers, for tests and for state.
- **Write down which sentences change.** Mockup copy is persuasive and sometimes false. A table turns
  a hundred small judgement calls into one reviewable list.
- **Privacy regressions are silent.** A font CDN breaks no test. The only defence is a check on what
  actually ships.

## What's next

The owner's manual pass came back clean. It was the first Firefox pass in this project's history.
`/verify` passed in its second round, and the slice merged on 27 October, three days before its own
"not before the 30th" rule. That was the owner's call, made in the open: Phase 4's gate will now close
on admin pages that changed paint halfway through the measurement. A rule you wrote yourself is
still yours to override. What matters is that the override is written down with its reason, not
slipped past. Next up is a small stacked change: *System status* in the footer for admins only.

# domain-fixcv-app — moving house without moving the furniture

On 27 October the product got an address of its own: **`fixcv.app`**. Until then it lived at
`cv.samolit.com`, a flat in someone else's building. This chapter is about the move, which took one
afternoon, and about why it took an afternoon rather than a week.

## The name hunt

The first try was the obvious one: `tailorcraft.com`, `tailorcv.*`, `cvtailor.*`, `fitmycv.*`. Every
`.com` and every short generic CV name was taken. The useful lesson is the checking discipline: no
domain was called "available" from memory. Each one went through a live registry lookup (RDAP), the
way a test asserts rather than assumes. `fix-cv.com` was free, but a hyphen is a trap. People type
`fixcv.com`, which belongs to someone else, so a hyphenated name sends some of your visitors to a
stranger. `fixcv.app` won: no hyphen, and `.app` is on the browsers' HSTS preload list, so it can
only ever be served over HTTPS. That's a security property you get from the registry, for free.

## The surprise in the cellar

While planning, the planner ran `dig` on the old address and got **NXDOMAIN**: the name didn't
exist. That was confirmed on the authoritative nameserver too, not just a cache. Production had been
unreachable by name, quietly, before anyone touched anything. The box was fine: forcing the address
with `curl --resolve` returned 200. Someone had deleted the `cv` record.

The plan recommended restoring it and redirecting it, so old bookmarks and emails would keep
working. The owner said no: *there are no customers there.* That's a good example of a
recommendation being right in general and wrong in context. A redirect is for people who would
otherwise be stranded. With nobody to strand, it is just a router and a certificate to maintain
forever. The spec recorded the answer, struck out the two acceptance criteria that depended on it,
and moved on.

## Why it was an afternoon: configuration is the seam

Here's the payoff of the hexagonal design, months after it was chosen. The app knows its own
address from **exactly one setting**, `PUBLIC_BASE_URL`. Three adapters read it: the mail renderer
(links in emails), the `Origin` check on the login endpoints, and the job-posting fetcher's
`User-Agent`. The domain layer has no idea where it is served from, and it shouldn't. A CV is
tailored the same way whatever is in the address bar.

So the move changed zero lines of Python behaviour. What did change:

- **Traefik's labels** (the building's front-desk directory): `fixcv.app` goes to our nginx, and
  `www.fixcv.app` gets a sign that says "301, go round the front".
- **Two lines in `.env.example`**, and the same two by hand in the box's `.env`.
- **The deploy's smoke check**, which now knocks on the new door.
- **Two docstrings** that used to say "samolit".

Moving house is easy when nothing is screwed to the walls.

## Three small things that bite

**Compose eats dollar signs.** The redirect's replacement string is `https://fixcv.app/${1}`, and
Docker Compose treats `$` as the start of a variable. You write `$$` to get a literal `$`. The
trap: `docker compose config`, the tool you'd use to check, prints `$$` back to you, because it
re-escapes its output so it stays valid compose. The real check was to create a throwaway container
and read the label off it with `docker inspect`. It said `${1}`. **Check the artifact, not the
tool's description of it.**

**One certificate per router.** You could write `Host(a) || Host(b)` on one Traefik router, but
Traefik then asks Let's Encrypt for one certificate covering both names. If either name fails
validation, *both* go without a certificate. Separate routers mean separate failures.

**curl's `--retry` is pickier than it sounds.** On a first release to a new name, the certificate
may still be in flight, and curl then fails with exit 60 (bad certificate). Plain `--retry` only
retries "transient" errors, and a bad certificate isn't one of them. `--retry-all-errors` is the
flag that makes the smoke check patient for about a minute instead of failing the release on a
timing accident.

## The order of operations is the whole trick

A container keeps the environment it was **created** with. Editing `.env` on the box changes
nothing until a container is recreated. That sounds like a footgun, and earlier slices hit it
(`restart` ignores `.env` changes). Here it is a gift: the owner edited `.env` *while the deploy
waited for approval*, ran `check-settings` in a throwaway container, and only then approved. The new
containers came up with the new environment in one step. Skip the edit, and the app would have
served on `fixcv.app` while its `Origin` check still trusted `cv.samolit.com`: every login refused
with a 403, at the front door of a brand-new house.

## The review that made a rule honest

There was a security bonus in the move. A known gap (OQ-16) said that a sibling site under
`samolit.com` could plant a login cookie on us. A sibling is a different app on the same registrable
domain, and browsers let it set cookies for the whole family. On an apex the app owns alone, there
are no siblings. ADR-0038 recorded that as a **condition** rather than a fix: no other host under
`fixcv.app` ever serves content.

The reviewer sharpened it. "No other host" sounds like a rule about *our* routers. But a sibling
appears whenever **any DNS record** points a `*.fixcv.app` name at *any* web server, such as a
hosted status page, a mail provider's click-tracking CNAME, or a CNAME left dangling after a
vendor is dropped. Any of those could set a `Domain=fixcv.app` cookie. The rule now says so. A
security property "closed by condition" is only as good as people's ability to notice when the
condition stops being true, so the condition has to name everything that can break it.

The same review caught the runbook's rollback, which said: re-run the previous deploy. That deploy
serves `cv.samolit.com`, which no longer exists. Followed literally at 2 a.m., it would have taken
the site offline while claiming to restore it. It now says to fix forward. **A runbook step that
leads to an outage is worse than having no step.**

## What a good engineer takes from this one

- **Keep the environment out of the domain.** The payoff comes later, in a move that changes no
  code.
- **Measure before you plan.** One `dig` found a production outage that nobody had reported.
- **Recommendations depend on context.** "Always keep a redirect" is good advice right up until
  there's nobody to redirect.
- **Order the steps so each is safe on its own.** Edit, pre-flight, then approve. Each step can be
  undone until the last one.

## What's next

The move is done and the owner reports everything works: the certificate, the `www` redirect, the
refused old origin and a healthy `/health/ready` were all checked from outside. Everyone was signed
out once, which is the price of host-only cookies, and the same property is what made them safe.
The mail still comes from `notifications.samolit.com`. Moving that is a separate step, with its own
DNS records and deliverability check, whenever it's wanted.

# brand-fixcv — a new sign over the same shop

The domain moved in the morning; by the evening the name followed. **TailorCraft is now FixCV.**
The logo is a lowercase "fix" next to a mint-green "cv" tile that's slightly crooked, as if someone
just stuck it on. That suits a product whose whole job is fixing up something you already have.

## Changing the sign, not the foundations

The word `tailorcraft` appears about **4,350 times** in this repository. About 100 of those are
the *brand*, the word a person actually reads: the page title, the header, "Couldn't reach
TailorCraft.", the subject line of a password-reset mail. The other ~4,250 are the *code name*:
the Python package, every `from tailorcraft.domain…` import, the Docker image tags, the
`TAILORCRAFT_API_IMAGE` variable the deploy writes into the box's `.env`, the Postgres database
names and the volumes that hold every uploaded CV.

Renaming a shop's sign is a weekend's work. Renaming the company on every land-registry deed,
utility contract and bank account is a quarter's work, and it carries a real risk of losing the
keys to the cellar. The owner chose the sign. Users see FixCV everywhere, and the internals keep
calling themselves `tailorcraft`, as plenty of products do (internal code names outlive brands all
the time). A sentence at the top of CLAUDE.md now says so, so the next person who sees
`tailorcraft` in a stack trace doesn't conclude the rename was half-finished.

## The test that thought a logo was an attack

The rename itself was a `sed` over one exact, case-sensitive token (`TailorCraft`). That way
`tailorcraft` and `TAILORCRAFT_` were left alone. The history files were skipped too, because
rewriting history is lying about it. The tests that pinned the old copy changed along with it.

Then the new logo broke six tests that had nothing to do with branding. The admin pages show a
stranger's CV as literal text, and their tests feed in a payload like `<img src=x onerror=…>` and
assert `container.querySelector('img')` is `null`. That means nothing turned into a real image.
Now there *is* a real image on every page: the logo. The assertion was always slightly too broad.
It said "no image anywhere" when it meant "no image where the CV text lands". The fix narrows
it to `main img`. The lesson: an assertion that's broader than its intent is a tripwire for
the next unrelated change, so say exactly what you mean.

## Small things worth noticing

- **The accessible name didn't change shape.** The header's `<h1>` used to be a decorative square
  plus the text "TailorCraft". Now it's an `<img alt="FixCV">`. A screen reader still hears one
  word, not "fix cv dot app" read off the picture.
- **`width`/`height` on the `<img>`**, even though CSS sets the height: it lets the browser reserve
  the space before the PNG arrives, so the header doesn't jump.
- **A setting outranks its default.** `MAIL_FROM_NAME` now defaults to "FixCV", but if the box's
  hand-made `.env` says `TailorCraft`, mail keeps arriving from TailorCraft. Changing code is not the
  same as changing configuration. The move to `fixcv.app` this morning was the mirror image of
  that: there, changing configuration was all it took.

# Interlude — the gate that closed on a Thursday

Phase 4's gate never asked "does `/admin` work?" The tests answer that. It asked "will the owner
actually *live* in it?" For two weeks, from 4.4's release on 2026-10-15 to 2026-10-29, every
routine operator chore had to happen in the browser: looking up a user, erasing an account, a purge,
a sweep, a storage check. A single SSH session would have restarted the clock. On the 29th the owner's
answer was simple: no SSH, no `psql`. The second half of the gate is mechanical. The route walker
proves that every `/api/admin` route carries `require_admin`, and that walker plus the firewall tests
ran green (416 admin tests at `ad44cc9`) the same morning.

Two things make this gate worth remembering:

- **A gate that measures behaviour needs a human witness.** No test can show that nobody opened a
  terminal. So the record names its evidence for what it is: the owner's word. It doesn't dress that
  up as a measurement. Being honest about the *kind* of evidence is part of the evidence.
- **The thing measured changed under the clock.** `web-design-refresh` reskinned `/admin` two days
  before the end, by the owner's choice. The gate therefore closed on the new paint, not the old one.
  That's fine, as long as the record says so. A gate is a claim about a specific piece of code, and
  you have to name which code.

Phase 4 is closed. Phase 3's gate is still open, and it needs the friend group, not more code.

# Interlude — the oldest IOU, settled

Phase 1's gate had been the project's oldest open item since 2026-09-24 (OQ-7). Phase 2, 3 and 4 all
began while it sat unrecorded, and every slice since has carried a line saying so. On 2026-10-29 the
owner closed it in one sentence: *everything is ok*.

The record says exactly that, and no more. The friend test, the 20-layout parse run and the 10-posting
quality check are recorded as the owner's attestation. Names, times and verdicts were not given, so
none are written down. Beside that sits what the repo can show for itself: 1.3's eval run covered the
10 postings, nine pairs inside budget and one long CV timing out, a limitation accepted back then.

The lesson is the same one Phase 4 taught, from the other side. **A record should say what kind of
evidence it rests on.** "Met, because the owner says so" is a legitimate record. "Met", with the
reason left out, is how a belief turns into a fact two months later. The eval corpus holds six
Markdown CVs. That isn't a 20-layout PDF/DOCX run, and the record says so, so nobody mistakes one for the
other.

Later the same day, the owner closed Phase 3 the same way, on their word, so every phase gate is now
recorded. Then came a detail that looked like a contradiction: a friend's test on 2026-10-20 "took
an hour", and the bound is two minutes. Before anything was rewritten, the owner was asked, and the
answer dissolved the conflict. The tailor-and-download took under two minutes, and she simply kept
using the app for an hour afterwards. That's the best kind of result a usability test can give.

It's a small story with a real lesson: **a number without its definition isn't evidence yet.** "An
hour" measured the session; the gate measures the task. When a fact seems to contradict a record,
ask what it measured before you correct either one.

# Interlude — "we delete guest CVs after 24 hours" stops being marketing

Since 2026-09-21 the roadmap's "Last" list had carried one sentence: the production purge is the
only thing between *"we delete guest CVs after 24 hours"* being true and being marketing. On
2026-10-29 the owner set `GUEST_PURGE_ENABLED=true` on the box and **recreated** `api worker beat`.
Not `restart`: a restart keeps the old environment, and the flag silently does nothing.

The first reading straight afterwards looked alarming and wasn't: `scheduled: true`, `overdue: 0`,
**`stale: true`**. Stale meant "the last run is old". It was the hand-run rehearsal from two weeks
earlier, and beat hadn't ticked yet. A health signal is only useful if you know what it compares
against, and here it compared against a run that predates the schedule. The next tick clears it.

That took five weeks of rehearse-first patience: dev in September, production from the browser on
2026-10-15, a backup, and then a single line of `.env`. A `DELETE` on a schedule is the kind of
thing you rehearse, not discover.

# Slice 5.1 — fit-score: a free taste, with the till already counting

*Implemented 2026-10-30 to 2026-11-01. Not yet verified or released: the price check, the paid
measurement, the manual pass, `/verify` and the release are next.*

## How a question about guests became a number on a page

It started with a different question. On 2026-10-29 the owner asked how hard it would be to remove
guests altogether. A day later the question changed shape: instead of locking the door, what if the
expensive part (the tailoring) sat behind payment, and the cheap part stayed free for anyone who
walked in? And then the owner asked to be *grilled* on it.

A grilling is the opposite of a brainstorm. Nobody adds ideas; every idea has to survive a question.
What exactly is free? How do you know whether it worked? What stops a stranger with a script from
spending your money? What happens to the people who already have accounts? Most of the answers live
in the local PRD, and this file doesn't repeat them. What matters here is the shape it left behind:
before anything is sold, a guest gets a **free fit score**, a percentage and the top two or three
things the job asks for that their CV doesn't show. It's the shop's free sample. It has to be good
enough to make you want the real thing, and cheap enough that giving it away doesn't sink the shop.

That gives slice 5.1 one job: **Check my score**, for guests and accounts, from a cheap Gemini model,
with a hard ceiling on what it can cost.

## The rework: the planner's first draft was the wrong size

The first plan ran the score in the Celery worker, like tailoring: queue a task, poll for the
result. It was 63 tasks. For a free score in an experiment, that's a lot, and most of it was
machinery: a state machine (queued, running, failed), a polling hook, a sweep for stuck rows, a beat
entry.

The owner asked the obvious question: why not just wait for the answer? A cheap model replies in a
few seconds. So the score runs **inline**: the `POST` awaits the model and answers with the number.
That deleted the state machine whole. With nothing to represent *before* the call, **only a success
becomes a row**. A failure is an answer on the socket and a line in the log, and the user clicks
again.

It's the difference between a restaurant with a ticket system and a coffee cart. The cart doesn't need
tickets, because you stand there while it's made.

Inline isn't free, though, and the plan had to earn it in three places.

**Hold nothing while you wait.** The database pool has ten connections per process. A request that
kept its connection open through a 14-second model call would take the whole API down at about ten
people scoring at once, and it would show up as timeouts on *unrelated* pages. So the request runs in
two short transactions with the call in the gap: reserve the money and **commit** (the connection goes
back to the pool), then await the model holding nothing, then store and settle. A test suspends the
fake model mid-call and asserts the pool has **zero** connections checked out (AC-19).

**What does a hang-up do?** If the browser closes mid-call, does the server stop? On this stack it
doesn't: every middleware is plain ASGI, so the handler runs on, stores the score and settles the
money, and its response goes nowhere. The next page load shows the score. That's a property of
today's uvicorn and Starlette, not a promise, so it's proven against a **real uvicorn with a real
socket close** (AC-20), the one test in the slice that needs a real server. If someone ever adds a
`BaseHTTPMiddleware`, that test goes red the same day.

**Keep the loop free.** Hashing a 250,000-character CV and parsing the reply go to a thread. More on
that below, because it produced the slice's most instructive wrong prediction.

## The money: a reservation, like a hotel holding your card

A free button a stranger can press, which spends real money, is a funded denial-of-wallet attack
waiting for an author. Per-IP limits help, but they bound one address, not the sum of all of them.
So there is a **daily cap of $2**, and the interesting part is making it hold when many requests
arrive at once.

The naive version checks "have we spent less than $2?", makes the call, then adds the cost. Fifty
requests arriving together all pass the check before any of them adds anything. The cap is fiction
on exactly the day it matters.

ADR-0041 does what a hotel does with your card at check-in: it **reserves** the worst case up front,
then settles to the real bill when you leave. One SQL statement adds the reservation *only if* it
fits under the cap, atomically, and commits before the call. Afterwards, the row is reduced by the
difference between what was reserved and what was spent. If the process dies in between, the
reservation simply stays: the day reads a cent or so high until midnight. That error points the safe
way, on purpose. No pending rows, no sweeper job, no state to recover.

T46 hammered it: 50 simultaneous `POST`s against a tiny cap of 5,000 micro-dollars. Seven got
through, 43 got *Scoring is busy*, the fake model was called exactly seven times, and the ledger never
went over.

## War stories

**The guard that only guarded the second guest.** The reservation statement looks like this:
`INSERT … ON CONFLICT (day) DO UPDATE SET spent = spent + :r WHERE spent + :r <= :cap`. Read it
quickly and the `WHERE` guards the cap. Read it slowly and the `WHERE` belongs to the `DO UPDATE`
half, which only runs when today's row **already exists**. The first reservation of each day is a
plain insert, and it sails past any cap. Including a cap of **zero**, which is the documented off
switch. "Off" would have meant "off, except for one call a day, whatever its size".

It's a bouncer who checks the guest list for everyone except the first person through the door. The
fix (`f8d92c3`) is one line in the adapter: refuse an amount above the cap before the statement runs.
The fake ledger already did that, which is why the application tests never noticed. The lesson:
**a conditional upsert is two statements wearing one coat. Test the empty table as its own case.**

**The fake that was too kind.** Slice 4.4 already taught *build fakes from the real thing*. This
one had the right *shape* and the wrong *manners*. The fake ledger's `settle` created an
entry for a day that had no row. The real adapter's `UPDATE … WHERE day = :day` finds nothing and
changes nothing. So imagine a use case that settles on the wrong day, say today instead of the day
the call started, for a call that crossed midnight. Against the fake, the numbers came out right.
Against Postgres, the cost would have vanished. T20's persistence tests caught the disagreement
(`1fa7b5c`), the fake now no-ops too, and a fidelity test pins the adapter and the fake to the same
answer. 4.4's fake lied about a field; this one lied by being helpful. **A fake must match the real
thing at the edges, not just in the middle.**

**The mutation that couldn't tell the difference.** The plan promised a proof: remove `to_thread`
from the CV hashing, and the event-loop turnaround test goes red. The tester tried it. It didn't.
SHA-256 over 250,000 characters takes about **4 ms**. The healthy p95 wobbled between 5.9 and 10.2 ms;
the broken one measured 10.5 to 11.5. The regression was real, but smaller than the noise.

The temptation was to tighten the threshold until it separated. That would have been a test tuned to
one machine on one afternoon. Instead, the test changed what it observes: it now asserts that the
hashing runs **on a thread that isn't the loop's**, which is deterministic and goes red under the
mutation every time (`5512c4a`). The turnaround tests stay as smoke. The plan's claim was corrected
in writing. **When a mutation can't move your statistic, change the observable, not the bar.**

**The test that said "and nothing after this".** Account erasure prints a line, and slice 3.1's tests
checked that it *ended* with `tracked application(s)`. This slice appends `; scoring: N fit
score(s)`. The old test wasn't checking anything important about tracking; it was quietly forbidding
the future. The fix became `in` checks, in their own commit before GREEN, so GREEN edited no test
(`7650971`). **"Ends with" is a claim about every slice that comes after you.**

**The rename that had nowhere to stand.** The parser needed a private constant (`_MAX_GAPS`) as a
public name. The tidy order is "rename first, then use it". But that rename would have landed while
the parser's RED tests were failing, and every commit here must be green. So GREEN imported the
private name for exactly one commit, and the rename came right after (`1860f7c` → `e214c57`). It looks
untidy in the log, and it's correct. **A mechanical commit can't sit between a RED and its GREEN.**

**Tests that failed because the computer was busy.** Across five gate runs on this branch, one to
six frontend tests failed, a different handful each time, and passed on retry. A flake that moves
between files isn't a bug in any of them: it's load. Reproduced with sixteen busy loops on twelve
cores, 5 failures. Testing Library gives up waiting after one second; under load, a correct test can
need more. The timeout went to 5 s (`7cb14b5`), and three loaded runs out of three passed. A passing
test still finishes as fast as it ever did; only a failing one waits longer.

**The helper that went quiet.** This slice was built by a team of agents, and one of them hung for
**77 minutes** at T28 with nothing to show for it. Nobody noticed for most of that time, because
silence looks a lot like hard work. The rule now: an agent quiet for 30 minutes gets checked. A
cousin of the same problem: two background commits overlapping meant two test runs sharing one test
database, and 71 unrelated tests failed at once. Commits go one at a time, and you wait for the
process to finish.

**The delete that a late arrival undid.** This one took three review rounds to surface, and each fix
set up the next.

Round 1 found the panel showing the *previous* pair's outcome. Get "This CV is too long to score",
upload a shorter CV, and the panel still said "too long", with no button, until a reload. The
mutation's error belonged to the pair it ran for, and nobody had checked which pair that was. Round 2
found a subtler cousin. Click A, switch to B and click, then switch back to A: A showed an enabled
button that did nothing. "Checking…" read the one mutation observer, which now followed B. The click
guard read the cache of all mutations in flight, which still held A. Two sources of truth, and they
disagreed. The fix made both read the mutation cache, and gave the success path a new job: write the
score straight into *its own* pair's read with `setQueryData`, so A's score lands even while the
observer is busy with B.

Round 3 found what that new write had broken. When a guest signs up and claims their work, the claim
calls `removeQueries(['scoring'])`: the guest's scores, and their gaps, which are drawn from the
CV, must leave the browser's cache. But suppose a guest `POST` is still waiting on Gemini when the
claim runs. The cache is cleared. Then the `POST` comes back, `onSuccess` fires, and `setQueryData`
**creates the entry again**, gaps and all. The old code had invalidated instead, and invalidating a
key that no longer exists does nothing, so the bug only appeared once the write did.

Think of a house-clearing crew that empties a room, and then a parcel delivered to the old tenant gets
put back on the shelf. `removeQueries` isn't a rule that says "nothing goes here any more". It's a
one-off sweep of what's there **at that moment**. Anything still in flight can write behind it. The
fix (`3c67e65` → `a8255a6`) is one `if`: write only into a read that still exists. The pair on screen,
or one you just left, still has its query, so the score lands. A pair the claim swept away does not,
so nothing comes back.

The lesson goes beyond TanStack Query. **A cleanup is a snapshot, not a rule. Before you clear
something, ask what is still in flight that could put it back.** Slice 2.4 met the same shape in
the database: a guest tab uploading a CV just after another tab had claimed the session. There, the
foreign key refused the late write. A browser cache has no foreign keys, so the guard has to be
written by hand. The pattern to watch for: a fix that swaps "invalidate" for "write" has turned a
no-op on a missing key into a create.

## Small decisions worth stealing

- **The score is identified by content, not by id.** Upload the same CV twice and you get the stored
  score, not a second bill and possibly a different number. But never across owners: that would serve
  one person's gaps to another and let anyone probe whether a CV exists.
- **Every gap must quote the posting**, word for word after normalizing, and the quote must be at
  least 8 characters. A model that invents a requirement can't back it with a quote, so the invention
  is refused. Why 8? Because a one-letter quote is a substring of every posting ever written.
- **A stored score beats a failed request.** The panel's view is a pure function with a precedence
  table. The first version put "the request failed" above "a score exists". Then AC-46 asked: what if
  the `POST` failed but the score got stored anyway (the hang-up case)? The user should see the
  number, not an error. The table was corrected red-first, in its own commit.
- **No meter bar.** A bar's width is a dynamic style, and the design system forbids `style=` in
  components. The percentage is text, and nothing is coloured red or green: it's an estimate, not a
  grade.
- **"Busy", never "out of money".** At the cap, the page says scoring is busy. It's true, and it
  tells a stranger nothing useful.

## The numbers

- **Prompt overhead:** 2,773 characters, measured from the real prompt.
- **Spend under a burst (T46):** 50 at once, 7 admitted, 43 refused, ledger never over the cap.
- **Reads while 50 scores are in flight:** `GET` p95 48.9 ms, no pool timeout. During the 50-request
  ramp itself, p95 was 782 ms: reported, not gated, because the per-IP limit makes that burst
  unreachable.
- **Bundle:** +2.07 kB gzip on the main chunk.
- **Stability and cost (T51, real calls, owner-approved):** every pair's range was 0 over five
  repeats, except one at exactly 5. Matched pairs beat mismatched ones by 40–90 points. A score cost
  **$0.000846** on average, on `gemini-2.5-flash`, after Flash-Lite turned out to be closed to new users.
- **A stored-hit `POST`:** p95 23.0 ms. **The `POST`'s own work around the model call:** p95 27.6 ms.

## What a good engineer takes from this one

The most important code in this slice is boring: a `commit()` before an `await`, a one-line guard
before an upsert, a fake that does nothing when there's nothing to do. Each one is small, and each one
was the difference between a cap that holds and a cap that only looks like it does. Money code earns
its keep in the edge cases: the first insert of the day, the call that crosses midnight, the process
that dies mid-call.

And the plan was wrong in a few places, and the record says so. A plan is a prediction. When the
measurement disagrees, you fix the plan, not the measurement.

## What's next

It shipped on 2026-11-05 (PR #45), with one additive migration, and two small checks earned their place
on the way out.

**The bill that said nothing.** On 2026-11-02, Google's billing view showed $0 for real calls. That
could have been lag, or it could have meant our price settings were wrong, and the spend cap would be
wrong by the same ratio. So the release waited. Three days later the bill read about $0.10. Our records
explain most of that (a $0.049 final run and $0.003 of manual testing) and the rest is an inference: the
earlier run's figure was never saved. Lesson: when you can check a number against somebody else's meter,
do it, and write down how well it matched instead of rounding up to "matches". Also, keep every paid
run's receipt.

**The empty table.** After the release, the first check of the production ledger came back with zero
rows, straight after a successful CV tailoring. It looked like the spend tracking was broken. It wasn't:
tailoring and scoring are separate paths, and only **Check my score** touches that ledger. One click on
the right button, and the row read 773 microdollars, close to the 846 we'd predicted. Lesson: before you
debug a surprising result, ask whether your test exercised the thing you're measuring.

# Slice 5.2 — credits-and-demand-test: the shop opens its till, and nobody can pay yet

*Implemented 2026-11-07 to 2026-11-09 (T1–T40). Not yet verified or released: the docs, `/verify` and
the release are next.*

## What changed for a person using it

5.1 gave everyone a free sample. 5.2 puts a price on the main course, without taking any money.

- **A guest** can still upload, paste a posting and check a score. Where the *Tailor* button used to
  be, there's an offer: create an account, and your first tailoring is free.
- **An account** gets **one credit**, existing accounts included. One credit buys one tailoring run,
  cover letter and all. Editing and exporting stay free forever, even at zero.
- **A run that fails gives its credit back.** Not "eventually, if support notices": in the same database
  transaction that writes the failure.
- **A finished run can show its score before and after**, both judged by the same model and prompt,
  with a verdict that refuses to promise anything: *above*, *about the same* (within 5 points, the
  wobble 5.1 measured) or *below*.
- **Packs are on the shelf**: 3 credits for $5, 10 for $12. Clicking one charges nothing. It says
  payments are opening soon and offers one plain-text email when they do.
- **The owner** gets `/admin/demand`, seven numbers per day that say whether anyone wants this, and a
  CLI command, `grant-credits`, for the day a run succeeds but the result is still bad.

Why sell something you can't sell yet? Because the expensive mistake isn't building payments badly,
it's building them for nobody. The packs are a **smoke test**, the shop with a "coming soon" sign that
counts how many people try the door. Phase 5's gate is written in those counters: 100 scores, 20
sign-ups and 5 strangers clicking a pack, within 8 weeks of the first post. Below that, billing stops
growing.

## The pattern: a ledger is an aggregate

The tempting design is one column: `identity_user.credits INTEGER`. Charge: `credits = credits - 1`.
Refund: `+ 1`. Done in ten minutes.

Then the questions arrive. A user says they were charged twice. Were they? The column says 0. That's
all it says. Did the refund happen? It says 0 either way. A number with no history can't answer a
single question about how it got there, and in a month 6.1 adds real money to it.

So `billing` keeps what your bank keeps: **a statement, not a number.** `CreditAccount` holds a list of
`CreditEntry`s: an opening grant (+1), a charge (−1, naming the run), a refund (+1, naming the same
run), an operator's grant (+N). The balance is **the sum**. Nothing stores it, so nothing can drift from
it. Entries are never updated and never deleted (except when the whole account is erased). A mistake
is fixed by a new line, the way an accountant never uses an eraser.

What makes it an *aggregate* rather than a table is that the rules live in memory, in plain Python:

- *never below zero*: `charge` sums the entries and raises `NoCreditsLeft` at 0;
- *one charge per run*: it looks for an existing charge naming the run (`RunAlreadyCharged`);
- *a refund needs a charge, and happens once*: `refund` looks for both, and returns `False`, not an
  error, when there was no charge. That last choice matters more than it looks. Runs made before this
  release, and runs the old API creates during the deploy's few seconds, were never charged. Their
  failure is ordinary, not a bug, so it writes nothing and complains about nothing.

Loading every entry to charge one credit sounds wasteful. It isn't, yet: a user's history is capped
around a thousand lines, and T38 measured the whole charge at about 6 ms. The plan carries a
`ponytail:` note naming the day that stops being true (about 5,000 entries) and what to do then (a
stored balance checked against `SUM`). That's the honest version of "premature optimization": know
where the ceiling is, write it down, and don't build for it today.

The database adds what memory can't: **partial unique indexes**. One opening entry per account, one
charge per run, one refund per run. The aggregate checks the rule; the index makes it true even when
two processes each checked it in their own memory at the same instant. Which brings us to the races.

## War stories

### The double click, and the check that has to happen twice

ADR-0014 made "one active run per person" a *soft* rule: check, then insert, and if two requests slip
through together, fine, a duplicate run cost us a cent. Now it costs the user a credit, so soft isn't
good enough.

Picture two tabs pressing *Tailor* at the same moment. Both ask "is a run active?" Both hear "no",
because neither has committed. Both insert a run. Both go to charge.

The fix is a lock and a second look. The charge takes `FOR NO KEY UPDATE` on the person's credit
account row, so the second request **waits** at the door while the first finishes and commits. Then,
still holding the lock, each request asks again: *is any other run active?* Postgres's READ COMMITTED
takes a fresh snapshot for every statement, so the second request's second look **sees the first
request's committed run** and refuses. Its run and its charge vanish together in one rollback. One
run, one charge, one 409.

The order is the whole trick. The test proves it with a mutation: move the re-check **before** the
lock, and the two requests both pass, both charge, both get 202. A second mutation (giving the user a
balance of 2 so the money rule can't hide the bug) turns `[202, 409]` into `[202, 202]`. Red, as it
should be.

It's the ticket counter with one seat left: everybody may look at the screen, but only the person at
the counter, holding the pen, gets to decide.

### F-14: two refunds for one failure

The stale-run sweep on beat fails runs that have been "running" too long. Meanwhile, a late redelivery
of the run's task may reach the worker and decide that very run itself. Two parties, one failure, two refunds?

The refund index says no: the second `INSERT` of a refund for that run violates
`uq_billing_credit_entry_refund_run`. The first fix (`1652bc4`) catches that violation, reads the
constraint's name (never parsing the message), and turns it into `RunAlreadyRefunded`, which the sweep
treats like any other "someone else got there first" and moves on to the next run.

The interesting decision was *how far to roll back*. A SAVEPOINT would undo only the failed insert, and
that sounds tidy. But the losing transaction also holds the run it just marked failed, a change it
hasn't flushed. Keep that around and the sweep's next save flushes it and fails all over again, on a
different run's watch. So the repository rolls back **the whole transaction**. Losing the race means
losing everything you did in it.

Then T28's held spec ran the real thing and it still crashed, with a different exception:
`StaleDataError`, raw, from somewhere unexpected. The culprit was **autoflush**. The refund's very first
step is a *read* (load the credit account), and SQLAlchemy, trying to be helpful, flushes pending
changes before any query so the query sees them. The pending change was the run marked failed. Its
version was stale. So the version conflict blew up inside a read in the billing repository, before it
ever reached `runs.save`, the one place that knows how to translate it. The fix (`a19282d`) is two
words: the credit repository's reads run under `session.no_autoflush`. The conflict now surfaces where
the code expects it.

Lesson: autoflush means **any read can be a write**. When you translate errors at one specific
boundary, make sure the error can't leave through a side door first.

### The rollback that broke a test it didn't touch

The worker's repository commits on every save. With refunds in the picture, a failed save in the worker
now rolls back the whole transaction (otherwise a refund written before the save would ride along with
the next run's commit, refunding a run that never failed). Correct. And the moment it went in, an
unrelated sweep test went red with `MissingGreenlet`.

Why: the sweep loaded a list of runs, then worked through them. A full rollback **expires** every loaded
object, and an async session refuses to quietly reload one. The next run in the list was a ghost. The
fix belongs to the sweep, not the rollback: list **ids** first, then `find` each run fresh. One extra
primary-key read per stale run, on a job that touches a handful.

The plan said the rollback (T23) should land before the tailoring GREEN (T17). It couldn't: the
rollback is only safe once the ids-first loop exists, so it landed right after (`1b55fd0` →
`210179f`). That's an orchestrator's call the owner hasn't reviewed yet, and HISTORY.md says so.

### The GREENs that had to wait for the real adapters

A related ordering surprise. The application layer was skeletoned (T12) with placeholder adapters, and
the plan had the application GREENs land before the real database adapters. In practice the GREENs,
run against those placeholders, broke 49 other tests. And the pre-commit hook runs the **full** suite
on the working tree, so a GREEN can't be committed while any RED anywhere still fails. The answer was to
land the real mapping and repositories (T21, T22) first, then the GREENs. The hook is strict on purpose;
the plan just had to learn its shape.

### The sweep that said it did nothing

During the manual pass (T40), a refund was forced by stopping the worker and letting the lost-queued
sweep find the stranded run. The refund worked. The log line said `swept_count=0`. The line only counted the old kind of stuck run, not the new lost-in-the-queue kind.
A one-field fix (`54bfaf4`, `lost_queued_count`), but think about the 3 a.m. version: an operator
reading "0" while refunds happen, and concluding the sweep is broken. **A log line that undercounts is
worse than no log line**, because people believe it.

### Counters that can't lie about a rollback

A counter incremented in its own little transaction is easy and wrong: the fact rolls back, the count
stays. So every counter is an upsert on the **caller's** session that never commits by itself. A failed
run counts `runs_failed` in the same transaction as the refund and the failure; if that transaction
dies, all three vanish together. The tests prove it the hard way: they inject a fault on the database
connection *after* the counter's upsert and check that neither the refund nor the count survived.

And the counters hold no ids at all, just a day, a name and a number. That's not modesty: the guest
purge deletes guest rows after 24 hours, so a demand test that counts guests by their rows would count
nothing by morning. A number with no identity can outlive the purge without breaking its promise.

## Small decisions worth stealing

- **Keep a retired path, change its answer.** `POST /api/tailoring-runs` still exists and answers 403
  `account_required` to anything, before parsing a body. A deleted route would answer 405 to a browser
  still running yesterday's bundle, which reads like a bug. A 403 with a reason reads like a decision.
- **A distinct error code for "you need an account".** Not `not_signed_in`, because the auth machinery
  reacts to that one by trying to refresh a session the guest never had.
- **Plain text for the "after" score.** The "before" CV is flat text pulled out of a PDF. Scoring the
  tailored draft as Markdown would compare a suit to a photo of a suit. Converting it with the existing
  TXT renderer makes "judged the same way" true.
- **The verdict is domain code**, `ScoreComparison.between`, and it returns `None` when the model or
  prompt differ. Comparing scores from two different judges isn't a comparison.
- **Grants are CLI only, by id, dry run first**, and take the same lock as a charge, so they queue
  behind an in-flight request instead of racing it.
- **A new startup refusal, not a comment.** A queued run is declared lost after 30 minutes, which must
  stay longer than the broker's 10-minute redelivery window, or the sweep would refund a run the broker
  was about to retry. `create_celery` refuses to start otherwise: `check-settings` now has twelve.

## The numbers

- **Tailoring `POST` with 200 credit entries:** p95 29–33 ms (budget 300). Against `main` the charge
  adds about 10 ms p95 (budget 30). Mutation: a 40 ms sleep in the lock pushed the charge to 46.8 ms
  p95, and the test went red.
- **Credits page read (100 entries):** p95 7.3 ms. **92 days of counters:** p95 9.0 ms.
- **Before/after stability (T39, real calls, owner-approved):** 9 drafts scored 5 times each, every
  range 0, $0.033 in all. Draft 09 is missing because its tailoring timed out in `make eval` (1 in 10),
  a pre-existing latency problem, not this slice.

## The verify round: "paid for" is not "bounded"

The plan said the before/after comparison needed no rate limit: *the credit paid for it*. It sounds
airtight. You can't compare a run you didn't pay for, so the credit caps the cost. The reviewer pulled
on one thread and the whole sweater came off.

A credit buys a **run**. It doesn't buy a number of **attempts**. Two holes:

- **Fire ten requests at once.** Each one checks "is a score stored?", sees no, and calls Gemini. The
  database keeps the first answer and politely throws nine away, after we've paid for all ten.
- **Fail on purpose.** A failed score stores nothing, so the next request is a fresh miss. Forever.

And the damage isn't to the attacker's wallet but to everyone else's day. 5.1's daily spend cap is
*shared*: $2 a day across every user and guest. One script with one paid run could spend it by lunch,
after which every visitor's free fit score answers "Scoring is busy" until midnight UTC. A cap that
protects the bill but lets one user switch the product off for everyone else is a fuse with no
breaker per room.

The fix was boring on purpose: the Redis limiter that already guarded 5.1's per-IP route, keyed this
time on *(user, run, side)*, 3 per hour, failing **closed** because the cost is money. Two small
decisions are worth a second look:

- **The limiter runs first, before "is this even your run?".** Normally you'd say a rate limiter
  shouldn't leak whether something exists. Here it can't: the bucket is keyed on *your* user id, so a
  429 tells you only about your own behaviour. A stranger who knows your run id burns their own
  budget, not yours (and there's a test for exactly that).
- **The key is `user_id.value`, not `user_id`.** The first version formatted the dataclass, so the Redis
  key read `UserId(value=UUID('…'))`. That works until someone renames a field and silently resets every
  bucket. A key is an external format: build it from the raw value, like every other limiter here.

The lesson generalizes beyond credits: **"someone paid" answers *who may*, never *how often*.** Any
route that spends money on a vendor needs its own limiter, even behind a paywall.

## What a good engineer takes from this one

Money code is where "it works on my machine" goes to die, because the bugs are all about **two things
happening at once** and **things half-happening**. Every interesting story above is one of those: two
tabs, two refunds, a rollback that expires a list, a read that secretly writes, a counter that would
outlive its fact. The defences are old and boring: a statement instead of a balance, a lock and a
second look, unique indexes as the last word, one transaction per fact, and a mutation test for every
claim that a race is closed.

The other lesson is about plans. This slice's plan was good, and it was still wrong about commit order
twice. Both times the reality was recorded, the reason written down, and the owner asked to review it,
rather than the record bent to match the plan.

## What's next

`/verify` passed in round 2 (above), and the slice shipped on 2026-11-09 (PR #47). Its migration backfilled a credit for every existing
account in under a second, and the deploy window where the old API could briefly create uncharged
runs (they fail free, by design) lasted seconds: the smoke check found `/health/ready` green 4 s after it started. A short list waits for the owner: a constitution line about per-session tailoring limits that
no longer has a session to limit, the verdict wording (*above / below* instead of *higher / lower*,
because 5.1's no-gain scan bans "higher"), a guest run page that shows two offers at once, and tailoring
output that arrives without line breaks, which predates this slice.

# tailoring-preserve-cv-formatting: the CV that lost its line breaks, twice

*Implemented 2026-11-10 to 2026-11-11 (T1–T17). Not yet verified or released: `/verify` and the
release are next. No migration, no new route, no new screen.*

## What changed for a person using it

5.2's chapter ended on a loose thread: *tailoring output that arrives without line breaks.* You found
it during the production manual test, and added a second wish the same evening: *keep the headings and
bold of my original CV.*

After this slice:

- **A tailored CV keeps its lines.** The name, the title and the contact details sit on their own lines
  in the editor, the PDF and the Word file, instead of running together into one sentence.
- **A Word CV's headings and bold survive.** Upload a DOCX with *Experience* as a heading and your job
  titles in bold, and the tailored version comes back with the same headings at the same levels, and
  the same words in bold.
- **Old runs are fixed too**, with no migration. Open a run made last week and its lines appear. Opening
  it doesn't count as an edit, so nothing is saved behind your back.
- **A CV that comes back as one solid block is refused** and retried. If the retry is a block too, the
  run fails and the credit comes back, like any other broken answer.

## Two bugs wearing one coat

"The tailored CV has no line breaks" sounds like one bug. It was two, stacked, and the first one had
been there since slice 1.1.

### Bug one: the value object that ironed every CV

When you upload a CV, the text goes into a small domain type called `ExtractedText`. Its job is to tidy
up whatever pypdf or python-docx hands over. Since September its tidying was one line:

```python
" ".join(self.value.split())
```

That's the classic Python idiom for "collapse the whitespace". It's also an iron: `split()` with no
argument splits on **every** kind of whitespace, newlines included, so every line break in every CV
became a space. The DOCX extractor carefully joined paragraphs with `\n`. The PDF extractor carefully
joined pages with `\n`. And the value object flattened both, every time, for twenty-four slices.

So **the model had never seen a CV's lines.** It got your whole CV as one enormous sentence and was
asked to produce a nicely structured document from it. That it mostly did is a small miracle.

And here's the uncomfortable part: **the eval couldn't see it either.** The eval corpus's CVs are
Markdown files with real lines on disk. But the loader builds an `ExtractedText` from each one, the
same as the product does, so the eval fed the model the same flattened line. The test harness had
inherited the bug from the thing it was testing. It's like checking a scale by weighing the test
weight on the same scale: it agrees with itself every time.

The fix (`281c4c3`, ADR-0044) keeps the lines and still tidies inside them: each line's whitespace
collapses, blank-line runs shrink to one, the ends are trimmed. It's **idempotent**: feed it its own
output and nothing changes. That one property is why no migration was needed. Every CV stored before
this slice is one line, and one line is already "tidy" under the new rule, so it loads unchanged.

### Bug two: the line break that was only a suggestion

Even with flat input, the model often wrote the header like this, one fact per line:

```
# Jordan Rivera
Senior Backend Engineer
jordan@example.com | London
```

And the editor showed *Senior Backend Engineer jordan@example.com | London* on one line. Why?
Markdown. In CommonMark, a single newline inside a paragraph is a **soft break**: "the author pressed
Enter here, but join it with a space when you display it". That rule exists for people writing prose in
text editors that wrap at 80 columns. For a CV header it's exactly wrong. The editor, the PDF and the
Word export all honoured it faithfully. Only the plain-text download, which writes newlines as
newlines, ever looked right.

Your production run `01a1c765` had five of them. The very first one sat at character 12: right after
the name.

## The option that would have done nothing

Every Markdown library has a switch that sounds like the answer. markdown-it's is `breaks: true`:
"convert newlines in paragraphs into `<br>`". Flip it, ship it, done?

It would have changed nothing. We measured it in both containers before planning. In markdown-it,
`breaks` is a **renderer** option: the parser always emits a `softbreak` token, and only markdown-it's
own HTML renderer looks at `breaks` when it turns that token into text. This product never uses that
renderer. The editor feeds the tokens to prosemirror-markdown, and the exports walk them with three
small Python functions. None of them reads `breaks`.

So the fix went where the tokens actually flow, at the two seams everything already routes through:

- **Exports:** `normalize_to_grammar` turns every `softbreak` into a `hardbreak` (`1bf7617`). One branch.
  The PDF gets `<br />`, Word gets a break, and the three walkers' `softbreak` code became dead and was
  deleted.
- **Editor:** one line in the bridge's token map, `softbreak: { node: 'hardBreak' }` (`20f0692`). When you
  save, it writes the break back as a proper CommonMark hard break (backslash, newline), so the next
  load reads it the same way.

The lesson is small and very general: **an option's name tells you what someone hoped it did. Where the
code reads it tells you what it does.** Look before you flip.

## T1: asking production before believing the dev box

The plan rested on one dev run that showed soft breaks. A plan resting on one sample is a guess with a
nice font, so the very first task was yours: run a read-only query on the box against runs you had seen
as one paragraph, and paste back **counts only**, never text.

Two runs came back, and they disagreed:

- `01a1c765`: 39 newlines, 5 soft breaks, 0 sentences broken mid-way. The soft-break story, exactly.
- `01a1c740`: 3,708 characters, **0 newlines**, and a longest line of 3,708. Not soft breaks: the model
  had written the entire CV as one paragraph. No rendering change can fix that, because there's no line
  to render.

The plan had a gate for exactly this case, written before anyone looked: "flat output → reopen OQ-9".
You chose to **refuse** a flat answer. Better a retry (about 7 seconds) than a credit spent on a block of
text.

Where to put that check was the interesting decision. The obvious place is `TailoredCv`, the value
object for a tailored CV: "must contain a newline", an invariant, done. But `01a1c740` is stored in
production, and a domain invariant applies to **every load**, so that run would refuse to open. The
check went into the parser instead (`2f885ad`), the place that judges a fresh answer from the model, as
a new problem label, `document_flat`. The rule is about the model's behaviour today, not about what a CV
*is*. Old history stays readable.

## War stories

### The fakes that believed the old world

Changing what a value object does is like changing the time zone on a shared calendar: everything that
quietly assumed the old value is now off. Twice, a test helper had baked in "CVs are flat":

- **The fit-score runner's fake** (`4004ac5`) found each CV inside a prompt by searching for
  `ExtractedText.value`. But the scoring prompt carries the CV through `CvForScoring`, which still
  flattens. While both were flat, the search matched. The moment `ExtractedText` kept lines, the fake
  found nothing and ten tests went red. Worse, the "the prompt leaks no other CV" check would have
  passed for the wrong reason, because it searched for a string that could no longer appear.
- **The Gemini adapter's stub answer** (`c5a503b`) was a CV of 450 letter `a`s, no newline. After the
  new rule, that's a flat CV. Three tests failed for a fixture reason, not a code reason.

Both were fixed **in their own commits, before the GREEN**, so the GREEN commits edit no tests, the
discipline this project lives by. The takeaway: when you change how a value is normalized, or what a
parser accepts, grep the fakes for anything derived from the old shape before you run the suite.

### Two REDs that counted wrong

Red-first tests are written before the code, so sometimes they're wrong. Twice here:

- An HTML assertion expected `<br />` directly followed by the next line, but the renderer has always
  written `<br />` and a newline. A DOCX assertion expected a role's three lines as separate paragraphs,
  when the fixture makes them one paragraph with breaks (`d37856c`).
- A frontend test counted **five** soft breaks in the shared fixture. There are four. `# Jordan Rivera`
  is a heading, and a heading is always one line: the newline after it ends the block, it doesn't
  "soften" (`b6c98ad`). The Python twin of the same fixture already said four.

Each correction got its own commit, and each was re-run to prove it still failed on the old code. A
corrected RED that no longer fails isn't a test any more, it's a decoration.

### python-docx's hidden runs

The Word extractor now writes Markdown: a `Heading 1` paragraph becomes `# `, list styles become `- `,
and bold runs are wrapped in `**`. Three surprises from python-docx (`31ad7f4`):

- **`paragraph.runs` skips hyperlinks.** A run inside a link is a different XML element, and `runs`
  quietly leaves it out, even though `paragraph.text` includes it. Walk runs for bold, and the linked
  e-mail address in the header vanishes. The extractor walks `iter_inner_content()` and steps into each
  hyperlink's runs.
- **A Word file with no body** blows up while listing paragraphs. That read stays outside the
  "formatting is best-effort" fallback on purpose, so a broken file is still reported as broken, not
  rescued as an empty CV.
- **`Heading 0` exists in the wild.** The pattern starts at 1, so it's plain text, and anything past 6
  is clamped to 6.

And the safety net: if reading any style or run throws, the **whole** document falls back to plain lines,
the upload still succeeds, and one log line records the exception's class name. Formatting is a bonus;
it never costs anyone their upload.

### The regex that was 30% over budget

The plan proposed the obvious regex for "collapse whitespace but not newlines", `[^\S\n]+`. It's correct.
It also took about **33 ms** on the stress case (a 250,000-character text of 25,000 lines) against a
25 ms budget, and this runs on every load of a saved CV. The shipped version splits into lines and uses
the old idiom per line, `" ".join(line.split())`: plain string methods written in C, about **5 ms**. The
same idiom that caused the bug, used one line at a time, became the fix.

## The numbers

- **T15, the eval** (owner-approved, prompt v5, 12 calls): 10 of 11 pairs succeeded, **0 flat**. The new
  Markdown CV (pair 11) kept **7 of 7 headings and 12 of 12 bold spans**. Name fidelity, employers and
  the foreign-organisation checks all passed. Pair 09 timed out twice, exactly as it did on 2026-11-08:
  its posting is the longest in the corpus, and that latency predates this slice. Median 5.7 s, p95
  6.7 s on the ten.
- **T16, by hand on the dev stack** (one call, a synthetic Word CV): 7 headings and 4 bold in, 7 headings
  and 4 bold out, 0 soft breaks; the editor showed them at the right levels; opening saved nothing. A
  last-week run with 3 soft breaks now renders 3 line breaks in the PDF's HTML and 3 in Word, where it
  rendered 3 spaces before.

## What a good engineer takes from this one

**Check what actually crosses the boundary, not what your fixtures contain.** For two months of evals and
thousands of tests, everyone could see the CV files had lines. Nobody printed what reached the prompt. The
bug lived in the gap between "the input looks right" and "the input arrives right", and only a question
about production ("why is *this* run one paragraph?") made anyone measure the second.

The other habit worth copying is T1's gate: **write down what each possible answer will make you do
before you look.** When production came back with a case the plan hadn't hoped for, there was no debate
and no bending the data. The table said "reopen OQ-9", so OQ-9 was reopened.

## `/verify`: the budget no mutation could break

`/verify` passed on its first round: every gate green, the reviewer found nothing serious, and every RED
had its failure on record with no GREEN touching a test. The interesting part was AC-4.

The 25 ms load budget held easily: about **6 ms** in the container. But the spec also asked for proof
that the check could fail, by putting back the regression it guards against, a per-character Python
loop, and watching it go over. It didn't. A loop added on top took about 16 ms; the whole normalization
rewritten character by character took about 19 ms. **Both pass a 25 ms test.** The arithmetic was there
all along: 2.2's lesson priced that loop at 0.4 s per 10 million characters, which is 10 ms for
250,000. The budget was set too loose to see the thing it was named after.

It's a smoke alarm mounted in the next room. It isn't broken, and the house isn't on fire, but it
can't tell you about the fire it was installed for. You chose to accept the budget as held and write
the measurement down (ADR-0044 §1): the code is about four times inside the limit, and the next person
who needs a real guard here should compare against a per-character version (a ratio), not a stopwatch,
because a ratio doesn't care how fast the machine is. **The lesson: a performance test isn't proven by
passing; it's proven by failing when you break it on purpose.** Twice now in this project (1.6's loop
test, and this) the deliberate break is what showed a check that couldn't fail.

Two smaller notes went into ADR-0044 as accepted limits. The 200-character minimum now counts `#`
and `**` in a Word CV, and bold text touching punctuation isn't always valid Markdown. Neither matters
while only the model reads the text. Uploads stayed fast: p95 0.047 s for the sample Word file and
0.060 s for a heavily formatted one, against a 3 s budget.

## What's next

The release (the merge waits for your approval), then AC-25: you rerun T1's query on runs made after
it. Flat runs can't succeed any more, so they'll show up as failed v5 runs, and that count says how
often the model still writes one block. The fit-score measurement grew with the corpus (64 scores, at
most 128 calls). Carried, not fixed: pair 09's latency, the admin CV page not checked by hand, five
over-long comment lines, and the export screen saying "Waiting for a worker…" for about 15 seconds on
a PDF that rendered in 182 ms, because of how often it polls.

# posting-company-name: whose name is on the folder?

*Released 2026-12-18 (PR #50, `c314fca`, run 50269577238) after `/verify` passed in round 1.*

Open your board and read the cards: *"About us: We are a fast-growing…"*, *"About us: Join a team
that…"*. Every company writes the same first sentence, so the first sentence is what every card
showed. You asked for the obvious thing: a **Company** field next to the posting. It is optional, and
when it's empty, FixCV should work the company out. If that fails, it falls back to the job title.

## A guess lives where it was made

The tempting design is to write the guessed company onto the job posting. The posting is where the
company "belongs", right? Three facts in the code said no:

1. **The posting already exists when the guess arrives.** You capture the posting first, and only
   then does a run read it and produce the guess. The posting is immutable by design (J-3), so writing
   to it later means building a mutator for a thing promised never to change.
2. **One posting can have several runs.** "Try again" reuses it. If run one says "Spotify" and run
   two says "Spotify AB", whose guess goes on the posting? Somebody's answer gets thrown away.
3. **The board and history already show runs, not postings.** One card is one run, and so is one
   history row.

So the guess lives **on the run that made it** (ADR-0045), right next to the token counts and the
model name. Think of a filing clerk who writes the company on the folder's sticky note. The note
belongs to the clerk's attempt, not to the original letter in the folder. A second clerk gets a second
sticky note, and nobody has to rub out the first. The SQL query then picks the label: your typed
company always wins, then this run's guess, then the job title.

It also costs nothing extra. There's no second AI call: the tailoring call already reads the whole
posting, so it now also returns two small optional fields. If either one comes back missing,
blank, too long or full of junk, it quietly becomes "no guess". **A guess can never fail a run.** You
would not want to lose a good tailored CV, and the credit you paid for it, because the model was
unsure of a company name.

## The TAB in the title

The tests for "the model returned junk" (T11) included one where the job title contained a TAB
character, and they expected it to be refused. It wasn't. `PostingTitle`, written back in slice 1.2,
**collapses all whitespace into single spaces before it checks anything**. That is sensible for a page
`<title>` spread over two indented lines. A TAB is whitespace, so `"Senior\tEngineer"` simply becomes
`"Senior Engineer"`, a perfectly good title. The test was wrong, not the code, and it was corrected in
its own commit (`1dc2fbc`) using NUL and DEL instead, which really are refused.

The new `CompanyName` deliberately does the opposite: it checks for control characters **before**
collapsing whitespace. So a TAB in something you type is refused rather than silently turned into a
space. Two value objects, two orders, both on purpose. The lesson: **the order of "clean, then check"
is itself a rule.** Read it before you write a test about it.

## The fallback that almost went missing

The plan said the server would hand the page title over inside `job_title` (guessed title, else the
fetched page title), so the browser could drop the old `title` from its chain. During the frontend
RED tests (T20) the coordinator caught the gap. For a few minutes during every deploy, the new website
can talk to the **old** API, which sends no `job_title` at all. Old rows also have no guesses, because
nothing was backfilled. Without `title` in the chain, a card that said "Senior Backend Engineer"
yesterday would suddenly show *"About us: We are…"*. So the chain kept it: company → job title →
page title → preview (`a8ca932`, ADR-0045 amended). Keeping an extra fallback cost one `??`, and
dropping it would have changed every old card.

## The numbers

The eval (11 real calls, which you approved) got the company right on **11 of 11** pairs and made none
up. The job title matched on 10 of 11; the odd one was a long nursing title with an em dash. Every run
succeeded, including pair 09, which timed out under v5. Speed: p95 **6.6 s** against the 15 s budget.
The two extra output fields barely register.

## What to take from it

- **Put a fact where it is produced**, not where it is displayed. Display is a query's job.
- **An optional answer from an AI must degrade, never fail.** Required fields refuse, and optional
  fields shrug.
- **Every deploy has a moment when old and new code talk to each other.** Your fallbacks are for
  that moment.

# Umami: counting visitors without inviting a stranger

FixCV now loads your self-hosted Umami script, which lives on the same server as the app, from
`index.html`. The app is a single page, so that one tag covers every screen. The interesting part is the build's
bouncer: `check-dist-hosts.mjs` refuses any page that makes the browser fetch from another host, and
it refused this one too. Rather than loosen the rule, it gained a second, tiny list (`FETCHED_ALLOWED`)
of hosts the browser fetches from **on purpose**, and ADR-0036 got an amendment saying why this one
is fine: same box, same operator, no vendor in the middle. The lesson: **when a guard blocks
something legitimate, add a named, reasoned exception, never a hole.** The amendment also says when
it stops being true (Umami moving to someone else's machine), which is what keeps an exception
from rotting into a habit. One trade-off is kept on purpose: the page sends no referrer, so Umami
never learns where visitors came from.

# The board that stopped scrolling sideways

Six columns looked like a kanban board and behaved like a spreadsheet you could only read through a
letterbox: on a laptop, half your applications sat off-screen to the right. The fix was not a cleverer
board but a humbler one: **one list, a tab per status, fifty rows a page, and a plain `<select>` to
change a status.** Drag-and-drop went with the columns, and nobody will miss writing the keyboard
fallback for it again. The whole slice is frontend-only: the server already sent every card sorted by
change date, so the browser filters, sorts a copy and slices, all in one small pure module
(`boardList.ts`) that a test can hammer with 50/51/100/101-card boundaries without rendering a thing.

Two habits worth stealing. **State that should survive a reload goes in the URL**: `?tab=applied&page=2`
makes Back, reload and a bookmark work for free, and the parser treats every value as hostile (an
unknown tab is All, `?page=1e9` is page 1, a page past the end is clamped with `replace` so Back
doesn't bounce you into a page that no longer exists). And **focus has to go somewhere when the thing
you were holding disappears**: change a card's status on the *Applied* tab and the row vanishes, so
the code notes the row's neighbours *before* the move and hands focus to the next row, else the
previous one, else the panel. A keyboard user who loses focus to `<body>` has effectively been
teleported to the top of the page.

The best catch of `/verify` wasn't in the code at all. The spec said "sort by change date" and, in the
same sentence, "a status change does not reorder All". Changing a status *is* a change, so the row
jumps to the top; no implementation could satisfy both halves. The tests had quietly followed the
first half. **When the spec and the code disagree, somebody has to decide on purpose which one is
right**, or the next person "fixes" whichever one they read first. Here the owner picked the code, and
the spec was amended to say what the product actually does.
