# 02 · LLM Gateway with Fallback Routing

**Problem.** When every client calls a model directly, each one must repeat provider selection, monitoring and failure handling. A gateway puts those decisions behind one text chat endpoint.

```mermaid
flowchart TD
    A[Chat request] --> B[Key and rate credit]
    B -->|Rejected| C[401 or 429]
    B --> D{Cache hit?}
    D -->|Yes| E[Return cached text]
    D -->|No| F[Reserve estimated budget]
    F --> G[Choose first provider]
    G -->|First text| H[Stream and settle usage]
    G -->|Fails early| I[Try remaining providers]
    I -->|First text| H
    I -->|Exhausted| J[503 and refund]
```

## Demo

On the Gateway tab, try **First provider down**, **First provider slow**, and **All providers down**. The first two exercise the alternate provider. The third shows an error. Select **None**, send twice and watch for a cache hit. Change teams and repeat to demonstrate isolation.

## Call the API from Python

Run this in a separate terminal while the app is open. The bearer string is a local classroom example. The other demo team uses `research-demo`.

```python
import httpx

response = httpx.post(
    "http://127.0.0.1:8000/v1/chat/completions",
    headers={"Authorization": "Bearer student-demo"},
    json={
        "model": "auto",
        "messages": [{"role": "user", "content": "Explain fallback routing"}],
        "fault": "primary"
    },
    timeout=30,
)
response.raise_for_status()
data = response.json()
print(data["model"], data["routing"])
print(data["choices"][0]["message"]["content"])
```

The endpoint implements a subset of OpenAI chat completions for plain text. It supports system, user and assistant roles, a final user message, `max_tokens`, and server-sent events via `stream=true`. Model aliases are `fast`, `quality` and `auto`. Demo-only `fault` accepts `none`, `primary`, `timeout` or `all`. Set `cache=false` to disable reuse. Unrecognised fields are rejected. Tools, vision and multi-choice responses are outside this subset.

## Decisions worth explaining

- [Routing](service.py) uses a simple rule. Longer prompts and keywords such as *compare* select the reverse provider order. Benchmark on your own tasks before calling a provider faster or more capable.
- [Providers](providers.py) stream text. Before the first token the service can switch providers. A failure later produces an error, since appending another answer would mislead the reader. The full reply is cached only after a clean finish.
- [Limits](limits.py) spend a request credit even on a cache hit. The default bucket holds 12 credits and refills at 60 per minute. The daily budget is 25,000 estimated tokens per team, stored in SQLite. Reservation uses estimated input plus the maximum output. Completion refunds unused capacity. Estimates use roughly four characters per token and can differ from actual billing.
- The cache holds at most 128 replies for 180 seconds. Keys separate teams, routes, limits and messages. Output text is in process memory. Keep personal data out of prompts.
- [Observability](observe.py) records OpenTelemetry spans in a bounded in-memory buffer and exposes Prometheus counters and a histogram at [metrics](http://127.0.0.1:8000/metrics). Traces omit message bodies and credentials.

## Measurement

Run `python -m gateway.benchmark`. After warm-up, 12 batches send five simultaneous HTTP requests each to a loopback server. The middle four batches force the first provider down before it returns any text. Compare the 30th and 57th sorted latencies for the median and p95. The recorded run used simulated replies. Real network and inference times will differ.

**Next experiment.** Compare the latency distribution with caching on and off. Report the hit rate, concurrency and number of requests with your figures.
