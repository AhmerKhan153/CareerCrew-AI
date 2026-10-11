"""The one OpenAI-compatible model client, shared by every service that calls a model.

With the Worker's `model.py` and `safety.py`, the only code that imports a model SDK
(AGENTS.md §3).
"""

from careercrew_models.client import open_model_client
from careercrew_models.embeddings import OpenAIEmbedder

__all__ = ["OpenAIEmbedder", "open_model_client"]
