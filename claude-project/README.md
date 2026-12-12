# Running Outreach Engine inside a Claude project

This is the automated version the web demo was built from. It runs in a Claude project with connectors, so it can read your lead sheet and save drafts in Gmail.

## Setup

1. Create a Claude project and add your brand files under `brand-brain/`:
   - `brand-brain/voice/voice-guide.md`
   - `brand-brain/agent-instructions/offers.md`
   - `brand-brain/agent-instructions/ideal-client-profile.md`
   - `brand-brain/generated-content/content-examples.md`
   - optional: `brand-brain/competitors.md` and the refinements files

   The sample files in [`../sample/brand-brain/`](../sample/brand-brain/) show the expected format.
2. Add [`lead-gen-agent.md`](lead-gen-agent.md) and [`competitive-brief-agent.md`](competitive-brief-agent.md) under `brand-brain/agent-instructions/`.
3. Set the project instructions to: *Read all files in /brand-brain/ before starting any marketing task.*
4. Connect **Google Drive** (to read the lead sheet) and **Gmail** (to save drafts).
5. Create a Google Sheet named **Leads** with the columns Name, Company, Role, Email, Source, Notes, Status, Date Added. Mark new rows `New`.

## Use

- "Run the lead follow-up pipeline": researches every `New` lead, saves one Gmail draft per lead (never sends) and saves `outputs/lead-followups-YYYY-MM-DD.md`.
- "Run the weekly competitive brief": saves `outputs/competitive-brief-YYYY-MM-DD.md`.
- Give feedback in plain words ("keep it under 120 words", "more LinkedIn, less website"). It is saved to a refinements file and applied to every future run.

The web demo's code checks (word limits, banned words, one offer, verified links) aren't part of this version. Its checks are the instructions themselves, so review every draft before sending.
