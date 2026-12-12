"""The link to Google: signing in, and the two things the app may do there.

It may read the cells of one spreadsheet, and it may create a Gmail draft. It
goes through Google's own connector service for Workspace (Google calls these
MCP servers), with fixed code and no language model in the loop. Nothing here
can send an email: the connector module refuses every tool but those two.
"""
