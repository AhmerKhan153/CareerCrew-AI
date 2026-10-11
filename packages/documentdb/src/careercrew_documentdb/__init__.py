"""MongoDB API adapters. The only package that imports `pymongo` (AGENTS.md §3)."""

from careercrew_documentdb.resume_store import MongoResumeStore, open_database

__all__ = ["MongoResumeStore", "open_database"]
