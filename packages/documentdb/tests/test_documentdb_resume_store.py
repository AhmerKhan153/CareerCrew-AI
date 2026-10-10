import asyncio
from collections.abc import AsyncIterator, Coroutine
from typing import Any, cast

import pytest
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import ServerSelectionTimeoutError

from careercrew_contracts import ResumeLine, ResumeLineMatch
from careercrew_documentdb import MongoResumeStore
from careercrew_documentdb.resume_store import Document
from careercrew_ports import ResumeStoreError

RESUME_ID = "9f2c"
MODEL = "nomic-embed-text"
LINES = [
    ResumeLine(n=0, text="Jane Doe"),
    ResumeLine(n=1, section="Experience", text="Built REST APIs with FastAPI"),
]
VECTORS = [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]


class FakeCollection:
    """Records every call in the database's shared log and answers from fixed values."""

    def __init__(self, name: str, log: list[tuple[Any, ...]]) -> None:
        self._name = name
        self._log = log
        self.found: dict[str, Any] | None = None
        self.results: list[dict[str, Any]] = []
        self.error: Exception | None = None

    def _call(self, method: str, *args: Any) -> None:
        if self.error is not None:
            raise self.error
        self._log.append((self._name, method, *args))

    async def find_one(self, query: Any, projection: Any) -> dict[str, Any] | None:
        self._call("find_one", query, projection)
        return self.found

    async def delete_many(self, query: Any) -> None:
        self._call("delete_many", query)

    async def insert_many(self, documents: Any) -> None:
        self._call("insert_many", documents)

    async def replace_one(self, query: Any, document: Any, upsert: bool) -> None:
        self._call("replace_one", query, document, upsert)

    async def aggregate(self, pipeline: Any) -> AsyncIterator[dict[str, Any]]:
        self._call("aggregate", pipeline)

        async def cursor() -> AsyncIterator[dict[str, Any]]:
            for document in self.results:
                yield document

        return cursor()


class FakeDatabase:
    def __init__(self) -> None:
        self.log: list[tuple[Any, ...]] = []
        self.collections = {
            name: FakeCollection(name, self.log) for name in ("profiles", "resume_lines")
        }

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections[name]

    async def command(self, command: Any) -> None:
        self.log.append(("command", command))


def _store(database: FakeDatabase) -> MongoResumeStore:
    return MongoResumeStore(cast(AsyncDatabase[Document], database))


def _run[T](work: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(work)


def _save(database: FakeDatabase) -> None:
    _run(_store(database).save(RESUME_ID, "resumes/me.docx", MODEL, LINES, VECTORS))


@pytest.mark.parametrize(("found", "expected"), [({"_id": RESUME_ID}, True), (None, False)])
def test_has_looks_for_the_profile_made_with_the_same_model(
    found: dict[str, Any] | None, expected: bool
) -> None:
    database = FakeDatabase()
    database["profiles"].found = found

    assert _run(_store(database).has(RESUME_ID, MODEL)) is expected
    assert database.log == [
        ("profiles", "find_one", {"_id": RESUME_ID, "embedding_model": MODEL}, {"_id": 1})
    ]


def test_save_makes_the_indexes_replaces_the_lines_and_writes_the_profile_last() -> None:
    database = FakeDatabase()

    _save(database)

    index_command, delete, insert, replace = database.log
    vector_index, resume_index = index_command[1]["indexes"]
    assert index_command[1]["createIndexes"] == "resume_lines"
    assert vector_index["key"] == {"vector": "cosmosSearch"}
    assert vector_index["cosmosSearchOptions"] == {
        "kind": "vector-ivf",
        "numLists": 1,
        "similarity": "COS",
        "dimensions": 3,
    }
    assert resume_index["key"] == {"resume_id": 1}
    assert delete == ("resume_lines", "delete_many", {"resume_id": RESUME_ID})
    assert insert[:2] == ("resume_lines", "insert_many")
    assert insert[2][1] == {
        "_id": f"{RESUME_ID}:1",
        "resume_id": RESUME_ID,
        "n": 1,
        "section": "Experience",
        "text": "Built REST APIs with FastAPI",
        "vector": [0.4, 0.5, 0.6],
    }
    assert replace == (
        "profiles",
        "replace_one",
        {"_id": RESUME_ID},
        {"resume_file": "resumes/me.docx", "embedding_model": MODEL, "line_count": 2},
        True,
    )


@pytest.mark.parametrize(("lines", "vectors"), [(LINES, VECTORS[:1]), ([], [])])
def test_save_refuses_no_lines_or_a_vector_count_that_differs(
    lines: list[ResumeLine], vectors: list[list[float]]
) -> None:
    database = FakeDatabase()

    with pytest.raises(ValueError, match="lines and"):
        _run(_store(database).save(RESUME_ID, "resumes/me.docx", MODEL, lines, vectors))

    assert database.log == []


def test_search_asks_for_the_closest_lines_of_one_resume() -> None:
    database = FakeDatabase()
    database["resume_lines"].results = [
        {"_id": f"{RESUME_ID}:1", "n": 1, "section": "Experience", "text": "Built", "score": 0.55}
    ]

    matches = _run(_store(database).search(RESUME_ID, [0.1, 0.2, 0.3], k=3))

    assert matches == [
        ResumeLineMatch(line=LINES[1].model_copy(update={"text": "Built"}), score=0.55)
    ]
    search, project = database.log[0][2]
    assert search == {
        "$search": {
            "cosmosSearch": {
                "vector": [0.1, 0.2, 0.3],
                "path": "vector",
                "k": 3,
                "filter": {"resume_id": {"$eq": RESUME_ID}},
            },
            "returnStoredSource": True,
        }
    }
    assert project["$project"]["score"] == {"$meta": "searchScore"}


def test_get_line_reads_one_line_by_its_key() -> None:
    database = FakeDatabase()
    database["resume_lines"].found = {
        "_id": f"{RESUME_ID}:1",
        "n": 1,
        "section": "Experience",
        "text": "Built REST APIs with FastAPI",
    }

    assert _run(_store(database).get_line(RESUME_ID, 1)) == LINES[1]
    assert database.log == [
        (
            "resume_lines",
            "find_one",
            {"_id": f"{RESUME_ID}:1"},
            {"n": 1, "section": 1, "text": 1},
        )
    ]


def test_get_line_is_none_for_a_line_that_is_not_stored() -> None:
    assert _run(_store(FakeDatabase()).get_line(RESUME_ID, 99)) is None


def test_a_driver_error_becomes_a_store_error_that_names_only_its_type() -> None:
    database = FakeDatabase()
    for collection in database.collections.values():
        collection.error = ServerSelectionTimeoutError("mongodb://user:secret@host refused")
    store = _store(database)

    for work in (
        store.has(RESUME_ID, MODEL),
        store.save(RESUME_ID, "resumes/me.docx", MODEL, LINES, VECTORS),
        store.search(RESUME_ID, [0.1], k=1),
        store.get_line(RESUME_ID, 0),
    ):
        with pytest.raises(ResumeStoreError, match="ServerSelectionTimeoutError") as raised:
            _run(work)
        assert "secret" not in str(raised.value)
        assert raised.value.__cause__ is None


def test_a_stored_line_that_is_not_valid_is_a_store_error_without_its_text() -> None:
    database = FakeDatabase()
    database["resume_lines"].results = [{"n": 1, "section": "", "text": "", "score": 0.5}]

    database["resume_lines"].found = {"n": 1, "section": ""}
    store = _store(database)

    for work in (store.search(RESUME_ID, [0.1], k=1), store.get_line(RESUME_ID, 1)):
        with pytest.raises(ResumeStoreError, match="not a valid ResumeLine") as raised:
            _run(work)
        assert raised.value.__cause__ is None
