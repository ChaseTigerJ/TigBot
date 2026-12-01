# SPDX-License-Identifier: GPL-3.0-only
"""AI contract tests use synthetic values and never make network requests."""

import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "TigBot 0_4"))

import TigBot_ai as ai


class AIServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = SimpleNamespace(
            responses=SimpleNamespace(
                create=AsyncMock(return_value=SimpleNamespace(output_text="Hello."))
            ),
            close=AsyncMock(),
        )
        self.factory = Mock(return_value=self.client)
        self.service = ai.AIService(
            True, "synthetic-test-key", "test-model", client_factory=self.factory
        )

    async def test_disabled_service_never_imports_or_creates_client(self):
        with patch.dict(sys.modules, {"openai": None}):
            service = ai.AIService(False, None, "", client_factory=self.factory)
            with self.assertRaises(ai.AIDisabledError):
                await service.respond("Hello")
            await service.close()
        self.factory.assert_not_called()

    async def test_enabled_service_defers_sdk_import_until_request(self):
        with patch.dict(sys.modules, {"openai": None}):
            service = ai.AIService(True, "synthetic-test-key", "test-model")
            with self.assertRaises(ai.AIConfigurationError):
                await service.respond("Hello")

    async def test_enabled_service_requires_key_and_model(self):
        for key, model in [(None, "test-model"), (" ", "test-model"), ("test", "")]:
            with self.subTest(key_present=bool(key), model_present=bool(model)):
                with self.assertRaises(ai.AIConfigurationError):
                    ai.AIService(True, key, model)

    async def test_request_awaits_responses_with_bounds_and_storage_disabled(self):
        self.assertEqual(await self.service.respond("A test prompt"), "Hello.")
        self.factory.assert_called_once_with(
            api_key="synthetic-test-key", timeout=20.0, max_retries=1
        )
        self.client.responses.create.assert_awaited_once_with(
            model="test-model",
            instructions=ai.INSTRUCTIONS,
            input="A test prompt",
            max_output_tokens=512,
            store=False,
        )

    async def test_client_is_reused_and_closed_once(self):
        await self.service.respond("First prompt")
        await self.service.respond("Second prompt")
        self.factory.assert_called_once()
        await self.service.close()
        await self.service.close()
        self.client.close.assert_awaited_once()
        with self.assertRaises(ai.AIRequestError):
            await self.service.respond("After shutdown")
        self.assertEqual(self.client.responses.create.await_count, 2)

    async def test_close_before_request_never_constructs_client(self):
        await self.service.close()
        self.factory.assert_not_called()

    async def test_invalid_prompts_do_not_construct_client(self):
        for prompt in [None, "", "  ", "x" * (ai.MAX_PROMPT_CHARS + 1)]:
            with self.subTest(length=len(prompt) if prompt is not None else None):
                with self.assertRaises(ai.AIInputError):
                    await self.service.respond(prompt)
        self.factory.assert_not_called()

    async def test_reply_is_limited_to_single_discord_message(self):
        self.client.responses.create.return_value.output_text = "x" * 4000
        reply = await self.service.respond("Hello")
        self.assertEqual(len(reply), ai.MAX_REPLY_CHARS)
        self.assertTrue(reply.endswith("…"))

    async def test_empty_and_malformed_responses_are_safe_errors(self):
        for output in [None, "", "   ", 123]:
            self.client.responses.create.return_value.output_text = output
            with self.assertRaises(ai.AIRequestError):
                await self.service.respond("Hello")

    async def test_provider_errors_do_not_expose_request_or_key(self):
        self.client.responses.create.side_effect = RuntimeError(
            "synthetic-test-key private-test-prompt"
        )
        with self.assertRaises(ai.AIRequestError) as caught:
            await self.service.respond("private-test-prompt")
        self.assertNotIn("synthetic-test-key", str(caught.exception))
        self.assertNotIn("private-test-prompt", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertNotIn("synthetic-test-key", repr(self.service))

    async def test_client_setup_errors_are_sanitized(self):
        self.factory.side_effect = RuntimeError("synthetic-test-key")
        with self.assertRaises(ai.AIConfigurationError) as caught:
            await self.service.respond("Hello")
        self.assertNotIn("synthetic-test-key", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)

    async def test_request_timeout_cancels_waiting_call(self):
        cancelled = asyncio.Event()

        async def wait_forever(**kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.client.responses.create.side_effect = wait_forever
        with patch.object(ai, "REQUEST_DEADLINE_SECONDS", 0.01):
            with self.assertRaises(ai.AIRequestError):
                await self.service.respond("Hello")
        self.assertTrue(cancelled.is_set())

    async def test_cancellation_propagates_for_shutdown(self):
        self.client.responses.create.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.service.respond("Hello")

    async def test_cleanup_errors_are_sanitized(self):
        await self.service.respond("Hello")
        self.client.close.side_effect = RuntimeError("synthetic-test-key")
        with self.assertRaises(ai.AIRequestError) as caught:
            await self.service.close()
        self.assertNotIn("synthetic-test-key", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)


if __name__ == "__main__":
    unittest.main()
