"""MongoDB API adapters. The only package that imports `pymongo` (AGENTS.md §3)."""

from careercrew_documentdb.connect import resume_store_from_secret
from careercrew_documentdb.lazy import LazyResumeStore
from careercrew_documentdb.resume_store import MongoResumeStore, open_database

__all__ = ["LazyResumeStore", "MongoResumeStore", "open_database", "resume_store_from_secret"]
