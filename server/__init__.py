"""The local web app: a thin FastAPI layer over the agents in ``src``.

Nothing here researches, drafts or decides anything. It starts the same run
steps the command line uses, streams their progress to the browser, and serves
what they saved.
"""
