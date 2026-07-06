"""LLM provider abstraction."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any

from rhz.config import AgentConfig, EnvSettings


class LLMProvider(ABC):
    @abstractmethod
    async def chat(
        self,
        system: str,
        messages: list[dict[str, str]],
        tools: list[dict] | None = None,
    ) -> dict[str, Any]:
        """Send a chat completion request. Returns {content, tool_calls}."""


class AnthropicProvider(LLMProvider):
    def __init__(self, config: AgentConfig):
        import anthropic

        env = EnvSettings()
        if not env.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required for Anthropic provider")
        self.client = anthropic.AsyncAnthropic(api_key=env.anthropic_api_key)
        self.config = config

    async def chat(
        self,
        system: str,
        messages: list[dict[str, str]],
        tools: list[dict] | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": 4096,
            "system": system,
            "messages": messages,
            "temperature": self.config.temperature,
        }
        if tools:
            kwargs["tools"] = tools

        response = await self.client.messages.create(**kwargs)

        content = ""
        tool_calls = []
        for block in response.content:
            if block.type == "text":
                content += block.text
            elif block.type == "tool_use":
                tool_calls.append(
                    {"id": block.id, "name": block.name, "input": block.input}
                )

        return {"content": content, "tool_calls": tool_calls}


class OpenAIProvider(LLMProvider):
    def __init__(self, config: AgentConfig):
        import openai

        env = EnvSettings()
        if not env.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required for OpenAI provider")
        self.client = openai.AsyncOpenAI(api_key=env.openai_api_key)
        self.config = config

    async def chat(
        self,
        system: str,
        messages: list[dict[str, str]],
        tools: list[dict] | None = None,
    ) -> dict[str, Any]:
        all_messages = [{"role": "system", "content": system}] + messages
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": all_messages,
            "temperature": self.config.temperature,
        }
        if tools:
            kwargs["tools"] = [{"type": "function", "function": t} for t in tools]

        response = await self.client.chat.completions.create(**kwargs)
        choice = response.choices[0].message

        tool_calls = []
        if choice.tool_calls:
            for tc in choice.tool_calls:
                tool_calls.append(
                    {
                        "id": tc.id,
                        "name": tc.function.name,
                        "input": json.loads(tc.function.arguments),
                    }
                )

        return {"content": choice.content or "", "tool_calls": tool_calls}


def create_llm(config: AgentConfig) -> LLMProvider:
    if config.provider == "openai":
        return OpenAIProvider(config)
    return AnthropicProvider(config)
