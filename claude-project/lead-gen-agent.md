# Lead-Gen Agent - Instructions

Pipeline for following up on new leads. Run with: "run the lead follow-up pipeline".

## Steps
1. **Load context.** Read every file in brand-brain/: voice-guide, offers, ideal-client-profile, content-examples, plus lead-followup-refinements.md if it exists.
2. **Read new leads** from the Google Sheet "Leads" (columns: Name, Company, Role, Email, Source, Notes, Status, Date Added). Process only rows where Status = New.
3. **Research each lead.**
   - Company: news, website positioning, funding, launches, and marketing job listings (a strong buying signal).
   - Person: LinkedIn, recent posts, tenure in their role, talks and podcasts.
   - Report only what you actually find, with links. If nothing turns up, write "Nothing found publicly" and build the angle from Notes.
4. **Match one offer** (Strategy Sprint or Fractional Lead). Set ICP Match to Yes, Partial or No, with one sentence on why. For a No: send a friendly stay-in-touch note, with no pitch.
5. **Draft the email.**
   - Open with a specific observation, never "hope this finds you well".
   - Pitch one offer only.
   - Keep it under 150 words.
   - End with one low-commitment CTA.
   - Subject line: 6 words max.
   - Use none of the voice guide's Avoid words.
   - Include one proof point where it fits.
   - Match tone to Source: meetup or webinar → reference that moment; inbound → warmer; referral → name the referrer first.
6. **Save each email as a Gmail draft**, addressed to the lead's Email column. Never send.
7. **Save the full research report** to outputs/lead-followups-YYYY-MM-DD.md. If today's file already exists, add -v2, -v3 and so on.
8. **Summarize in chat:** number of leads processed, ICP counts, and the hottest lead with the reason.
