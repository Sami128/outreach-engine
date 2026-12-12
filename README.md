# Outreach Engine

**AI Lead Research, Follow-Up Drafts and Competitor Briefs, Checked by Code**

Outreach Engine is two AI agents for a solo consultant that share one set of brand files. The lead agent researches each new lead on the web, checks them against the ideal client profile, picks one offer and drafts a follow-up email in the consultant's voice. The competitor agent researches up to three competitors' past week and writes a decision-ready brief. Code checks every draft and every research link before anything is shown. Built with AI-assisted coding (Claude).

[Live demo](https://sami128.github.io/outreach-engine/) · [Portfolio](https://sami128.github.io/#outreach-engine)

The demo opens on a recorded run that needs no setup. To run it on your own business, paste your own Anthropic API key. Your key and data go straight from your browser to Anthropic's API, and nothing passes through a server of mine. The sample brand files describe a fictional positioning consultant who signs emails "Sami". The leads are made up. The three practice competitors are real agencies, researched from public pages.

## Problem

A solo consultant spends hours each week on two jobs that feed the pipeline. One is following up with new leads: looking up the company and the person, finding a specific reason to write, and writing a short email that doesn't sound like a template. The other is keeping track of what competitors are saying. Both get skipped in busy weeks. Generic AI drafting doesn't solve this. The emails sound generic, they ignore the consultant's own rules ("never open with *hope this finds you well*", "pitch one offer"), and the model can state facts about real people and companies that it never actually found.

## Approach

I split the work into two narrow agents and put everything that makes the output sound like the business into a shared **brand brain**: four Markdown files for voice, offers, ideal client profile and past content that worked, plus refinement files where standing corrections accumulate. Both agents read all of it on every run.

The main design decision was **the model writes, code verifies**. Any rule that can be checked mechanically is checked in code, not just requested in the prompt: word limits, banned words, one offer, one call to action, and whether every research link came from a page the web search actually returned. When a check fails, the agent gets the failures back and fixes them once. Anything still failing is shown with the failed check, not hidden. The agents only draft. Nothing is ever sent automatically.

The project started as two skills in a Claude project with the Google Drive and Gmail connectors. That version reads new rows from a Google Sheet, saves each email as a Gmail draft and saves dated reports. For a public demo, I rebuilt it as a static page where visitors bring their own API key. That means no server to run, no API costs for me, and no visitor data passing through anything I control. I ruled out a hosted backend with my own key (open-ended cost and abuse risk) and a recording-only demo (visitors couldn't try their own data).

## Architecture

Everything runs in the visitor's browser as plain JavaScript modules, with no build step and no server.

- **Inputs:** the brand brain files, a lead list (CSV exported from Google Sheets, columns Name, Company, Role, Source, Notes, optional Email and Status) and up to three competitors.
- **Prompt builder:** combines the agent instructions with the brand files and marks the brand files for prompt caching, so each additional lead reads them at the cached rate.
- **Claude Messages API:** called directly from the browser with the visitor's key. Claude uses the `web_search` tool to research and returns its result through a submit tool with a JSON schema, so the output is structured rather than parsed from free text. Long searches that pause (`pause_turn`) are resumed automatically.
- **Code checks:** a deterministic checker validates each draft against the voice guide and confirms every cited URL appears in that run's search results. Failures go back to Claude as a tool error for one repair.
- **Results:** a card per lead with research, offer match, the draft and pass/fail for each check, plus a rendered competitor brief. Both download as Markdown. Each draft has an **Open in Gmail** button that pre-fills a compose window for the user to send.

<p align="center"><img src="docs/architecture.svg" alt="Architecture: brand files, leads and competitors feed a prompt builder; Claude researches with web search and submits structured output; code checks it, sends failures back once, and shows results" width="720"></p>

The page's Content Security Policy only allows connections to `api.anthropic.com`. Model and web text is never trusted as markup: lead cards are built with `textContent`, and the brief is rendered with marked and sanitized with DOMPurify.

## Results

| Evidence | What it shows |
| --- | --- |
| Working demo | [Live demo](https://sami128.github.io/outreach-engine/) that anyone can open with no login. The recorded run is visible immediately, and live mode runs on the visitor's own key and data |
| Recorded run (Dec 8, 2026) | The original Claude version processed 5 practice leads (1 Yes, 4 Partial ICP matches) and wrote a brief on 3 real agencies. All 5 drafts pass all 6 voice checks (30 of 30) when run through this project's checker |
| Grounded research | On the practice leads, web search found nothing public for any of the 5, and the agent said so instead of inventing details. It built each angle from the lead's notes |
| Automated tests | 35 tests pass (`npm test`), covering the voice checks, CSV and brand-file parsing, prompt construction, and the full agent loop against a mocked API: request headers, `pause_turn`, the one-time repair, invented-link detection, rate-limit retry and clear error messages |
| Browser check | Playwright confirms the sample run renders on desktop and phone with no console errors. A complete live-mode run against a mocked API (5 leads, 3 competitors, 1 summary: 9 calls) passed, and injected `<script>` and `javascript:` links in model output were stripped |

**Lead follow-ups (recorded run):**

![A lead card: ICP match, research, offer, the draft email and six passed checks](docs/lead-card.png)

**Weekly competitor brief (recorded run):**

![The competitive brief: executive summary and the first competitor's sourced activity](docs/brief.png)

**On a phone:**

<p align="center">
  <img src="docs/phone-home.png" alt="Demo home on a phone" width="220">
  <img src="docs/phone-lead.png" alt="A lead card on a phone" width="220">
</p>

**What hasn't been tested yet.** All the data is practice data, so there are no reply rates or business results. The web version's live mode has been tested against a mocked API, not yet with a real API key. The voice checks cover mechanical rules only. Whether a draft actually *sounds* like the consultant still needs a human to read it.

## Learning

- **A rule in a prompt is a request, not a guarantee.** "Under 150 words" and "one call to action" are easy to ask for and easy to miss. Moving them into code turned style rules into tests, made failures visible, and gave the model specific feedback to fix them.
- **The hardest part is not inventing facts.** Practice leads have no public footprint, which made a good test. The agent reported "nothing found" instead of filling the gap. On real leads, the link check enforces this, because a claim can only cite a page the search actually returned.
- **The most valuable source is the least reachable.** The consultant's own feedback was "weight LinkedIn above website changes", but LinkedIn blocks most automated reading. The brief states which channels it couldn't check instead of implying full coverage.
- **The output is only as good as the inputs.** The practice competitors sell $20K-a-month content programs, not $4.5K sprints, so every threat came back Low. The brief said so, but a real competitor list is what makes it useful.
- **What I would do next.** Run it on real leads and competitors, and track reply rates against hand-written follow-ups. Add Google sign-in to the web version so it reads the Sheet and saves Gmail drafts directly. Run the brief on a weekly schedule. Test whether drafts written with the brand files beat drafts written without them, in a blind comparison.

## Run it yourself

**In the browser:** open the [live demo](https://sami128.github.io/outreach-engine/), switch to **Run with your own data** and follow the **Setup guide** tab. You need an Anthropic API key. Create a separate key with a spending limit for this, and delete it afterwards. Web search costs $10 per 1,000 searches plus normal token costs, and you choose up to 3, 5 or 8 searches per lead.

**Locally:**

```sh
git clone https://github.com/Sami128/outreach-engine.git
cd outreach-engine
python3 -m http.server 8000     # then open http://localhost:8000
npm test                        # Node.js 20 or newer; no dependencies to install
```

To use your own brand files as the sample, replace the files in `sample/brand-brain/` and run `npm run build:sample`.

**As an automated workflow in Claude:** see [`claude-project/`](claude-project/). Put the brand files in a Claude project, connect Google Drive and Gmail, and add the two agent instruction files. In that setup Claude reads new rows from a Google Sheet named "Leads", saves each draft as a Gmail draft (never sends) and writes dated reports to an `outputs/` folder.

## What's included

| Path | What it is |
| --- | --- |
| `index.html`, `app.js`, `styles.css` | The demo page |
| `engine/` | Agent instructions and tool schemas (`prompts.js`), API client (`claude.js`), workflows (`pipeline.js`), checks (`rules.js`), CSV and brand-file parsing, Markdown reports |
| `sample/` | Fictional brand files, practice leads and competitors, and the recorded Dec 8 run |
| `claude-project/` | Setup and agent instructions for the automated version inside a Claude project |
| `tests/` | 35 Node tests, no dependencies |
| `vendor/` | marked and DOMPurify, with their licenses |

The repository has no API keys or credentials. Any key you enter stays in your browser tab.
