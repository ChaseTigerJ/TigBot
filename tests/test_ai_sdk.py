"""Exercise the installed optional SDK over a fake transport, never the network."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "TigBot 0_4"))
from TigBot_ai import AIService


@unittest.skipUnless(importlib.util.find_spec("openai"), "Optional OpenAI SDK is not installed")
class RealSDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_async_responses_contract_without_network(self):
        import httpx
        from openai import AsyncOpenAI

        requests = []

        def respond(request):
            requests.append(request)
            self.assertEqual(request.url.path, "/v1/responses")
            body = json.loads(request.content)
            self.assertEqual(body["input"], "Synthetic test prompt")
            self.assertEqual(body["model"], "test-model")
            self.assertEqual(body["max_output_tokens"], 512)
            self.assertIs(body["store"], False)
            return httpx.Response(200, json={
                "id": "resp_test", "object": "response", "created_at": 0,
                "status": "completed", "model": "test-model",
                "output": [{"type": "message", "id": "msg_test", "role": "assistant",
                            "status": "completed", "content": [{"type": "output_text", "text": "Test reply", "annotations": []}]}],
            })

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        service = AIService(True, "synthetic-test-key", "test-model", client_factory=lambda **kwargs: AsyncOpenAI(http_client=client, **kwargs))
        try:
            self.assertEqual(await service.respond("Synthetic test prompt"), "Test reply")
            self.assertEqual(len(requests), 1)
        finally:
            await service.close()
        self.assertTrue(client.is_closed)
