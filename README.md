# Outreach Engine

**Two AI Agents for a One-Person Marketing Business: Competitor Briefs and Researched Lead Follow-Ups**

Outreach Engine researches a consultant's competitors and new leads on the web, then writes a weekly competitive brief and a short follow-up email for each lead, in the consultant's own voice. It only drafts. Nothing is ever sent. It is a web app on the Claude API, built with Claude Code (AI-assisted coding), and ported from an agent system I first built in Claude Cowork.

[Live demo](https://outreach-engine-vvzl.onrender.com) · [Portfolio](https://sami128.github.io/#outreach-engine) · [Full guide](docs/GUIDE.md)

The demo opens on sample data: a fictional positioning consultant, five made-up leads, and three real content agencies researched from their public pages. Anyone can run it on my key, five small runs a day in total. To use your own data and run it at full size, add your own Anthropic API key in Settings. It runs on a free host that sleeps when idle, so the first visit can take about a minute to load.

## Problem

A one-person consultancy lives on follow-ups and on knowing what competitors are saying, and both take hours: looking up each lead, finding a specific reason to write, writing an email that doesn't read like a template, and checking every competitor's site and posts each week. General AI chat tools don't solve it. They don't know the business's voice, offers or ideal client unless they're told every time. They can state things about real companies that they never actually checked. And it's hard to see what each answer cost.

## Approach

I split the work into two narrow agents that share one **brand brain**: Markdown files for voice, offers, ideal client and past content that worked, all sent with every request. The competitive brief researches up to three competitors in one request and compares the result with last week's brief, so it reports changes instead of repeating itself. The lead agent researches each lead in its own request and writes one draft per lead.

Four rules shaped the design. Nothing is ever sent; drafts go to a review page. Every run asks before it spends money and shows what similar runs cost. Research uses Claude's own server-side web search and web fetch tools instead of scraping code. And the app reports searches, pages opened, failed tool calls and cost from the API's own response, not from what the model says it did.

It started as two agents in Claude Cowork. I rebuilt it as a standalone app so it could track the cost of every run and connect to Google Sheets and Gmail, with a weekly schedule planned. For the portfolio I added an online mode. Putting a single-user app on the public internet raised new problems: whose key pays, whose data a visitor sees, and what one visitor can change for another.

## Architecture

A React and TypeScript page talks to a FastAPI server. The server runs one agent at a time in a background thread and streams its progress to the page as server-sent events. Each agent builds one request from the brand brain, its instruction file and the run's inputs. A provider-neutral client sends it to the Claude Messages API with web search and web fetch, prompt caching and streaming, and resumes the run when the API pauses a long research loop. Results are saved as dated Markdown, with a run log of tokens, searches and cost behind the dashboard.

<p align="center"><img src="docs/architecture.svg" alt="Architecture: the web page talks to a FastAPI server, which runs two agents that read the brand brain and call the Claude Messages API with web search and fetch, saving Markdown outputs and a cost log. The online demo adds shared data with private copies and capped owner runs; the local app adds Google Sheets and Gmail." width="760"></p>

**The online demo** (`server/hosted.py`) is the same app with different rules. Everyone starts on the same sample data. The first change a visitor makes copies it into a private workspace that only their browser can see. Runs on my key are limited to five a day in total, one at a time, and each is small: one competitor or one lead, on Claude Haiku 5.5, with a few searches. A visitor can lend their own key for their session. It is held in server memory only, never written or shown again, and every run is handed its key explicitly, so it can never fall back to mine. Google sign-in is turned off. The file paths that used to be fixed now come from the current request's workspace, so the agents themselves did not change.

## Results

| Evidence | What it shows |
| --- | --- |
| Working application | A [live demo](https://outreach-engine-vvzl.onrender.com) anyone can open without signing up, and the full source here |
| Real runs | 6 runs on Dec 8 and 9, 2026: 4 competitive briefs at $0.44 to $1.63 each, and 2 batches of 5 lead drafts at $0.53 and $0.78, all at list prices and logged per run |
| Prompt caching | Two briefs with search and fetch: $1.63 without caching, $0.44 with it. At uncached prices the second would have cost about $1.29 |
| Fact-checking | I checked all 17 factual claims in the first brief, a search-only run, by hand: 9 fully supported, 3 partly, 2 wrong (a date, and which post was newest) and 3 not checkable because the site blocked reading. Both errors came from search snippets, so I added web fetch |
| Hidden failures | In one run, 3 of 5 leads had a web search fail inside the model's code sandbox, where the app couldn't see it. Searches now run as direct calls, and any that don't are counted and flagged |
| Automated tests | 339 tests pass: 318 for the agents, cost tracking, settings editing, the Google link and the web server, plus 21 for the online demo's rules (shared data, private copies, the daily cap, small runs, key handling, Google off) |

**Dashboard, with spend from the real runs:**

![Dashboard: cost this week and month, briefs and leads drafted, spend by day, and the latest brief and lead batch](docs/screenshots/dashboard.png)

**A saved competitive brief:**

![A saved competitive brief with threat levels per competitor](docs/screenshots/brief.png)

**Lead follow-ups, and the online demo's API key settings:**

![Lead follow-ups page with a batch of drafts](docs/screenshots/lead-draft.png)

![Settings: in the online demo a visitor can add their own key for the session](docs/screenshots/settings-key.png)

<p align="center"><img src="docs/screenshots/phone.png" alt="The dashboard on a phone" width="260"></p>

**What this doesn't show yet.** The leads are practice data, so there are no reply rates. The fact-check covered one brief, not a sample big enough to give an error rate. The online demo's small runs use a smaller model than my own runs did, so they show how the app works rather than the full research quality. The host's free tier wipes its disk when it restarts, so the five-run daily count can reset; the spend limit on the key in the Claude Console is the hard cap.

## Learnings

- **Errors came from search snippets.** In the fact-check, the claims based on page content the model could see were right, and both errors came from snippets, which can be months old. Letting the agent open the source page addressed the cause, not the symptom, and caching kept the extra reading affordable.
- **What you can't see, you can't trust.** A search failing inside the model's sandbox never reached the app, and the only trace was the model's own notes. So the app now reports what the API recorded, never what the model says it did.
- **A single-user app's safety rules don't survive going public.** Locally, the rule was "no box to type a key into." Online, visitors need to bring their own key, so the rule became: the key is held in memory for one session, is never returned, and every run is handed its key explicitly. Data isolation, a spend cap and turning Google off had to be designed in, not assumed.
- **What I would do next.** Run it on real leads and measure reply rates against hand-written follow-ups. Fact-check a larger sample of briefs to get an error rate. Add the weekly schedule and Google Drive. Keep the online demo's run count somewhere that survives restarts.

## Run it yourself

**Online:** open the [live demo](https://outreach-engine-vvzl.onrender.com). To use your own data, edit anything in Settings or upload a leads CSV and you get a private copy. To run full-size, add your own Anthropic API key in Settings → API key. Create a separate key with a spending limit for this, and delete it afterwards.

**On your own computer** (Python 3.11 or newer, Node.js 20 or newer):

```sh
git clone https://github.com/Sami128/outreach-engine.git
cd outreach-engine
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # then put your key after ANTHROPIC_API_KEY=
./start.sh                      # builds the page and opens http://127.0.0.1:8000
./start.sh --demo               # replays scripted runs: no key needed, nothing spent
```

Put your own files in `brand-brain/` and your leads in `data/leads.csv` (the formats are in [the guide](docs/GUIDE.md)). Run the tests with `.venv/bin/pip install pytest httpx && .venv/bin/python -m pytest`.

**Your own online copy:** the `Dockerfile` builds the hosted edition, and `render.yaml` deploys it to Render's free tier. Set `ANTHROPIC_API_KEY` as a secret to pay for the five daily small runs, or leave it out so visitors must bring their own key.

## What's included

| Path | What it is |
| --- | --- |
| `src/` | The agents, the brand-brain loader, the provider-neutral LLM client, pricing and the run log |
| `agents/` | Each agent's instructions, as Markdown you can edit |
| `server/` | The FastAPI server; `hosted.py` is the online demo's rules |
| `web/` | The React page |
| `demo-data/` | What the online demo starts with |
| `tests/` | 339 tests; no network or API calls |
| `docs/` | The full guide, the design handoff notes, the diagram and screenshots |

The repository has no API keys or Google credentials. Locally, `.env`, the Google sign-in file, your brand brain, leads and outputs are all git-ignored.
