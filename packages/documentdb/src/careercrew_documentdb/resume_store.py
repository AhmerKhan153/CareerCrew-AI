"""MongoDB API adapter for the `ResumeStore` port, using DocumentDB's vector search.

One document per resume line in `resume_lines`, with its vector; one per resume in `profiles`.
The index and the `$search` stage are DocumentDB's own (`cosmosSearch`), the same locally and
in Azure. `vector-ivf` is the index kind that Azure's free tier has (ADR-0003).
"""

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from pydantic import ValidationError
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_ports import ResumeStoreError

PROFILES = "profiles"
LINES = "resume_lines"
VECTOR_INDEX = "vector"
RESUME_INDEX = "resume_id"

# One list means every vector is compared: exact, and fast for the few lines of a resume.
_IVF_LISTS = 1

type Document = Mapping[str, Any]


@asynccontextmanager
async def open_database(
    uri: str, name: str, *, timeout_seconds: float = 10.0
) -> AsyncIterator[AsyncDatabase[Document]]:
    """Open the database `name` at `uri` and close the connection on exit.

    Nothing is sent until the first command, so a wrong address shows up there.
    """
    client: AsyncMongoClient[Document] = AsyncMongoClient(
        uri, serverSelectionTimeoutMS=int(timeout_seconds * 1000)
    )
    try:
        yield client[name]
    finally:
        await client.close()


class MongoResumeStore:
    """Keeps resume lines and their vectors in a MongoDB-compatible database."""

    def __init__(self, database: AsyncDatabase[Document]) -> None:
        self._database = database
        self._profiles = database[PROFILES]
        self._lines = database[LINES]

    async def has(self, resume_id: str, embedding_model: str) -> bool:
        query = {"_id": resume_id, "embedding_model": embedding_model}
        try:
            return await self._profiles.find_one(query, {"_id": 1}) is not None
        except PyMongoError as exc:
            raise _error("look up", resume_id, exc) from None

    async def save(
        self,
        resume_id: str,
        resume_file: str,
        embedding_model: str,
        lines: Sequence[ResumeLine],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        if not lines or len(lines) != len(vectors):
            raise ValueError(f"Got {len(lines)} lines and {len(vectors)} vectors to store")
        documents = [
            {
                "_id": f"{resume_id}:{line.n}",
                "resume_id": resume_id,
                **line.model_dump(),
                "vector": list(vector),
            }
            for line, vector in zip(lines, vectors, strict=True)
        ]
        profile = {
            "resume_file": resume_file,
            "embedding_model": embedding_model,
            "line_count": len(lines),
        }
        try:
            await self._database.command(_indexes(dimensions=len(vectors[0])))
            await self._lines.delete_many({"resume_id": resume_id})
            await self._lines.insert_many(documents)
            # Last, so that `has` says yes only when every line is there.
            await self._profiles.replace_one({"_id": resume_id}, profile, upsert=True)
        except PyMongoError as exc:
            raise _error("store", resume_id, exc) from None

    async def search(
        self, resume_id: str, vector: Sequence[float], k: int
    ) -> list[ResumeLineMatch]:
        pipeline: list[Document] = [
            {
                "$search": {
                    "cosmosSearch": {
                        "vector": list(vector),
                        "path": "vector",
                        "k": k,
                        "filter": {"resume_id": {"$eq": resume_id}},
                    },
                    "returnStoredSource": True,
                }
            },
            {"$project": {"n": 1, "section": 1, "text": 1, "score": {"$meta": "searchScore"}}},
        ]
        try:
            cursor = await self._lines.aggregate(pipeline)
            found = [document async for document in cursor]
        except PyMongoError as exc:
            raise _error("search", resume_id, exc) from None
        try:
            return [
                ResumeLineMatch(line=_line(document), score=document["score"]) for document in found
            ]
        except (KeyError, ValidationError):
            raise _not_valid(resume_id) from None

    async def get_line(self, resume_id: str, n: int) -> ResumeLine | None:
        try:
            document = await self._lines.find_one(
                {"_id": f"{resume_id}:{n}"}, {"n": 1, "section": 1, "text": 1}
            )
        except PyMongoError as exc:
            raise _error("read a line of", resume_id, exc) from None
        if document is None:
            return None
        try:
            return _line(document)
        except (KeyError, ValidationError):
            raise _not_valid(resume_id) from None


def _indexes(dimensions: int) -> dict[str, Any]:
    """The command that creates both indexes; it changes nothing when they already exist.

    A vector query that filters on a field needs an ordinary index on that field too.
    """
    return {
        "createIndexes": LINES,
        "indexes": [
            {
                "name": VECTOR_INDEX,
                "key": {"vector": "cosmosSearch"},
                "cosmosSearchOptions": {
                    "kind": "vector-ivf",
                    "numLists": _IVF_LISTS,
                    "similarity": "COS",
                    "dimensions": dimensions,
                },
            },
            {"name": RESUME_INDEX, "key": {"resume_id": 1}},
        ],
    }


def _line(document: Document) -> ResumeLine:
    return ResumeLine(n=document["n"], section=document["section"], text=document["text"])


def _not_valid(resume_id: str) -> ResumeStoreError:
    """Raise it `from None`: the cause's message would quote a stored line."""
    return ResumeStoreError(f"A stored line of resume {resume_id} is not a valid ResumeLine")


def _error(action: str, resume_id: str, exc: PyMongoError) -> ResumeStoreError:
    """Only the error's type: the driver's message can quote the address or a stored line."""
    return ResumeStoreError(f"Could not {action} resume {resume_id}: {type(exc).__name__}")
