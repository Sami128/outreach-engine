# Marketing Engine: handoff for front-end design

This explains how the app works, so its look can be redesigned without reading
the code. It is about the system, not the current visual design. Written on
2026-12-09, after the Google link was added (commit `6a81791`).

## What it is

A web app that runs on the owner's own Mac. One user, no login, nothing hosted.
It runs two AI agents for a one-person marketing business:

- **Competitive brief.** Researches up to three tracked competitors on the web
  and writes a brief: what each one did, a threat level for each (Low, Medium
  or High), and what to do about it.
- **Lead follow-ups.** Reads a list of new leads, researches each one, and
  drafts one follow-up email per lead in the owner's voice.

The owner starts it by double-clicking `Start Marketing Engine.command` in the
project folder (or with `./start.sh` in a terminal) and uses it in a browser
at `http://127.0.0.1:8000`. Each run spends a small amount of API credit.

## Promises the interface must keep visible

These are product rules, not styling. A redesign may reword and restyle them,
but each one has to stay plain to see where it applies.

1. **Nothing is ever sent.** The app only writes drafts. Copy buttons and
   "Save to Gmail drafts" are the only ways a draft leaves the page.
2. **A run always asks first.** Every Run button opens a confirmation that
   shows what the last run cost. Only one run can be in flight at a time.
3. **Only a draft ticked Reviewed can go to Gmail**, and it arrives there as a
   draft, with a link to open it.
4. **Demo mode is always labelled.** In demo mode nothing is spent and Google
   is never contacted, and the page says so wherever it matters.
5. **The API key and the Google sign-in never reach the page.** The page shows
   "configured" or "connected" and nothing more. There is no box to type a key
   into, and there must not be one.
6. **A status is never color alone.** The word is always shown with the color.
7. **Agent text is untrusted.** A brief is rendered as Markdown with no raw
   HTML and no pictures, and only web and mail links can be followed.

## The shell

A sidebar and one main column (1120px at most).

- Sidebar: logo, four links (Dashboard, Competitive Brief, Lead Follow-ups,
  Settings), a one-line setup status ("API key configured", "API key missing",
  "Demo mode, nothing is spent", "Server not reachable"), and a theme button
  that cycles Match system, Light, Dark.
- The Settings link shows a dot while there are unsaved edits.
- At phone width the sidebar becomes a bar across the top and the links scroll
  sideways. Every page has to work at phone width, in light and in dark.

## The pages

### Dashboard (`/`)

A summary, read top to bottom:

- Four figures: cost this week, cost this month (each with a run count),
  briefs this month, leads drafted this month.
- A bar chart of spend for the last 14 days.
- **Last brief** card: when it ran, each competitor with its threat level, the
  first lines of the summary, then cost, searches and pages opened. Buttons:
  Run brief, Open.
- **Last lead batch** card: "4 of 5 leads drafted", ICP match counts (Yes,
  Partial, No, Unclear), how many drafts need checking, then cost, searches
  and pages opened. Buttons: Draft follow-ups, Open.

### Competitive Brief (`/brief`)

- A Run button, with a choice to compare against the last brief.
- While it runs: a live list of every search and every page the agent opens.
- The saved brief laid out for reading: title, summary, one section per
  competitor with its threat level, "What the agent checked", and a footer
  with the date and model. A "Copy as Markdown" button.
- A history of every saved brief. A brief can be marked Incomplete, or "Not in
  the run log" when its cost is unknown.

### Lead Follow-ups (`/leads`)

Two halves: start a batch, then read its drafts.

- **New batch.** Choose a leads file, or bring one in with "Upload a CSV" or
  "Import from Google Sheets" (a dialog asking for the sheet's address and an
  optional tab name). The leads are shown in a table before anything runs, and
  a lead with no Notes is flagged. Then the Run button.
- **While it runs:** progress lead by lead: waiting, what it is searching or
  reading, then the ICP match and word count once that draft is ready.
- **The batch:** a header with its facts and the line "Drafts for review.
  Nothing was sent.", a switch to hide reviewed drafts, then one card per lead.
- **A draft card** holds: name, company and role; an ICP match badge with its
  reason; source, angle and offer; a fold-out research summary; the email's
  subject and body, each with a word count and a warning when over the limit;
  Copy buttons; a "Check before you use this draft" list when the agent has
  doubts; a **Reviewed** tick; and the Gmail row.
- **The Gmail row** has four states: Google not connected (points to
  Settings), not yet reviewed ("Tick Reviewed first"), ready ("Save to Gmail
  drafts"), and done ("In Gmail drafts", whether it was addressed to the lead,
  and "Open in Gmail").
- A lead whose draft failed gets a short Failed card with the reason.
- A history of past batches, each showing how many drafts are reviewed.

### Settings (`/settings`)

Seven tabs:

| Tab | What it does |
| --- | --- |
| Brand Brain | Edit the files that describe the business and its voice, beside a Markdown preview |
| Agent instructions | Edit each agent's instructions the same way |
| Competitors | Add, edit and remove tracked competitors, three at most |
| Model and budgets | Choose the model and the search and fetch limits, with a rough cost per run |
| API key | Says configured or missing, and where the key goes. Read-only |
| Integrations | Connect Google (below) |
| Schedule | "Coming soon": the planned weekly times, nothing runs yet |

Every editing tab shares one save bar: Save, Undo last save, Discard, and an
"Unsaved changes" state. A save is refused if the file changed on disk in the
meantime, and the page explains how to go on.

**Integrations** has one Google account panel (Connect, a waiting state while
Google's page is open in another tab, Connected since a date, Disconnect with
a confirmation dialog) and three cards: Google Sheets and Gmail, each either
Connected or Not connected, and Google Drive marked Coming soon. One sign-in
covers Sheets and Gmail. The Gmail card says "Drafts only. It cannot send."

## States every screen needs

Loading, empty ("No briefs yet", "No batches yet", "Not run yet"), an error
with its reason, a run in progress, a run that ended incomplete, demo mode,
API key missing (Run buttons off), a settings file that needs fixing, and
unsaved edits. Most of the design work is in these, not in the happy path.

## Building blocks in use today

Button (primary and secondary, two sizes, a busy state), Card, Badge, Stat
(label, big figure, hint), Notice (a titled message in a tone), Dialog, page
header, history list, Markdown view, copy button, spend chart, the live run
panel, the run confirmation, and the save bar.

Badges come in five tones, and what each one means is fixed:

| Tone | Used for |
| --- | --- |
| ok | Threat Low, ICP Yes, Connected, Configured, In Gmail drafts |
| warn | Threat Medium, ICP Partial, Incomplete, Demo mode |
| bad | Threat High, Missing, Failed |
| idle | ICP No or Unclear, Not connected, Coming soon |
| accent | A soft highlight with no status meaning |

## Made-up content for mockups

Use invented people and companies only. The real leads and the real business
details stay on the owner's computer and are not part of this handoff.

- Figures: Cost this week $1.84 (3 runs). Cost this month $6.20 (11 runs).
  Briefs this month 4. Leads drafted this month 17.
- Brief: Brightline Studio, High. Kestrel and Co, Medium. Fathom Labs, Low.
  Cost $0.62, 14 searches, 6 pages opened.
- Lead: Dana Whitfield, Northwind Analytics, CEO. Source: Webinar signup.
  ICP match: Yes. Subject "Positioning before your Series A". Body 96 words.
- Batch: 4 of 5 leads drafted. Yes 2, Partial 1, Unclear 1. 1 draft to check.

## What a new design has to fit

- **Built with** React 19, TypeScript, Tailwind CSS 4 and lucide-react icons.
- **Colors are tokens** in `web/src/index.css`, one set for light and one for
  dark: paper, surface, sunken, ink, muted, faint, line, line-strong, accent
  (with hover, soft and ink), and ok, warn, bad and idle, each with an "on"
  color for text on top of it. New colors should replace these values, or
  add tokens beside them, so every component follows.
- **Contrast is tested.** `tests/test_design_tokens.py` reads those colors
  and fails unless every text color reaches 4.5:1 on every background, and
  every badge label on its fill, in both themes.
- **Fonts are bundled, not fetched.** The app is local, so a font has to be
  an npm package (today Fraunces for headings, IBM Plex Sans for the rest).
  Numbers use tabular figures so columns line up.
- **Motion** must respect the "reduce motion" setting.

Free to change: colors, type, spacing, layout, the look of every component,
the chart, icons and wording. To keep: the four pages and their addresses,
the seven promises above, and what each control does. The page talks to the
server only through `web/src/lib/api.ts`, which a redesign should not need to
touch.

## Where things are

```
web/src/index.css                 color and font tokens, base styles
web/src/components/ui.tsx         Button, Card, Badge, Stat, Notice, page header
web/src/components/Layout.tsx     sidebar and page frame
web/src/components/               dialog, history, Markdown view, chart, run panel
web/src/components/settings/      the Settings tabs' forms and the save bar
web/src/pages/                    Dashboard, Brief, Leads, Settings
web/src/lib/api.ts                every call to the server and the shape of its answers
```

## Seeing it run

```
./start.sh --demo
```

This opens the app with scripted runs. Nothing is spent, Google is never
contacted, and the Google section is a stand-in, so every screen and state
can be reached safely. `README.md` has the full detail on how each part
behaves.

## Not built yet

Google Drive and the weekly schedule. Both appear only as "Coming soon".
