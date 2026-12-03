# What: test doubles that replace paid, networked services: embeddings, a scripted structured-
#       output LLM and a scripted tool-calling chat model.
# Why: unit tests must run offline, fast and for free.
# Used by: tests/test_rag.py, tests/test_onboarding_service.py, the graph tests (FakeStructuredLLM)
#          and the copilot tests (FakeToolLLM).

import hashlib
import math
import re

from langchain_core.embeddings import Embeddings


class KeywordEmbeddings(Embeddings):
    """Bag-of-words embeddings: texts that share words get similar vectors.

    Not as smart as a real model (no synonyms), but deterministic and good enough to check
    that "RAG chatbot" finds the document that talks about a RAG chatbot.
    """

    def __init__(self, dims: int = 512) -> None:
        self.dims = dims

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dims
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dims
            vector[bucket] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class FakeStructuredLLM:
    """Stands in for the chat model in graph tests: no network, fully scripted.

    `responders` maps an output schema (e.g. RequirementList) to either a fixed answer or a
    function that builds the answer from the prompt messages. Every call is recorded in
    `calls` as (schema name, messages), so tests can check what the LLM was asked.
    """

    def __init__(self, responders: dict) -> None:
        self.responders = responders
        self.calls: list[tuple[str, list]] = []

    def with_structured_output(self, schema, include_raw: bool = False):
        llm = self

        class _Runnable:
            def invoke(self, messages):
                llm.calls.append((schema.__name__, messages))
                responder = llm.responders[schema]
                answer = responder(messages) if callable(responder) else responder
                if isinstance(answer, Exception):
                    return {"raw": "bad", "parsed": None, "parsing_error": answer}
                return {"raw": "ok", "parsed": answer, "parsing_error": None}

        return _Runnable()

    def schemas_called(self) -> list[str]:
        return [name for name, _ in self.calls]


class FakeToolLLM:
    """Stands in for a tool-calling chat model in copilot tests.

    `script` is a list of answers, one per LLM call: an AIMessage (possibly with tool_calls)
    or a function that builds one from the messages. `bound` records which tool names were
    bound for each call, so tests can check the dynamic tool binding.

    The chat's topic guard asks for structured output (TopicCheck). `on_topic` decides the
    verdict (True, False, or an Exception to simulate a failure); `topic_checks` counts calls.
    """

    def __init__(self, script: list, on_topic: bool | Exception = True) -> None:
        self.script = list(script)
        self.bound: list[list[str]] = []
        self.calls: list[list] = []
        self._tools: list[str] = []
        self.on_topic = on_topic
        self.topic_checks = 0

    def with_structured_output(self, schema, include_raw: bool = False):
        from app.agent.state import TopicCheck

        llm = self

        class _Runnable:
            def invoke(self, messages):
                assert schema is TopicCheck, f"unexpected schema {schema.__name__}"
                llm.topic_checks += 1
                if isinstance(llm.on_topic, Exception):
                    raise llm.on_topic
                verdict = TopicCheck(on_topic=llm.on_topic, reason="fake verdict")
                return {"raw": "ok", "parsed": verdict, "parsing_error": None}

        return _Runnable()

    def bind_tools(self, tools):
        self._tools = [t.name for t in tools]
        return self

    def invoke(self, messages):
        self.bound.append(self._tools)
        self._tools = []
        self.calls.append(messages)
        answer = self.script.pop(0)
        return answer(messages) if callable(answer) else answer


# ---------------------------------------------------------------- time and a scripted provider
# For the reliability tests (deadlines, retries, typed errors, structured-output methods):
# a clock that only moves when a test moves it, and an OpenAI-compatible endpoint on httpx's
# mock transport, so the REAL client code runs (LangChain → openai SDK → httpx) and a test
# can read what actually went over the wire: the timeout of every request and its body.


class FakeClock:
    """A clock that tests move by hand: `clock()` is the time, `clock.sleep(s)` advances it.

    Example:
        clock = FakeClock()
        monkeypatch.setattr(llm_module, "_clock", clock)
        monkeypatch.setattr(llm_module, "_sleep", clock.sleep)
    """

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


def completion(
    content: str | None = "{}",
    *,
    finish_reason: str = "stop",
    refusal: str | None = None,
    tool_call: tuple[str, dict] | None = None,
    model: str = "openai/gpt-4o-mini",
    usage: tuple[int, int] = (10, 5),
):
    """A chat-completion HTTP answer. `tool_call=("TopicCheck", {...})` answers with a tool
    call (the "function_calling" method); `refusal="…"` is OpenAI's refusal field."""
    import json

    import httpx

    message: dict = {"role": "assistant", "content": content}
    if refusal is not None:
        message["refusal"] = refusal
    if tool_call is not None:
        name, arguments = tool_call
        message["content"] = None
        message["tool_calls"] = [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ]
    body = {
        "id": "cmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "finish_reason": finish_reason, "message": message}],
        "usage": {
            "prompt_tokens": usage[0],
            "completion_tokens": usage[1],
            "total_tokens": sum(usage),
        },
    }
    return httpx.Response(200, json=body)


def provider_error(status: int, headers: dict | None = None, message: str = "provider error"):
    """An HTTP error answer in the provider's shape, e.g. `provider_error(429, {"retry-after":
    "30"})`."""
    import httpx

    return httpx.Response(
        status, json={"error": {"message": message, "code": status}}, headers=headers or {}
    )


class FakeProvider:
    """An OpenAI-compatible chat endpoint for tests. No network: httpx's mock transport.

    `script` holds one entry per expected HTTP request: an `httpx.Response`, an exception to
    raise instead (e.g. `httpx.ConnectError("down")`), or a function `(number, body)` → one
    of those. The last entry repeats. Every request is recorded in `requests` as
    (timeout in seconds, JSON body), so a test can check the timeout really used per request.
    `seconds_per_request` moves the fake clock while a request is "in flight"; a request that
    would take longer than the timeout it was given is cut off at that timeout with
    `httpx.ReadTimeout`, which is what the real HTTP client does.
    """

    def __init__(
        self, script: list, clock: FakeClock | None = None, seconds_per_request: float = 0.0
    ) -> None:
        self.script = list(script)
        self.clock = clock
        self.seconds_per_request = seconds_per_request
        self.requests: list[tuple[float | None, dict]] = []

    def _handle(self, request):
        import json

        import httpx

        timeout = (request.extensions.get("timeout") or {}).get("read")
        body = json.loads(request.content)
        self.requests.append((timeout, body))
        if self.clock is not None:
            if timeout is not None and self.seconds_per_request > timeout:
                self.clock.advance(timeout)
                raise httpx.ReadTimeout("timed out", request=request)
            self.clock.advance(self.seconds_per_request)
        number = len(self.requests)
        entry = self.script[min(number, len(self.script)) - 1]
        answer = entry(number, body) if callable(entry) else entry
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def timeouts(self) -> list[float | None]:
        return [timeout for timeout, _ in self.requests]

    def chat_model(self, model: str = "openai/gpt-4o-mini", **options):
        """A real `ChatOpenAI` whose HTTP requests go to this fake. SDK retries are off, as
        in `get_llm()`."""
        import httpx
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            api_key="test-key-not-real",
            base_url="https://provider.invalid/v1",
            timeout=60,
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(self._handle)),
            **options,
        )
