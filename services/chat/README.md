# Chat service

The chatbot itself: the page students type into, and the service behind it that takes a message and
works out what to say back.

## The page

Open the service's address in a browser: `https://chat.eam.test` for the copies running in the cluster (see "In the cluster" below), or http://127.0.0.1:8000 when run on your own PC. The page is
plain HTML, CSS and JavaScript in `src/chat/web/static/`, with no build step and nothing loaded from any
other site. It keeps the conversation only in the page's memory, so reloading or "New chat" clears it.

Under each reply that gives advice the page says what it rests on: the help library (with the pages,
so the student can check), general IT knowledge that was not checked against the library, or both.

When a reply offers IT staff, or the student presses "Ask IT staff" (always there, beside Send), the
page shows what staff would be told and asks "Pass this to IT staff?" with "Yes, pass it on" and "No,
keep trying". No closes the card and the chat carries on. Yes opens a short form: an email address to
reply to, a tick box to include the conversation (unticked to begin with), "Send to IT staff" and
"Cancel". Sending makes a ticket and gives the student a reference such as `IT-7K3F-Q9XD`. The form
says, before the address is asked for, that in this pilot no real IT Help Desk reads the tickets.

## Tickets

A ticket is the only thing the service stores about a student. It holds the problem in a sentence or
two, its category, what was already tried, the reply address, and the conversation only if the student
ticked the box.

Staff read and close tickets from a command line (there is no staff web page, because that would need
staff sign-in). Against the cluster, use `infra\platform\chat\Invoke-TicketTool.ps1`, which runs the
same commands under the staff login. From this folder on a PC it needs `DATABASE_URL`, like the other
tools below (the development tunnel gives the owner's login):

| To do this | Run |
|---|---|
| List open tickets, oldest first | `.\.venv\Scripts\python.exe -m chat.tickets list` |
| Show one in full | `.\.venv\Scripts\python.exe -m chat.tickets show IT-7K3F-Q9XD` |
| Close one | `.\.venv\Scripts\python.exe -m chat.tickets close IT-7K3F-Q9XD` |
| Delete every ticket more than 90 days old | `.\.venv\Scripts\python.exe -m chat.tickets purge` |

How long things are kept:

- Closing a ticket deletes its reply address and its conversation. The database itself refuses to
  keep either on a closed ticket (see `src/chat/tickets/schema.sql`).
- `purge` deletes every ticket older than 90 days, open or closed. In the cluster a job runs it every
  day at 03:15. On your own PC nothing runs it for you.

What to know before trusting what a ticket says:

- Every field came from a browser. A ticket can be sent for an offer the chatbot never made, and the
  "Assistant" lines of an included conversation are whatever the browser sent. The staff tool says so,
  and shows any character that could act on a terminal as a visible code.
- The summary is checked for email addresses, phone numbers, usernames, student numbers and passwords
  and refused if one is found. That check catches common forms, not everything.
- An included conversation is stored as the student typed it. If they typed a password, it is in the
  ticket until the ticket is closed.

What it does not protect against yet:

- Anyone can send tickets: there is no sign-in and, until the entry point limits it, no limit per
  person. To stop this filling the disk, no more than 2,000 tickets can be open at once; past that,
  new tickets are refused ("not available") while answers from the help pages carry on. So a flood
  can block tickets, but not the whole chatbot.
- If the database is slow to confirm, a student can be told "not available" for a ticket that was in
  fact stored, and sending again makes a second one.
- Tickets are in the nightly off-site backup with the rest of the database (`infra/README.md`, "The off-site backup"), so a ticket deleted or closed during the day can still be in the last seven backups.
- The page does not say how to reach the IT Help Desk by other means. That needs SHU's real contact
  details, checked.

## Calling it

`POST /api/chat` with the whole conversation so far. The service remembers nothing between requests.

```json
{"messages": [{"role": "student", "text": "I can't connect to eduroam."}]}
```

Add `"wants_staff": true` when the student has asked for staff with the page's button: the service
then makes the offer itself, whatever the model would have said.

It answers with a reply, what the reply rests on, the library pages it used, and, when the reply offers
IT staff, what they would be told (nothing has been sent to staff at that point):

```json
{"reply": "...", "basis": "library", "sources": [{"title": "...", "url": "...", "licence": "..."}], "handover": null}
```

`basis` is `library` (every piece of advice is in the pages listed), `general` (the model's own
knowledge of IT, not checked against the library), `mixed`, or `none` when the reply gives no advice.
`sources` is empty unless it is `library` or `mixed`.

`POST /api/tickets` when the student accepts an offer. The `handover` is the one from the chat reply,
sent back unchanged; it is checked again as if new. `messages` is stored only if `include_conversation`
is exactly `true`. The answer is `201` with `{"reference": "IT-7K3F-Q9XD"}`.

```json
{"handover": {"category": "wifi", "problem_summary": "...", "steps_tried": []},
 "contact_email": "student@example.ac.uk", "include_conversation": false, "messages": []}
```

Every failure has the same shape, with a message that is safe to show the student:

```json
{"code": "unavailable", "message": "The IT help assistant is not available at the moment. Please try again in a minute."}
```

| Status | `code` | When |
|---|---|---|
| 422 (or 400) | `invalid_request` | The request is not in the agreed shape, or a message is empty or too long |
| 405 | `invalid_request` | The address exists but not for that method; the `Allow` header says which it takes |
| 404 | `not_found` | There is nothing at that address |
| 413 | `too_large` | The request is larger than a full conversation could be |
| 503 | `busy` | This copy of the service already has its limit of requests in progress. `Retry-After: 5` |
| 503 | `unavailable` | The model, the embedding model or the database cannot be reached, or no reply was ready within 75 seconds. `Retry-After: 30` |
| 500 | `internal_error` | A fault of ours |

The chat page asks for the reply as it is written. A caller that sends `Accept: text/event-stream`
gets a stream of events, each a line `data: {...}` and a blank line: `stage` (which step has begun),
`text` (the next part of the reply, already through the checks), `retract` (take down the text so
far), and last either `reply` (the same fields as the JSON above) or `error` (`code` and `message` as
in the table). The text events are a preview; the `reply` event is the reply. A request that cannot
be used is still refused with an ordinary 422 before any stream begins. The events are described in
`src/chat/web/stream.py`, and `evals/conversations/arrival.py` times them against the live service.

`GET /healthz` says the process is running. `GET /readyz` says the database can be reached. The exact
contract is published by the service at `/api/openapi.json` and pinned by `tests/test_web_contract.py`.

A student's message may be up to 2,000 characters. A reply may be up to 4,000, and the page sends
earlier replies back as part of the conversation, so that is the limit for an `assistant` message.

What it does not protect against yet. These belong at the cluster's entry point (Traefik) and must be
in place before it is opened to students:

- No limit on how many requests one person may send. In the cluster the entry point now refuses
  requests that come too fast (20 a second, counted by each of its three copies), but it cannot tell
  visitors apart: the load balancer hides their addresses from it. So the
  limit protects the service as a whole, and one sender can still use up everyone's share.
- No time limit on a slow sender, and no limit on open connections. Someone sending a request a byte
  at a time holds a connection open. (The web server's own connection limit was tried and removed:
  past the limit it refused every request, not only the extra ones.)
- A whole-reply (JSON) request whose sender has gone away still runs to the end and keeps its place
  among the requests in progress until then (a few seconds; at most the 75-second limit). A streamed
  one is stopped when its reader leaves.

## What happens to one message

1. **Check it.** A conversation comes from the browser, so it is checked for size and shape first (`conversation.py`).
2. **Search.** The student's words are compared by meaning with every stored help-page passage. Only passages that are close enough are kept (`retrieval.py`).
3. **Check each passage.** Closeness in meaning is not the same as answering the question: a page about the password of a personal computer is very close to a question about a university password. So the language model is asked one narrow question, apart from the conversation: which of these passages are about the same system and the same task as the question? It can only reply with their numbers. The rest are dropped, and if its reply cannot be used all are dropped (`page_check.py`). This is one more request to the model for every search that finds something.
4. **Reply.** The language model is shown the passages, if any, and the conversation, and writes its reply in its own words (`prompting.py`, `decide.py`). It may use its own knowledge of IT when the library has nothing, ask the student a question, or ask for one more search with better words. A reply is sent back to it once, and failing that replaced by the service's own words, if it is empty, too long, or contains a web address, email address or phone number that is neither in a library passage nor something the student wrote (`contact_details.py`).
5. **Read it again.** A separate request to the model, apart from the conversation, reads the finished reply against the passages and reports five things: whether it gives advice, which passages that advice is in, whether it goes beyond them, whether it offers IT staff, and whether the student's situation needs staff (`second_reading.py`). If it needs staff and the reply did not offer them, the service adds the offer. The label under the reply and the list of sources come from this, not from the model that wrote the reply. If the reading cannot be used, the label is "general knowledge".
6. **Write the note for staff,** only if the reply offers staff or the student pressed "Ask IT staff": a third request produces the summary, what was tried and the category (`handover.py`, `tools.py`). A summary containing something that looks like an email address, phone number, username, student number or password is refused (`privacy.py`), with one chance to correct it; failing that a plain fixed note is used. That check catches common forms only.

So one message usually costs two to four requests to the model, up to six in the rare case of a second search that ends in an offer of staff, and one more for each reply or note sent back for correction. All of them together have 75 seconds.

What this does not prevent:
- Advice from the model's own knowledge can be wrong. It is labelled as unchecked; nothing checks it.
- The label is a judgement by the language model. It can call advice "from the library" that is not, or show no label on advice.
- The passage check is also the model's judgement, so it can let a wrong page through or drop a right one.
- The model does not always offer staff when it should. The button does not depend on it.

Until 2026-11-29 the model could answer only from a help page and otherwise had to hand over. The reasons for the change, and what was tried and dropped, are in `notes/decisions.md`, D-037.

## Layout

| Path | Job |
|---|---|
| `src/chat/conversation.py` | The shape of a conversation and the limits on it |
| `src/chat/retrieval.py` | The search step and the "close enough" limit |
| `src/chat/page_check.py` | The second look at what search found: is each passage about the student's problem? |
| `src/chat/embedding.py` | Turns text into numbers that capture meaning |
| `src/chat/knowledge/` | Reading help pages, splitting them into passages, storing and finding them |
| `src/chat/loader/` | Fetches a source of help pages and loads it |
| `src/chat/llm/` | Talking to the language model, behind one small interface |
| `src/chat/prompting.py`, `decide.py` | What the model is told, and turning what it sends into a reply or one more search |
| `src/chat/contact_details.py` | Finding web addresses, email addresses and phone numbers the model may have made up |
| `src/chat/second_reading.py` | Reading each reply again: what it rests on, and whether it offers staff |
| `src/chat/handover.py` | Writing what IT staff would be told |
| `src/chat/tools.py`, `privacy.py` | The two requests the model may make (search again, the note for staff), and the checks on them |
| `src/chat/answer.py` | One message handled start to finish |
| `src/chat/schema.py` | The command that creates the tables |
| `src/chat/runtime.py` | Starts a command-line tool with the event loop the database driver needs on Windows |
| `src/chat/database.py` | The pool of connections to PostgreSQL, shared by the help pages and the tickets |
| `src/chat/tickets/` | Hand-over tickets: the rules, storing them, and the staff command |
| `src/chat/web/` | The HTTP layer: addresses, the request and reply shapes, the reply sent as it is written (`stream.py`), the size limit, settings, start-up |
| `src/chat/web/static/` | The chat page: `main.js` (the conversation), `api.js` (talking to the service), `render.js` (drawing messages safely), `handover.js` (the Yes / No choice and the form to send a problem to staff), `dom.js` (making elements from text) |
| `tests/` | Unit tests. None need a model; the few that need the database are skipped unless `DATABASE_URL` is set |
| `tests/browser/` | The page driven in a real browser (Playwright), against the real service with a stand-in model |
| `tests/cluster/` | Two checks of the page as the cluster serves it; skipped unless `CHAT_CLUSTER_ENTRY` is set |
| `evals/` | Measurements against the real model and database |
| `scripts/` | Development helpers |

## In the cluster

`infra\platform\07-chat-service.ps1` builds this folder into a container image (`Containerfile`) and runs
three copies of it, one on each node, at `https://chat.eam.test`. `infra\tests\Test-ChatService.ps1`
checks the result. The definitions are in `infra\platform\chat\chat-service.yaml`.

- The copies get the database's address and login from the cluster, check the database's certificate,
  and may connect only to the database and to the AI model on the PC.
- The AI model stays on the PC's graphics card. Until `infra\host\01-open-model-to-cluster.ps1` has
  been run (once, as administrator) the cluster cannot reach it, and every question gets "not
  available at the moment" after about five seconds. The page and tickets work regardless.
- Each program has its own database login with only the rights its job needs (decision D-036,
  `infra\platform\chat\grants.sql`). The service's login reads help pages and adds tickets; it cannot
  read a ticket back. The tables are created beforehand by a short job (`python -m chat.schema`).
- Staff commands therefore do not run inside a copy of the service. They run under the staff login:
  `..\..\infra\platform\chat\Invoke-TicketTool.ps1 list` (also `show <reference>`, `close <reference>`).
- The image contains only what the service needs to run. Tests and the measurements in `evals/` still
  run from this folder on a PC.

## Setting up on a Windows PC

```powershell
cd services\chat
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c requirements.lock -e ".[dev]"
.\.venv\Scripts\python.exe -m playwright install chromium
```

`requirements.lock` fixes the version of every library, including the ones our own dependencies pull
in. After adding or upgrading a dependency in `pyproject.toml`, write it again with
`pip freeze --exclude-editable` and keep the three comment lines at its top.

## Running things

All tests, including the browser tests (about three minutes; nothing else needs to be running). The
browser tests run in Chromium. Playwright's Firefox did not start on the build PC, so the page has not
been tested in Firefox or Safari:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Everything below needs Ollama running on this PC with the models pulled (`qwen3.5:27b`, `bge-m3`), and,
where the database is involved, a tunnel to it. The leading dot matters; it sets `DATABASE_URL` for your session:

```powershell
. .\scripts\Connect-DevDatabase.ps1
```

Once `infra\host\01-open-model-to-cluster.ps1` has been run, Ollama answers on the cluster network's
address and no longer on `127.0.0.1`. Tell the tools below where it is first:

```powershell
$env:OLLAMA_URL = 'http://10.50.0.1:11434'
```

| To do this | Run |
|---|---|
| Create the tables (safe to repeat) | `.\.venv\Scripts\python.exe -m chat.schema` |
| Load the help library (every source it is made of) | `.\.venv\Scripts\python.exe -m chat.loader library` |
| Load or refresh one source | `.\.venv\Scripts\python.exe -m chat.loader ncsc` |
| Remove a source's pages | `.\.venv\Scripts\python.exe -m chat.loader --remove gnome-help` |
| Ask one question | `.\.venv\Scripts\python.exe scripts\ask.py "my wifi keeps dropping out"` |
| Start the service on this PC (http://127.0.0.1:8000) | `.\.venv\Scripts\python.exe -m chat.web` |
| Measure search on the current library | `.\.venv\Scripts\python.exe evals\retrieval\measure_library.py evals\conversations\measure-1.json` |
| Hold a set of scripted conversations with the running service, then mark them | `.\.venv\Scripts\python.exe evals\conversations\talk.py --script evals\conversations\measure-1.json --prefix my-run- --label first`, then `evals\conversations\mark.py evals\conversations\measure-1.json <the file talk.py wrote>` |
| Measure search on the first library (the GNOME pages, no longer loaded) | `.\.venv\Scripts\python.exe evals\retrieval\run.py` |
| Measure the whole chatbot on 70 conversations | `.\.venv\Scripts\python.exe evals\end_to_end\run.py --model qwen3.5:27b --cases evals\end_to_end\cases-2.jsonl --label my-run` (add `--page-check off` to measure without the passage check) |
| Measure the copies running in the cluster, through HTTPS, on the same conversations | `.\.venv\Scripts\python.exe evals\end_to_end\run_http.py --cases evals\end_to_end\cases-2.jsonl --label my-run` (needs neither the tunnel nor `OLLAMA_URL`) |

`measure_library.py` always writes to `notes/evidence/assets/2026-11-29-testing-measure-search.json` and `.txt`,
the recorded result of that day: put the recorded files back afterwards with
`git checkout -- notes/evidence/assets/2026-11-29-testing-measure-search.*`. `talk.py` without `--prefix`
names its file as the runs of 2026-11-29 were named.

The last two measurements mark the behaviour the chatbot had until 2026-11-29 (answer from a page, or
hand over) and would mark most replies of the conversational design (D-037) wrong; their past
results are in `report-pack/08-test-results.md`. The conversational design is measured with the
scripts in `evals\conversations\`: `talk.py` holds the conversations, `mark.py` marks them against
the outcomes written beforehand in `measure-1.json` to `measure-3.json`, and `summarise.py` prints a
transcript with timings.

The five sets of cases (`cases.jsonl` to `cases-5.jsonl`) were each written for independent testing, without
sight of the code. Once a set's failures have been used to change the code it no longer gives a fair
accuracy figure; a new one has to be written.

Set `$env:PYTHONIOENCODING='utf-8'` first if output contains characters your terminal cannot show.

Settings for the service, all read from the environment: `DATABASE_URL` (required), `OLLAMA_URL`,
`CHAT_MODEL`, `CHAT_HOST` (default `127.0.0.1`, so it is not open to the network unless you say so),
`CHAT_PORT` (default 8000), `CHAT_MAX_IN_FLIGHT` (default 8).

## The help library

39 pages, 859 passages, loaded on 2026-11-29 from three sources whose terms allow reuse. Each stored
page keeps its address and licence, and both are shown with any answer that uses it.

| Source | What | Licence |
|---|---|---|
| `ncsc` | 27 pages of UK National Cyber Security Centre guidance for individuals: phishing, hacked accounts and devices, passwords, 2-step verification, scams, second-hand devices, backups | Open Government Licence v3.0 |
| `microsoft-windows` | 11 Microsoft troubleshooting articles for Windows 10 and 11, read from the public repository they are written in and shown at their address on Microsoft's site | CC BY 4.0 |
| `nist` | NIST SP 800-63B, the guideline on passwords and sign-in | Public information (NIST) |

The sources, their pages and the date each licence was read are in `src/chat/loader/sources.py`; what
was looked at and left out, and why, is in `notes/decisions.md`, D-038. Two more sources are described
there and not loaded: `wikipedia` (it refused the loader) and `gnome-help` (the Linux desktop pages
the chatbot was first built on).

It is thin where students most need it: nothing on Mac, iPhone, Android, printers, Office or any
university's own systems. Those answers come from the model's own knowledge and are labelled so.

## Things to know

- The tunnel is for development. In the cluster the service reaches the database directly and must
  carry the label `chatbot/db-access=true`.
- Do not name a setting after the service. Kubernetes gives every pod a variable called `CHAT_PORT`
  for a service called `chat`, which collided with our own `CHAT_PORT`; the definitions switch those
  variables off.
- The "close enough" limit in `retrieval.py` was set for this content and must be measured again when
  the content changes.
- On Windows the database driver needs a different event loop from Python's default; `runtime.run`
  takes care of it. Use it in any new command-line entry point.
