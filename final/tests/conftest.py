import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from selfheal.config import FailureCategory
from selfheal.gh.runs import FailedStep, RunInfo
from selfheal.intel.diagnose import Diagnosis, FileChange, ProposedFix
from selfheal.intel.llm import LLMProvider, Usage

FIXTURES = Path(__file__).parent / "fixtures"


class MockProvider(LLMProvider):
    """Deterministic provider: canned diagnosis + hash-based embeddings."""

    name = "mock"

    def __init__(self, diagnosis: Diagnosis | None = None):
        self.diagnosis = diagnosis or Diagnosis(
            category=FailureCategory.IMPORT_ERROR,
            root_cause="calculator/__init__.py imports calculator.helpers which does not exist",
            confidence=0.95,
            affected_files=["calculator/__init__.py"],
            explanation="The import of `clamp` from `.helpers` fails: no helpers module exists.",
            fix=ProposedFix(
                summary="Remove the import of the nonexistent helpers module",
                changes=[
                    FileChange(
                        path="calculator/__init__.py",
                        new_content=(
                            '"""A deliberately small calculator app."""\n\n'
                            "from .core import add, divide, multiply, subtract\n\n"
                            '__all__ = ["add", "subtract", "multiply", "divide"]\n'
                        ),
                    )
                ],
            ),
        )
        self.prompts: list[str] = []

    def generate_structured(self, prompt: str, schema: type[BaseModel]):
        self.prompts.append(prompt)
        return self.diagnosis, Usage(input_tokens=1000, output_tokens=200, latency_seconds=0.01)

    def embed(self, texts):
        # Stable pseudo-embeddings: character histogram over a small alphabet.
        out = []
        for t in texts:
            vec = [0.0] * 64
            for ch in t[:4000]:
                vec[ord(ch) % 64] += 1.0
            out.append(vec)
        return out


@pytest.fixture
def mock_provider():
    return MockProvider()


@pytest.fixture
def import_error_fixture():
    meta = json.loads((FIXTURES / "import_error_meta.json").read_text())
    steps = [FailedStep(**s) for s in meta.pop("failed_steps")]
    run = RunInfo(**meta, failed_steps=steps)
    return run, (FIXTURES / "import_error_logs.zip").read_bytes()
