import asyncio
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import create_app
from gateway.limits import Quotas
from gateway.providers import Provider, stream
from gateway.service import Chat, Gateway

HEAD = {"Authorization": "Bearer student-demo"}
CHAT = "/v1/chat/completions"
BODY = {"messages": [{"role": "user", "content": "Explain fallback routing"}]}

def fixture(path):
    return Gateway(
        backends=[Provider("swift-demo", "swift"), Provider("atlas-demo", "atlas")],
        quotas=Quotas(path / "usage.db", burst=100, budget=25000),
    )

class LabTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.gate = fixture(cls.folder)
        cls.app = create_app(cls.folder, sample_only=True, gateway=cls.gate)
        cls.client = TestClient(cls.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.tmp.cleanup()

    def ask(self, q):
        r = self.client.post("/rag/ask", json={"question": q})
        self.assertEqual(r.status_code, 200)
        return r.json()

    def chat(self, **kwargs):
        return self.client.post(CHAT, headers=HEAD, json={**BODY, **kwargs})

    def test_interface(self):
        self.assertIn("Project Lab", self.client.get("/").text)
        self.assertIn("/v1/chat/completions", self.client.get("/static/lab.js").text)
        self.assertEqual(self.client.get("/openapi.json").status_code, 200)

    def test_auth_and_validation(self):
        self.assertEqual(self.client.post(CHAT, json=BODY).status_code, 401)
        self.assertEqual(self.chat(messages=[]).status_code, 422)
        self.assertEqual(
            self.client.post(
                "/v1/chat/completions",
                json={"task": "post"},
                headers={"origin": "https://example.org"},
            ).status_code,
            403,
        )

    def test_route_and_cache_isolation(self):
        result = self.chat(model="quality").json()
        self.assertEqual(result["model"], "atlas-demo")
        self.assertFalse(result["routing"]["cache_hit"])
        used = self.gate.limits.used("student")
        self.assertTrue(self.chat(model="quality").json()["routing"]["cache_hit"])
        self.assertEqual(self.gate.limits.used("student"), used)
        r = self.client.post(
            CHAT,
            json={**BODY, "model": "quality"},
            headers={"Authorization": "Bearer research-demo"},
        )
        self.assertFalse(r.json()["routing"]["cache_hit"])

    def test_timeout_and_outage(self):
        self.assertTrue(self.chat(fault="timeout").json()["routing"]["fallback"])
        used = self.gate.limits.used("student")
        self.assertEqual(self.chat(fault="all").status_code, 503)
        self.assertEqual(self.gate.limits.used("student"), used)

    def test_stream(self):
        r = self.chat(fault="primary", stream=True)
        self.assertEqual(r.headers["x-fallback"], "1")
        self.assertIn("data: [DONE]", r.text)
        events = [
            json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: {")
        ]
        self.assertGreater(len(events), 2)
        self.assertEqual(events[-1]["choices"][0]["finish_reason"], "stop")

    def test_midstream_failure_never_splices_answers(self):
        async def broken(*args):
            yield "first token"
            raise RuntimeError("simulated break")

        with patch("gateway.providers.stream", broken):
            response = self.chat(stream=True, cache=False)
        self.assertEqual(response.text.count("first token"), 1)
        self.assertIn("interrupted", response.text)
        self.assertEqual(response.headers["x-fallback"], "0")

    def test_no_request_text_in_metrics_or_spans(self):
        marker = "PRIVATE_EXAMPLE_123"
        self.chat(messages=[{"role": "user", "content": marker}], cache=False)
        output = self.client.get("/metrics").text + str(self.gate.monitor.recent)
        output += "".join(
            str(s.attributes) for s in self.gate.monitor.buffer.get_finished_spans()
        )
        self.assertIn("lab_tokens_total", output)
        self.assertNotIn("student-demo", output)
        self.assertNotIn(marker, output)

    def test_token_bucket_and_persistent_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.db"
            quota = Quotas(path, burst=1, rpm=0.01, budget=4)
            self.assertTrue(quota.take_credit("a"))
            self.assertFalse(quota.take_credit("a"))
            self.assertTrue(quota.take_credit("b"))
            day = quota.reserve("a", 3)
            with self.assertRaises(HTTPException):
                quota.reserve("a", 2)
            quota.release("a", day, 1)
            self.assertEqual(Quotas(path).used("a"), 2)

    def test_live_protocol_fixtures(self):
        # Exercise both wire formats entirely in memory without provider credentials.
        real = httpx.AsyncClient

        def handle(request):
            if request.url.path == "/anthropic":
                lines = [
                    {
                        "type": "content_block_delta",
                        "delta": {"type": "text_delta", "text": "hello"},
                    },
                    {"type": "message_stop"},
                ]
            else:
                lines = [{"choices": [{"delta": {"content": "hello"}}]}]
            body = (
                "".join("data: " + json.dumps(x) + "\n\n" for x in lines)
                + "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=body)

        async def read(provider):
            return [p async for p in stream(provider, BODY["messages"], 25)]

        with patch(
            "gateway.providers.httpx.AsyncClient",
            lambda **kw: real(transport=httpx.MockTransport(handle), **kw),
        ):
            for name in ["ollama", "openai", "anthropic"]:
                self.assertEqual(
                    asyncio.run(
                        read(Provider(name, "model", "https://fixture.local/" + name))
                    ),
                    ["hello"],
                )

    def test_admission_errors_and_missing_provider(self):
        for limit, label in [
            (Quotas(self.folder / "test1.db", burst=0), "rate"),
            (Quotas(self.folder / "test2.db", budget=3), "budget"),
        ]:
            isolated = Gateway(backends=[Provider("swift-demo", "swift")], quotas=limit)
            with self.assertRaises(HTTPException) as exc:
                asyncio.run(isolated.complete(Chat(**BODY), "a"))
            self.assertEqual(exc.exception.status_code, 429)
            self.assertIn(label, exc.exception.detail)

