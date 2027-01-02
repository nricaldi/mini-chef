"""Shared pytest fixtures and helpers for engine boundary tests."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from engine.config import Settings
from engine.main import create_app

NICO_HEADERS = {"X-API-Key": "dev-nico-key"}
GF_HEADERS = {"X-API-Key": "dev-gf-key"}

_ISOLATED_ENV_VARS = (
    "MOCK_EXTRACTION",
    "MOCK_ADAPTER",
    "MOCK_EXTRACTOR",
    "LLM_PROVIDER",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "LLM_API_KEY",
    "LLM_TIMEOUT_SECONDS",
)


@pytest.fixture(autouse=True)
def _isolate_llm_and_mock_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent caller shell LLM/mock env vars from leaking into offline tests."""
    for var in _ISOLATED_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "data_dir": tmp_path,
        "api_keys": "nico:dev-nico-key,gf:dev-gf-key",
        "mock_extraction": True,
        "static_dir": "",
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


async def poll_job(
    client: httpx.AsyncClient,
    job_id: str,
    *,
    headers: dict[str, str] = NICO_HEADERS,
    timeout: float = 5.0,
) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        response = await client.get(f"/v1/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()
        if data["status"] in {"succeeded", "failed"}:
            return data
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(f"Timed out waiting for job {job_id}: last state {data}")
        await asyncio.sleep(0.01)


@pytest.fixture
def engine_app(tmp_path: Path) -> FastAPI:
    return create_app(make_settings(tmp_path))


@pytest.fixture
async def client(engine_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with engine_app.router.lifespan_context(engine_app):
        transport = httpx.ASGITransport(app=engine_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
            yield async_client
