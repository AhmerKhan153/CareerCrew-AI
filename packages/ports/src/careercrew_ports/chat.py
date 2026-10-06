"""The error of a failed model call. Whoever calls a model raises it instead of an SDK's own.

The model itself is reached through Agent Framework's chat client (ADR-0008), so there is no
port of our own for it any more; only this error is shared.
"""


class ChatModelError(Exception):
    """The model call failed, or its answer could not be used."""
