"""The resume store of a service: DocumentDB at an address that Dapr keeps as a secret."""

from contextlib import AsyncExitStack

import httpx
from pymongo.errors import PyMongoError

from careercrew_dapr import DaprSecretError, read_secret
from careercrew_documentdb.lazy import LazyResumeStore
from careercrew_documentdb.resume_store import MongoResumeStore, open_database
from careercrew_ports import ResumeStore, ResumeStoreError


def resume_store_from_secret(
    dapr: httpx.AsyncClient,
    *,
    secret_store: str,
    secret_name: str,
    database_name: str,
    connections: AsyncExitStack,
) -> LazyResumeStore:
    """A store that reads its address from the sidecar and connects on first use.

    The connection is handed to `connections`, which closes it when the service stops.
    """

    async def connect() -> ResumeStore:
        try:
            uri = await read_secret(dapr, secret_store, secret_name)
        except DaprSecretError as exc:
            raise ResumeStoreError(str(exc)) from exc
        try:
            database = await connections.enter_async_context(open_database(uri, database_name))
        except (PyMongoError, ValueError):
            # `from None`: the driver's message quotes the address.
            raise ResumeStoreError(f"The secret {secret_name} is not a database address") from None
        return MongoResumeStore(database)

    return LazyResumeStore(connect)
