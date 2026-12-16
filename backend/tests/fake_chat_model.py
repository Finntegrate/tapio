"""A fake chat model for tests that need the real structured-output chain (#210)."""

from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field

type Reply = BaseModel | str | Exception
"""What the fake model answers: a schema value, raw content, or a failure to raise."""


class FakeChatModel(ChatOllama):
    """A real ``ChatOllama`` whose provider call is replaced by ``respond``.

    Only the call to the provider is overridden, so ``with_structured_output`` binds its real
    parser and ``StructuredOutputModel`` runs unchanged: a test sees the same parse and infra
    failures production does, without reaching into either class's private attributes.

    ``respond`` gets the prompt text (the last message's content) and returns the reply: a
    Pydantic model is sent as its JSON, which is what Ollama's structured-output mode produces;
    a string is sent as raw content, for malformed or incomplete output; an exception is
    raised as the provider call's failure. Every prompt is recorded in ``received``.
    """

    respond: Callable[[str], Reply]
    received: list[str] = Field(default_factory=list)

    def _reply(self, messages: list[BaseMessage]) -> ChatResult:
        prompt = str(messages[-1].content)
        self.received.append(prompt)
        reply = self.respond(prompt)
        if isinstance(reply, Exception):
            raise reply
        content = reply.model_dump_json() if isinstance(reply, BaseModel) else reply
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return self._reply(messages)

    async def _agenerate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return self._reply(messages)


def replying_with(*replies: Reply) -> Callable[[str], Reply]:
    """A ``respond`` callable that gives ``replies`` in order, repeating the last one."""
    queue = list(replies)

    def respond(_prompt: str) -> Reply:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return respond
