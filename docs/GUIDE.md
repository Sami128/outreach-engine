# Outreach Engine: full guide

The detailed guide to running and configuring the app on your own computer. (The app was called Marketing Engine while it was built; the folder and some file names still use that name.) The project write-up is in the [README](../README.md).

Standalone marketing agents built on the Anthropic API, ported from an agent
system originally built in Claude Cowork.

There are two agents. They share one brand brain, one LLM client and the same
research tools.

The first writes a **weekly competitive brief**. It reads a "brand brain"
(four markdown files describing a consultant's voice, offers, ideal client and
content examples), researches each tracked competitor with Claude's built-in
web search and web fetch, compares against the previous brief, and saves a
dated markdown brief.

The second drafts **lead follow-up emails**. It reads a CSV of leads, researches
each one in its own request, and writes a short email in the consultant's
voice. Every draft goes into one file for review. Nothing is ever sent.

Both agents run from the command line. A local **web app** is being built on
top of them, page by page; see [Web app](#web-app).

It can also import leads from Google Sheets and put reviewed drafts in Gmail.
Planned next: Google Drive, and a schedule.

## Requirements

- Python 3.11 or newer
- An Anthropic API key
- Node.js 20 or newer, only for the web app

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and replace the placeholder with your key. `.env` is git-ignored.

Then add your four brand-brain files to `brand-brain/`:

| File | What it holds |
| --- | --- |
| `voice-guide.md` | how the consultant writes |
| `offers.md` | the services on offer |
| `ideal-client-profile.md` | who the consultant wants to work with |
| `content-examples.md` | samples of past content |

Any other `.md` file in that folder is loaded too. A missing or empty file
produces a warning, and the model is told which files it does not have, so it
does not guess their contents. A run with no brand-brain files at all stops
before it spends anything.

The folder's contents are git-ignored, so they are never committed. Their full
text is sent to the Anthropic API on every run, as part of the prompt.

## Run

```bash
python -m src.competitive_brief              # research and save the brief
python -m src.competitive_brief --dry-run    # print the prompt, no API call
python -m src.competitive_brief --model claude-opus-5-5   # one-off model override
python -m src.competitive_brief --no-baseline   # ignore the previous brief
python -m unittest discover -s tests         # run the tests (no API calls)
```

Briefs land in `outputs/competitive-brief-YYYY-MM-DD.md`. A second run on the
same day writes `-v2`, then `-v3`, and so on, taking the lowest free name.
Nothing is ever overwritten.

While it runs, the terminal shows each search query. It ends with a summary:
the file path, any warnings, the brief's Executive Summary and headings, token
counts, searches used out of the budget, and an estimated cost.

| Exit code | Meaning |
| --- | --- |
| 0 | A complete brief was saved, or a dry run finished. |
| 1 | The run failed. One line says why (config mistake, missing key, API error). If a brief existed but could not be saved, it is printed to stdout. |
| 2 | The command line was wrong. |
| 3 | A brief was saved but is incomplete or possibly incomplete. The file says so. |
| 130 | Interrupted with Ctrl-C. Nothing was saved unless a `Saved:` line was printed. |

No text the model wrote is thrown away once a run has been paid for. If the
model wrote text with headings before its last tool call, that text is not in
the brief: it is kept in `outputs/competitive-brief-notes-YYYY-MM-DD.md`, the
brief is marked possibly incomplete, and the exit code is 3. The same notes
file is written when a run fails after the model had already written text,
including a connection that drops while the brief is streaming. If a file
cannot be written, the text is printed to stdout instead.

## Lead follow-ups

```bash
cp data/leads.example.csv data/leads.csv        # then put your own leads in it
python -m src.lead_followup                     # every lead in data/leads.csv
python -m src.lead_followup --leads path/to/file.csv
python -m src.lead_followup --limit 2           # only the first two, for a cheap trial
python -m src.lead_followup --dry-run           # print the first lead's prompt, no API call
```

The leads file needs five columns: `Name`, `Company`, `Role`, `Source`, `Notes`.
Only `Name` must be filled in. A lead with empty `Notes` is still processed,
with a warning. `data/leads.csv` is git-ignored because it holds real people's
details; the example file is made up.

- **One lead per request.** Each request is the agent instructions in
  `agents/lead-gen-agent.md` plus the brand brain, then that one lead. The
  shared part is identical for every lead and carries a cache point, so later
  leads read it from the cache. Each lead's line in the terminal says whether
  that happened.
- **A small budget per lead.** `lead_followup.web_search_max_uses` (5) and
  `lead_followup.web_fetch_max_uses` (3) in `config/settings.yaml` apply to
  each lead, so ten leads can use up to ten times as much.
- **Checked in code.** After each draft the app counts words itself: the email
  body must be under 150 words and the subject line 6 words or fewer. A draft
  outside the limits is still saved, with a warning in the terminal and a
  "Check" note under that lead in the file.
- **One file.** Drafts land in `outputs/lead-followups-YYYY-MM-DD.md`, never
  overwritten. The header shows how many leads were processed and the ICP
  Match counts (Yes, Partial, No).
- **One failed lead does not stop the rest.** It is listed as failed in the
  file. Drafts finished before a Ctrl-C are saved too.

The exit codes are the same as the brief's, read per batch: 3 means drafts
were saved but a lead failed or a draft is incomplete.

## Web app

The same two agents can be run from a page in your browser. The web app is a
thin layer: a FastAPI server in `server/` calls the same functions as the
command line, and a React page in `web/` shows the results.

```bash
./start.sh            # builds the page if needed, then opens http://127.0.0.1:8000
./start.sh --demo     # scripted runs for trying the interface; nothing is spent
./start.sh --port 9000 --no-open
```

On a Mac you can also double-click **Start Marketing Engine.command** in the
project folder. It does what `./start.sh` does, in a Terminal window of its
own, and if the app is already running it just opens the page. Closing that
window stops the app.

The first start installs the page's packages and builds it, which needs
Node.js. Later starts rebuild only when the page's source has changed.

The app has four pages:

- **Dashboard**: cost this week and this month, a 14-day spend chart, the last
  brief with each competitor's threat level, the last lead batch with its ICP
  match counts, and a Run button for each agent.
- **Competitive Brief**: a Run button, every search and opened page listed as
  it happens, the saved brief laid out for reading with each threat level as a
  colored badge, and a history of every brief in `outputs/`.

- **Lead Follow-ups**: pick a leads file from `data/` or upload one, check the
  leads in a table first (a lead with no Notes is flagged), then run. Progress
  shows lead by lead. Each draft is a card with the ICP match, source, angle,
  offer, a fold-out research summary and the email, with word counts, a Copy
  button and a Reviewed tick. Past batches are listed like past briefs.
- **Settings**: edit the brand-brain files and both agent files in the browser
  with a Markdown preview, manage the competitor list (three at most), choose
  the model and the search and fetch budgets with a rough cost per run for
  each model, see whether an API key is set, and connect Google (below).
  Google Drive and the weekly schedule are shown as "Coming soon".

How it behaves:

- **A run always asks first.** The Run buttons open a confirmation that shows
  what the last run cost. Only one run can be in flight at a time.
- **Progress is live.** Searches and opened pages appear as they happen, over
  server-sent events. The page picks a run back up after a reload.
- **Costs come from a run log.** Every run, from the page or the command line,
  adds one line to `outputs/runs.jsonl`. The dashboard reads only that file.
- **Saved files are the record.** The history lists the brief files in
  `outputs/`, so a brief still shows if the run log has lost it. The log only
  adds the cost.
- **Drafts are only ever drafts.** Nothing in the app sends an email. The
  page copies text to your clipboard and that is all.
- **An upload is checked, then kept, never swapped in.** A CSV must have the
  five columns and at least one lead before it is saved. If a file with that
  name exists, the new one is saved as `name-2.csv`. Everything in `data/`
  except the example is git-ignored, because leads are real people.
- **Reviewed ticks sit beside the drafts.** They are kept in
  `outputs/reviewed.json`. The saved batch files are never edited.
- **Every save keeps the version before it.** Saving from the Settings page
  first copies the current file into `backups/`, then replaces it in one step.
  "Undo last save" puts the newest copy back. `backups/` is git-ignored.
- **Nothing is saved unchecked.** Text files must not be empty. The competitor
  list and `settings.yaml` are read back with the agents' own loaders before
  they replace the old file, so the page cannot write a file an agent would
  refuse. `settings.yaml` keeps its comments: only the changed lines change.
- **The key never reaches the page.** Settings shows "configured" or
  "missing" and where the key goes. There is no box to type a key into.
- **A brief is read as untrusted text.** The agent has been reading the open
  web, so the page renders its Markdown with no raw HTML, loads no pictures
  from it, and follows only web and mail links.
- **It is local only.** The server listens on 127.0.0.1 and has no login. It
  refuses requests addressed to any other host name and accepts changes only
  from its own page. The page is told whether an API key is configured, never
  the key itself.
- **Demo mode is kept apart.** `--demo` swaps in a provider that replays a
  scripted run, and saves to `outputs/demo/`, so sample text never mixes with
  real briefs and drafts.

The design is light and dark, following the system setting, with a toggle in
the sidebar. Headings use Fraunces; everything else, including every number,
uses IBM Plex Sans with tabular figures.

## Google Sheets and Gmail

Optional. With a Google account connected, the web app can do two things:

- **Import leads from a sheet.** On Lead Follow-ups, "Import from Google
  Sheets" copies one tab into `data/` as `google-sheet-<date>.csv`. It is then
  checked and previewed like any other leads file. Row 1 must hold the columns
  Name, Company, Role, Source and Notes. An Email column is optional.
- **Put a draft in Gmail.** Each draft card has "Save to Gmail drafts". It
  works only for a draft you have ticked Reviewed, and it creates a draft in
  your Drafts folder with a link to open it. Nothing is sent.

### What it is allowed to do

- **It cannot send email.** The only Gmail permission the app asks for is
  `gmail.drafts.create`. Google's own send tool does not accept it. The code
  has no send call, a test fails if one of the permissions that can send
  appears anywhere in it, and the connector module refuses every Google tool
  except the two it needs.
- **The sign-in is not in the project folder.** It is kept in the macOS
  Keychain, so it cannot be zipped or committed with the code. The page only
  learns "connected" or "not connected".
- **A lead's address stays out of the prompt.** The Email column is used only
  as the "To" line of a draft. It is never part of what the model is sent.
- **Disconnect cancels the access with Google**, removes the sign-in from the
  Keychain, and offers to delete the leads files that came from Sheets.
- **Demo mode never contacts Google.** With `--demo` the Google section is a
  stand-in: Connect signs in to nothing, the import saves a made-up sheet as
  `demo-google-sheet-<date>.csv`, and no Gmail draft is made. Disconnecting
  the stand-in deletes only those demo files, never a sheet you really
  imported.

It reaches Google through Google's own connector service for Workspace (MCP
servers), with fixed code: the language model is never given a Google tool.

### One-time setup

You need your own Google Cloud project. Google's "Personal" setup suits a
one-person app: only your own account can sign in, with no weekly re-login.

1. Sign in to the Google account whose Sheets and Gmail you want to use, then
   open the Personal setup page:
   `https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp,tasksmcp&clientType=desktop&isAgent=true`
2. Create the project. Choose the client type **Desktop app** and keep **Use
   this client for an AI-powered agent** ticked.
3. Download the client secret file (Google offers it once) and put it in the
   project folder. It is git-ignored under its downloaded name and as
   `google-client.json`.
4. Check the link before using it. This signs you in, reads the top of one
   sheet and creates one test draft, and prints nothing private:

```bash
python -m src.google_link.check --sheet "https://docs.google.com/spreadsheets/d/..."
```

5. In the web app, open Settings, then Integrations, and press Connect.

A school or work account may be blocked by its administrator. A personal
Gmail account avoids that.

## How it works

1. `src/context.py` loads the brand-brain files, the agent instructions in
   `agents/competitive-intel-agent.md`, and `config/competitors.yaml`.
2. `src/competitive_brief.py` builds one request. The agent file plus the
   brand-brain documents become the system prompt. The user message carries
   the date, the competitor list, the most recent previous brief from
   `outputs/` as a baseline, and short run notes: which tools exist, the
   search and fetch budgets, and that only the finished brief should be
   written. With a baseline the model is asked to report what changed since
   it, and to re-check and correct anything it carries forward.
3. `src/llm/anthropic_client.py` streams the request to Claude with the
   server-side web search and web fetch tools. Claude searches and opens pages
   on Anthropic's side, so there is no scraping code here. Between tool calls
   the model writes working
   notes; only what it writes after its last tool call is kept as the brief.
   Searches that are refused or fail are counted and shown as warnings. Long
   research loops that the server pauses are resumed automatically.
4. `src/competitive_brief.py` adds one footer below the brief: the sources the
   API attached as citations, when there are any, and a provenance line.
   `src/report.py` writes the versioned file.

Agent instructions are markdown files: edit `agents/*.md` to change what an
agent does. The app adds short run notes about tools, budget and output to
each request (see `_run_notes` in `src/competitive_brief.py`).

## What to trust in a brief

Treat a brief as a research draft, not a verified report.

- **It can open pages, within limits.** The agent prompt tells it to open the
  source page before stating a date, price or number. Some sites refuse to be
  fetched, LinkedIn among them, and each run has a fetch budget, so some
  claims still rest on search snippets, which can be weeks or months old. The
  brief's own "Checked" line says what it could not read. A brief written
  without a single search is flagged in the summary. Set
  `llm.web_fetch_max_uses` to 0 to go back to search only.
- **The baseline is the model's own earlier output.** It is labelled as
  unverified in the request, but an error in last week's brief can still
  carry into this week's. Use `--no-baseline` for a brief that stands alone.
- **Failed searches are only visible for direct calls.** By default the model
  calls search and fetch itself, and a refused or failed call shows up as a
  warning. With `llm.direct_tool_calls` set to `false`, the model may run them
  inside a code sandbox to filter results first. That uses fewer tokens, but a
  failure in there never reaches the app. In one live run before this setting
  existed, three of five leads had a search fail that way with no warning; only
  the model's own notes mentioned it. The app now counts such calls and warns.
- **Links are written by the model.** The app does not verify them. In the
  first run the API returned no citation objects, so the inline links were the
  only sourcing.
- **Check details before you act on them.** A manual check of the first
  brief's 17 factual claims found 9 fully supported by the cited pages, 3
  partly supported, 2 wrong (a date, and which post was newest) and 3 that
  could not be checked because the site blocked the reader. That run had
  search only: claims taken from pages the model could see were right, and
  the errors came from search snippets. Web fetch was added in response.

## Configuration

`config/settings.yaml`:

| Key | Default | Meaning |
| --- | --- | --- |
| `llm.provider` | `anthropic` | which client `src/llm/create_client` builds |
| `llm.model` | `claude-sonnet-5-5` | the one place to change the model |
| `llm.max_tokens` | `16000` | output cap per model call |
| `llm.effort` | `high` | `low` to `max`; trades depth for cost |
| `llm.web_search_max_uses` | `20` | search budget for a run; the model is told this number |
| `llm.web_fetch_max_uses` | `10` | how many pages the model may open per run; `0` turns web fetch off |
| `llm.web_fetch_max_content_tokens` | `5000` | roughly how much of each fetched page is read |
| `llm.prompt_caching` | `true` | bill the model's re-reads within a run at the cached rate |
| `llm.direct_tool_calls` | `true` | the model calls search and fetch itself, so the app sees every refused or failed call |
| `lead_followup.web_search_max_uses` | `5` | search budget for ONE lead |
| `lead_followup.web_fetch_max_uses` | `3` | pages the model may open for ONE lead; `0` turns fetch off |
| `brand_brain.files` | none (the shipped file lists the four above) | expected brand-brain files |

The search and fetch budgets are enforced per API request. A run that the
server pauses and resumes gets only what is left of each budget, but can
exceed it by one call per resume. The summary warns if searches go over.

`config/competitors.yaml` lists the competitors. Each entry needs all four
keys: `name`, `website`, `positioning`, `linkedin`. The default budget of 20
searches assumes about three competitors; raise it if you track more.

An unknown, repeated or wrongly typed key in either file stops the run with a
message naming the file and the key, instead of falling back to a default.

## Cost

Each run makes one streamed call, plus automatic resumes on very long research
loops. The model works in steps and re-reads everything gathered so far at each
one, so input tokens dominate. Prompt caching (`llm.prompt_caching`, on by
default) bills those re-reads at a fraction of the input price. It only helps
within a run, because a cache lasts five minutes and runs are a week apart.

Three live runs on 2026-12-08, at list prices:

| Run | Input tokens | Searches | Pages opened | Cost |
| --- | --- | --- | --- | --- |
| Search only, no caching | 206,104 | 17 | none | $0.67 |
| Search and fetch, no caching | 649,995 | 19 | 10 | $1.63 |
| Search and fetch, caching on | 502,190, of which 502,154 cached | 17 | 6 | $0.44 |

The third run would have cost about $1.29 without caching.

A fetch has no per-use fee. The page text is billed as input tokens, which is
why each page is capped by `llm.web_fetch_max_content_tokens`.

The printed estimate uses the table in `src/llm/pricing.py`: fresh input,
output, cache writes and cache reads at the model's rates, plus web searches
at $10 per 1,000. It says so when it is approximate (a fallback model served
part of the run). Check the Anthropic console for actual billing.

## Adding a provider

Agents only depend on the `LLMClient` protocol in `src/llm/base.py`. To add
OpenAI, Gemini or a local LM Studio server:

1. Write `src/llm/<provider>_client.py` with a class that implements
   `complete(request) -> LLMResponse`. Return only the final answer in
   `text`, and map the provider's finish reason onto `end_turn` when the
   response ended normally.
2. Add a branch for it in `create_client` in `src/llm/__init__.py`.
3. Set `llm.provider` in `config/settings.yaml`.

Provider modules are imported lazily, so each provider's SDK stays optional.

## Project layout

```
brand-brain/      your context files (contents git-ignored; see its README)
agents/           agent instructions as markdown, one file per agent
config/           settings.yaml (model and limits), competitors.yaml
data/             leads.example.csv (made up); your leads.csv is git-ignored
src/
  settings.py     paths, settings.yaml validation, .env
  context.py      loads brand brain, agent file, competitors
  report.py       versioned output files, markdown helpers
  common.py       shared by both agents: prompt assembly, run notes, warnings,
                  cost reporting, safe saving
  competitive_brief.py   the brief agent
  lead_followup.py       the lead follow-up agent
  leads.py        reads the leads CSV
  runlog.py       one line per finished run in outputs/runs.jsonl
  llm/            provider-agnostic client: base.py, pricing.py, anthropic_client.py,
                  demo_client.py (scripted runs for the web app's demo mode)
  google_link/    the link to Google: auth.py (sign-in), keychain.py (where it is kept),
                  connector.py (the two Google tools it may call), service.py (connect,
                  read a sheet, create a draft, and a demo stand-in), check.py (live check)
server/           the web app's API
  app.py          routes and the local-only safeguards
  runs.py         one background run at a time, with live events
  jobs.py         what each kind of run does, built from the agents' own steps
  dashboard.py    turns the run log into the dashboard's figures
  briefs.py       the brief history, and a saved brief split into the parts the page shows
  batches.py      the batch history, and a saved batch as one card per lead
  leadfiles.py    the leads files in data/: listing, preview and upload
  reviewed.py     which drafts are ticked as reviewed
  editing.py      what the Settings page reads and saves, and the checks on each
  safefile.py     saving with a backup first, and undo
  google_actions.py  importing a sheet as a leads file; putting a reviewed draft in Gmail
  gmail_drafts.py    which drafts are already in Gmail
web/              the page: React, TypeScript and Tailwind (built into web/dist)
start.sh          builds the page if needed and starts the web app
tests/            unit tests (standard library unittest, fake SDK client)
outputs/          generated briefs and drafts, and the run log (git-ignored)
```
