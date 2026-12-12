# Outreach Engine

**Two AI Agents for a One-Person Marketing Business: Competitor Briefs and Researched Lead Follow-Ups**

Outreach Engine researches a consultant's competitors and new leads on the web, then writes a weekly competitive brief and a short follow-up email for each lead, in the consultant's own voice. It only drafts. Nothing is ever sent. It is a web app on the Claude API, built with Claude Code.

[Live demo](https://outreach-engine-vvzl.onrender.com) · [Portfolio](https://sami128.github.io/#outreach-engine) · [Full guide](docs/GUIDE.md)

The demo opens on sample data: a fictional positioning consultant, five made-up leads, and three real content agencies researched from their public pages. Anyone can run it on my key, five small runs a day in total. To use your own data and run it at full size, add your own Anthropic API key in Settings. It runs on a free host that sleeps when idle, so the first visit can take about a minute to load.

## Problem

A one-person consultancy lives on follow-ups and on knowing what competitors are saying, and both take hours: looking up each lead, finding a specific reason to write, writing an email that doesn't read like a template, and checking every competitor's site and posts each week. General AI chat tools don't solve it. They don't know the business's voice, offers or ideal client unless they're told every time. They can state things about real companies that they never actually checked. And it's hard to see what each answer cost.

## Approach

Two narrow agents share one **brand brain**: Markdown files for voice, offers, ideal client and past content that worked, all sent with every request. The competitive brief researches up to three competitors in one request and compares the result with last week's brief, so it reports changes instead of repeating itself. The lead agent researches each lead in its own request and writes one draft per lead.

Four rules are built in. Nothing is ever sent; drafts go to a review page. Every run asks before it spends money and shows what similar runs cost. Research uses Claude's own server-side web search and web fetch tools instead of scraping code. And the app reports searches, pages opened, failed tool calls and cost from the API's own response, not from what the model says it did.

## Architecture

A React and TypeScript page talks to a FastAPI server. The server runs one agent at a time in a background thread and streams its progress to the page as server-sent events. Each agent builds one request from the brand brain, its instruction file and the run's inputs. A provider-neutral client sends it to the Claude Messages API with web search and web fetch, prompt caching and streaming, and resumes the run when the API pauses a long research loop. Results are saved as dated Markdown, with a run log of tokens, searches and cost behind the dashboard.

<p align="center"><img src="docs/architecture.svg" alt="Architecture: the web page talks to a FastAPI server, which runs two agents that read the brand brain and call the Claude Messages API with web search and fetch, saving Markdown outputs and a cost log. The online demo adds shared data with private copies and capped owner runs; the local app adds Google Sheets and Gmail." width="760"></p>

**The online demo** (`server/hosted.py`) is the same app with different rules. Everyone starts on the same sample data. The first change a visitor makes copies it into a private workspace that only their browser can see. Runs on my key are limited to five a day in total, one at a time, and each is small: one competitor or one lead, on Claude Haiku 5.5, with a few searches. A visitor can lend their own key for their session. It is held in server memory only, never written or shown again, and every run is handed its key explicitly, so it can never fall back to mine. Google sign-in is turned off.

## Results

| Evidence | What it shows |
| --- | --- |
| Working application | A [live demo](https://outreach-engine-vvzl.onrender.com) anyone can open without signing up, and the full source here |
| Real runs | 6 runs on Dec 8 and 9, 2026: 4 competitive briefs at $0.44 to $1.63 each, and 2 batches of 5 lead drafts at $0.53 and $0.78, all at list prices and logged per run |
| Prompt caching | A brief with search and fetch that would cost about $1.29 at uncached prices cost $0.44 |
| Source checking | The brief agent opens source pages before stating a date, price or number, within a per-run budget, and each brief says which pages it could not read |
| Run reporting | Every run shows its searches, pages opened, failed tool calls, tokens and cost, taken from the API's own response |
| Automated tests | 339 tests pass: 318 for the agents, cost tracking, settings editing, the Google link and the web server, plus 21 for the online demo's rules (shared data, private copies, the daily cap, small runs, key handling, Google off) |

**Dashboard, with spend from the real runs:**

![Dashboard: cost this week and month, briefs and leads drafted, spend by day, and the latest brief and lead batch](docs/screenshots/dashboard.png)

**A saved competitive brief:**

![A saved competitive brief with threat levels per competitor](docs/screenshots/brief.png)

**Lead follow-ups, and the online demo's API key settings:**

![Lead follow-ups page with a batch of drafts](docs/screenshots/lead-draft.png)

![Settings: in the online demo a visitor can add their own key for the session](docs/screenshots/settings-key.png)

<p align="center"><img src="docs/screenshots/phone.png" alt="The dashboard on a phone" width="260"></p>

**Limits.** The leads are sample data, so there are no reply rates yet. The online demo's small runs use a smaller, faster model, so they show how the app works rather than full research quality. The free host resets the daily run count when it restarts; a spend limit in the Claude Console is the hard cap.

## Learnings

- **Check the source, not the snippet.** Search snippets can be months old, so the agents open the page before stating a fact, and prompt caching keeps the extra reading affordable.
- **Trust the API's record, not the model's account.** Searches, pages opened, failures and cost come from the API response, so a failure the model doesn't mention still shows up.
- **A public demo needs its own rules.** Each visitor's changes go to a private copy, a visitor's key lives in memory for one session only, and runs on the owner's key are small and capped.
- **Next.** Measure reply rates on real leads against hand-written follow-ups, check accuracy across a larger set of briefs, add a weekly schedule and Google Drive, and keep the demo's run count across restarts.

## Run it yourself

**Online:** open the [live demo](https://outreach-engine-vvzl.onrender.com). To use your own data, edit anything in Settings or upload a leads CSV and you get a private copy. To run full-size, add your own Anthropic API key in Settings → API key. Use a separate key, ideally in a Claude Console workspace with a spend limit, and delete it afterwards.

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
| `docs/` | The full guide, the diagram and screenshots |

The repository has no API keys or Google credentials. Locally, `.env`, the Google sign-in file, your brand brain, leads and outputs are all git-ignored.
