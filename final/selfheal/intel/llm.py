"""LLM provider abstraction. Gemini (free tier) is the reference implementation;
additional providers implement the same two methods for head-to-head evaluation.
"""

import time
from abc import ABC, abstractmethod

from pydantic import BaseModel


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    latency_seconds: float = 0.0


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def generate_structured(self, prompt: str, schema: type[BaseModel]) -> tuple[BaseModel, Usage]:
        """One call, JSON-schema-constrained output parsed into `schema`."""

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embedding vectors for failure-memory retrieval."""


class GeminiProvider(LLMProvider):
    def __init__(self, api_key: str, model: str, embedding_model: str):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.embedding_model = embedding_model
        self.name = model

    def generate_structured(self, prompt: str, schema: type[BaseModel]) -> tuple[BaseModel, Usage]:
        start = time.monotonic()
        resp = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": schema,
                "temperature": 0.2,
            },
        )
        usage = Usage(
            input_tokens=getattr(resp.usage_metadata, "prompt_token_count", 0) or 0,
            output_tokens=getattr(resp.usage_metadata, "candidates_token_count", 0) or 0,
            latency_seconds=time.monotonic() - start,
        )
        return resp.parsed, usage

    def embed(self, texts: list[str]) -> list[list[float]]:
        resp = self.client.models.embed_content(model=self.embedding_model, contents=texts)
        return [e.values for e in resp.embeddings]


def make_provider(settings) -> LLMProvider:
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not set (get a free key at aistudio.google.com)")
    return GeminiProvider(settings.gemini_api_key, settings.model, settings.embedding_model)
