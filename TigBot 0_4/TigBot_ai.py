# SPDX-License-Identifier: GPL-3.0-only
# TigBot 2.0 modernization of TigBot by Blk-S-Bellamy and contributors.
"""Optional, bounded AI requests; importing this module never loads the SDK."""

from __future__ import annotations

import asyncio
from typing import Any, Callable


MAX_PROMPT_CHARS = 4000
MAX_REPLY_CHARS = 1900
MAX_OUTPUT_TOKENS = 512
REQUEST_TIMEOUT_SECONDS = 20.0
REQUEST_DEADLINE_SECONDS = 25.0
INSTRUCTIONS = (
    "You are Mr. Tig, a helpful Discord bot. Be concise, a little grumpy, "
    "and respectful. Do not claim to perform actions in the server."
)


class AIError(Exception):
    """Base class for safe, user-facing AI errors."""


class AIDisabledError(AIError):
    """AI has not been explicitly enabled."""


class AIConfigurationError(AIError):
    """AI is enabled but its local configuration is incomplete."""


class AIInputError(AIError):
    """The prompt is empty or exceeds the configured input bound."""


class AIRequestError(AIError):
    """The provider did not return a usable response."""


class AIService:
    """One optional SDK client, without stored conversation history.

    The caller must restrict guild/channel access, require a deliberate mention,
    and enforce cooldowns before calling ``respond``. ``store=False`` prevents
    Responses storage; it does not override the provider's data-retention policy.
    """

    def __init__(
        self,
        enabled: bool,
        api_key: str | None,
        model: str,
        *,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.enabled = enabled
        self._api_key = api_key
        self._model = model
        self._client_factory = client_factory
        self._client: Any = None
        self._closed = False
        if enabled and (not api_key or not api_key.strip()):
            raise AIConfigurationError("AI requires OPENAI_API_KEY when enabled.")
        if enabled and (not model or not model.strip()):
            raise AIConfigurationError("AI requires an OPENAI_MODEL when enabled.")

    def _get_client(self) -> Any:
        if self._client is None:
            factory = self._client_factory
            if factory is None:
                try:
                    from openai import AsyncOpenAI
                except ImportError:
                    raise AIConfigurationError(
                        "AI requires the optional OpenAI dependency."
                    ) from None
                factory = AsyncOpenAI
            try:
                self._client = factory(
                    api_key=self._api_key,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                    max_retries=1,
                )
            except Exception:
                # SDK exception strings may contain credentials or request data.
                raise AIConfigurationError("AI client setup failed.") from None
        return self._client

    async def respond(self, prompt: str) -> str:
        if not self.enabled:
            raise AIDisabledError("AI is disabled.")
        if self._closed:
            raise AIRequestError("AI is unavailable.")
        if not isinstance(prompt, str) or not prompt.strip():
            raise AIInputError("Please include a message for Mr. Tig.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise AIInputError(
                f"Please keep your message within {MAX_PROMPT_CHARS} characters."
            )
        client = self._get_client()
        try:
            response = await asyncio.wait_for(
                client.responses.create(
                    model=self._model,
                    instructions=INSTRUCTIONS,
                    input=prompt,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                    store=False,
                ),
                timeout=REQUEST_DEADLINE_SECONDS,
            )
            output = response.output_text
        except Exception:
            # CancelledError intentionally propagates so shutdown stays responsive.
            raise AIRequestError("AI is unavailable. Please try again later.") from None
        if not isinstance(output, str) or not output.strip():
            raise AIRequestError("AI returned no text. Please try again later.")
        output = output.strip()
        if len(output) > MAX_REPLY_CHARS:
            return output[: MAX_REPLY_CHARS - 1] + "…"
        return output

    async def close(self) -> None:
        """Release the optional HTTP client without creating one on shutdown."""
        self._closed = True
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.close()
            except Exception:
                raise AIRequestError("AI client cleanup failed.") from None
