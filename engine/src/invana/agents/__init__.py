"""Agents — the Atlas's named actors (RFC-057 § 4).

An agent is not only a configuration you pick: it is a **principal**. It can be
bound to a session, assigned a task, spawn other agents, and it appears by name
in every row of the activity trace. What it carries is its way of thinking — an
envelope (the static workflow spec), an LLM provider, a set of skills, a budget
and a policy.
"""
