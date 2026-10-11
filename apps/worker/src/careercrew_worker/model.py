"""What an Agent Framework agent talks to, built on the shared model client.

The client itself is opened by `careercrew_models`; the Reader agent gets Agent Framework's
chat client on the same connection.
"""

from agent_framework import SupportsChatGetResponse
from agent_framework.openai import OpenAIChatCompletionClient
from openai import AsyncOpenAI


def agent_chat_client(client: AsyncOpenAI, model: str) -> SupportsChatGetResponse:
    """What an Agent Framework agent talks to: chat completions for `model` over `client`."""
    return OpenAIChatCompletionClient(model=model, async_client=client)
