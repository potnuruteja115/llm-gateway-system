"""Measure a real loopback HTTP server with two deterministic, simulated providers."""

import asyncio
import json
import math
import platform
import socket
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI

from .limits import Quotas
from .providers import Provider
from .service import Gateway


def percentile(values, p):
    return round(sorted(values)[math.ceil(len(values) * p) - 1], 2)


async def drive(port):
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=15
    ) as client:

        async def request(n, fault):
            body = dict(
                messages=[
                    dict(role="user", content=f"Explain fallback routing. Example {n}")
                ],
                model="fast",
                cache=False,
                fault=fault,
            )
            start = time.perf_counter()
            r = await client.post(
                "/v1/chat/completions",
                json=body,
                headers={"Authorization": "Bearer student-demo"},
            )
            ms = 1000 * (time.perf_counter() - start)
            r.raise_for_status()
            result = r.json()
            return dict(
                ms=round(ms, 3),
                fault=fault,
                provider=result["model"],
                fallback=result["routing"]["fallback"],
            )

        await request(-1, "none")
        rows = []
        for batch in range(12):
            fault = "primary" if 4 <= batch < 8 else "none"
            rows += await asyncio.gather(
                *(request(batch * 5 + i, fault) for i in range(5))
            )
    return rows


def benchmark():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        gate = Gateway(
            backends=[Provider("swift-demo", "swift"), Provider("atlas-demo", "atlas")],
            quotas=Quotas(Path(tmp) / "usage.db", burst=100, budget=100000),
        )
        app = FastAPI()
        app.include_router(gate.router())
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", access_log=False)
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.02)
            rows = asyncio.run(drive(port))
        finally:
            server.should_exit = True
            thread.join(timeout=4)
    times = [r["ms"] for r in rows]
    failed = [r for r in rows if r["fault"] == "primary"]
    return dict(
        environment=platform.system() + " / Python " + platform.python_version(),
        method="Loopback HTTP, two simulated providers, one warm-up, 12 batches of 5, cache disabled",
        n=len(rows),
        p50_ms=percentile(times, 0.50),
        p95_ms=percentile(times, 0.95),
        simulated_outages=len(failed),
        fallback_ok=sum(
            r["fallback"] and r["provider"] == "atlas-demo" for r in failed
        ),
        rows=rows,
    )


if __name__ == "__main__":
    data = benchmark()
    print({k: v for k, v in data.items() if k != "rows"})
    Path("results").mkdir(exist_ok=True)
    Path("results/gateway.json").write_text(json.dumps(data, indent=2), encoding="utf8")
