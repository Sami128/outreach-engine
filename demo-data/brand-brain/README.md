# Brand brain

Put the consultant's context files here. The agent loads every `.md` file in
this folder except this README and hidden files.

**Privacy:** the files are git-ignored, so they are never committed. Their full
text is sent to the Anthropic API on every run, as part of the prompt. Do not
put anything here that must not leave this machine.

| File | What it holds |
| --- | --- |
| `voice-guide.md` | how the consultant writes: tone, vocabulary, writing rules, examples |
| `offers.md` | the services on offer, prices, who each is for |
| `ideal-client-profile.md` | who the consultant wants to work with, pain points, buying signals |
| `content-examples.md` | samples of past posts and emails |

A missing or empty file produces a warning at startup, not an error, and the
model is told which files it was not given. Any other `.md` file here is loaded
too, after the four above. Save files as UTF-8 text.
