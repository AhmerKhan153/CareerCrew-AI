# Python ↔ .NET map

The developer comes from .NET. Use these comparisons when explaining plans, issues and code.
Say where the analogy breaks down; don't force it.

| In this repo (Python) | Closest .NET equivalent | Where it differs |
| --- | --- | --- |
| `uv` | `dotnet` CLI + NuGet | Also creates the isolated environment (`.venv`) |
| `pyproject.toml` | `.csproj` | One file also holds linter, type-checker and test settings |
| uv workspace (`packages/*`, `apps/*`) | Solution (`.sln`) with several projects | Members are listed by folder pattern |
| `uv.lock` | `packages.lock.json` | Always generated |
| `.venv/` | Restored NuGet packages for this project | A folder inside the repo; never committed |
| Package (`packages/contracts`) | Class library project | |
| `import x` / `from x import y` | `using` | Imports run code at load time |
| Pydantic `BaseModel` | `record` + DataAnnotations / FluentValidation | Validation happens when the object is created |
| `Protocol` / abstract base class (a "port") | `interface` | Protocols are structural: no explicit "implements" |
| Adapter class | Class implementing the interface, registered in DI | Chosen by configuration at startup |
| FastAPI | ASP.NET Core Minimal APIs | |
| FastAPI `Depends(...)` | Built-in dependency injection | Declared per parameter, not in a container |
| Decorator (`@app.post`) | Attribute (`[HttpPost]`) | Decorators are functions that wrap the target |
| `async def` / `await` | `async Task` / `await` | Same idea; event loop instead of thread pool |
| Type hints + mypy (strict) | The C# compiler's type checking, nullable enabled | Checked by a tool, not at runtime |
| Ruff | Roslyn analyzers + `dotnet format` | |
| pytest, fixtures | xUnit, fixtures / `IClassFixture` | Plain functions, no test classes needed |
| `Makefile` | `dotnet` commands in a script, or Nuke / Cake | |
| pre-commit | Husky.NET | |
| Environment variables + `.env` | `appsettings.json` + user secrets + environment variables | |
| `uvicorn` | Kestrel | |
| Exceptions (`raise`, `try/except`) | `throw`, `try/catch` | |
| `list[str]`, `dict[str, int]` | `List<string>`, `Dictionary<string,int>` | |
| `StrEnum` | `enum` (with string values) | |
| Docker Compose stack | .NET Aspire AppHost | The Aspire Dashboard used here is the same one |
| Dapr (Python SDK / HTTP) | Dapr .NET SDK | Same building blocks and component files |
| Microsoft Agent Framework (Python) | Microsoft Agent Framework (.NET) | Same concepts: agents, workflows, checkpoints |
| OpenTelemetry (Python) | OpenTelemetry (.NET) / `ActivitySource` | A span is an `Activity` |
| Dapr pub/sub subscription (`GET /dapr/subscribe` + a POST route) | MassTransit `IConsumer<T>` / `[Topic]` on a controller action | The sidecar calls your app over HTTP; the reply body (`SUCCESS`/`RETRY`/`DROP`) is the ack |
| Dapr state store over HTTP | `IDistributedCache` / `DaprClient.GetStateAsync` | Keys are prefixed with the app ID unless `keyPrefix: none` |
| Dapr `Resiliency` YAML | Polly policies | Configured outside the code, per component |
| `@asynccontextmanager` / `async with` | `await using` + `IAsyncDisposable` | |
| FastAPI `lifespan` | `IHostedService` start/stop, or `builder.Services` singletons | One function: code before `yield` is start-up, after is shutdown |
| `create_app(...)` factory with fakes passed in | `WebApplicationFactory<T>` + `ConfigureTestServices` | |
| `httpx.MockTransport` | A fake `HttpMessageHandler` | |
| `openai.AsyncOpenAI` | `OpenAIClient` / `IChatClient` (Microsoft.Extensions.AI) | |
| `importlib.resources` (prompt files in a package) | Embedded resources (`GetManifestResourceStream`) | |
| `@dataclass(frozen=True)` | `record` (positional, immutable) | No validation; Pydantic is used where input is untrusted |
| `packages/telemetry` (`setup_telemetry`) | The `ServiceDefaults` project and its `AddServiceDefaults()` | Returns an object passed to the app; nothing is registered globally |
| `TracerProvider` / `Tracer` | `TracerProvider` / `ActivitySource` | |
| `FastAPI(telemetry=...)` | `AddAspNetCoreInstrumentation()` | Built into FastAPI; configured per app, not in a container |
| httpx instrumentation (`instrument_client`) | `AddHttpClientInstrumentation()` | Applied to one client object, not to every `HttpClient` |
| `SpanProcessor.on_start` | `BaseProcessor<Activity>.OnStart` | |
| OpenTelemetry context value (`run_scope`) | `AsyncLocal<T>` / `ILogger.BeginScope` | Follows the async call chain; not sent to other services (that would be `Baggage`) |
| `@contextmanager` / `with` | `using` + `IDisposable` | One function: code before `yield` is set-up, after is `Dispose` |
| `traceparent` header | The same header; `Activity.Current.Id` in W3C format | Dapr copies it through pub/sub |
| Agent Framework `Executor` + `@handler` (a workflow step) | `Executor` subclass with a `[MessageHandler]` method | The handler is picked by the type of the message's parameter |
| `WorkflowBuilder(...).add_edge(a, b, condition=...)` | `WorkflowBuilder.AddEdge(a, b, condition)` | |
| Superstep | The same term in .NET | One round in which every step with a waiting message runs; a checkpoint follows each |
| `CheckpointStorage` protocol (`DaprCheckpointStorage`) | `CheckpointManager` with a custom store, like an `IDistributedCache`-backed one | Passed to the workflow builder, not registered in a container |
| `ctx.set_state` / `ctx.get_state` (workflow shared state) | `context.QueueStateUpdateAsync` / `ReadStateAsync` | Saved in every checkpoint |
| `pickle` | `BinaryFormatter` | Same risk: loading can run code; this repo stores checkpoints as JSON instead |
| `BaseException` (above `Exception`) | No direct equivalent; closest is a non-catchable failure such as process exit | `except Exception` does not catch it; tests use it to stand in for a killed process |
| `dataclasses.replace(obj, field=...)` | `record with { Field = ... }` | |
| Agent Framework `Agent(client=..., instructions=...)` | `chatClient.AsAIAgent(instructions: ...)` | An agent is a model plus instructions and optional tools; the Reader has none |
| `agent.run(text, options={"response_format": Model})` | `IChatClient.GetResponseAsync<T>()` (structured output) | The model is given the JSON schema of a Pydantic model; `response.value` is the validated object |
| `OpenAIChatCompletionClient` (agent-framework-openai) | `OpenAIClient.GetChatClient(...).AsIChatClient()` | Wraps the `AsyncOpenAI` client the Worker already has |
| `SafetyCheck` port + `LlamaGuardSafetyCheck` | `ISafetyCheck` + an implementation registered in DI; in spirit an action filter that runs before the handler | It reports, it does not block |
| Ollama `Modelfile` (`models/`) | No .NET equivalent; closest is a Dockerfile for a model | `FROM` a base model, then a prompt template and parameters; built with `ollama create` |
| `functools.cache` on a function | `Lazy<T>` / a memoized static | Used in the evals to ask each model once |
| `pytest.mark.xfail` | `[Fact(Skip = ...)]`, but the test still runs | Expected to fail; an unexpected pass is reported |
| Dapr `Configuration` YAML (`--config`) | No .NET equivalent | The sidecar's own settings (tracing); identical when using the .NET SDK |
