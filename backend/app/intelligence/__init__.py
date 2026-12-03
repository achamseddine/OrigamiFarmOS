"""Origami Intelligence (ADR-011).

Deterministic services compute every number from the canonical records;
a local language model (Ollama, replaceable) only words what they found.

    retrieval   read-only, permission-checked, farm-scoped evidence packs
                (milk.py, feed.py) built on the existing analytical
                services — milk investigation, feed performance, feed
                forecast — never a copy of them
    forecast    simple statistical baselines chosen by backtest
    llm         the model behind an interface: Ollama or none
    ask         question → evidence → (optional) model narrative checked
                against the evidence → audited answer

Nothing here writes to a farm record. The model never sees SQL, never
calls a tool, never changes data; its text is shown only when every number
in it is found in the evidence.
"""
