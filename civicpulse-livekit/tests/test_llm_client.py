from pathlib import Path
from types import SimpleNamespace

import pytest

from civicpulse.config import Settings
from civicpulse.container import build_container
from civicpulse.llm.client import AzureOpenAILLMClient, OpenAICompatibleLLMClient

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


def test_settings_auto_selects_azure_when_endpoint_configured():
    cfg_openai = Settings(llm_provider="auto", azure_openai_endpoint="")
    assert cfg_openai.use_azure_openai() is False

    cfg_azure = Settings(
        llm_provider="auto",
        azure_openai_endpoint="https://my-resource.openai.azure.com/",
        azure_openai_api_key="test-key",
        azure_openai_deployment="gpt-4o-mini",
    )
    assert cfg_azure.use_azure_openai() is True

    cfg_forced_openai = Settings(
        llm_provider="openai",
        azure_openai_endpoint="https://my-resource.openai.azure.com/",
    )
    assert cfg_forced_openai.use_azure_openai() is False


def test_container_builds_azure_and_openai_clients(tmp_path: Path):
    azure_settings = Settings(
        skills_dir=SKILLS_DIR,
        database_url=f"sqlite:///{tmp_path / 'az.db'}",
        azure_openai_endpoint="https://my-resource.openai.azure.com/",
        azure_openai_api_key="az-key",
        azure_openai_api_version="2024-10-21",
        azure_openai_deployment="gpt-4o-deploy",
    )
    azure_container = build_container(azure_settings)
    assert isinstance(azure_container.llm_client, AzureOpenAILLMClient)
    assert azure_container.llm_client.model == "gpt-4o-deploy"
    assert azure_container.llm_client.api_version == "2024-10-21"

    openai_settings = Settings(
        skills_dir=SKILLS_DIR,
        database_url=f"sqlite:///{tmp_path / 'oa.db'}",
        llm_api_key="oa-key",
        llm_model="gpt-4o-mini",
    )
    openai_container = build_container(openai_settings)
    assert isinstance(openai_container.llm_client, OpenAICompatibleLLMClient)
    assert openai_container.llm_client.model == "gpt-4o-mini"


def test_azure_client_supports_v1_and_classic_endpoints():
    v1_client = AzureOpenAILLMClient(
        azure_endpoint="https://my-resource.openai.azure.com/openai/v1",
        api_key="az-key",
        deployment="gpt-5.4",
    )
    assert v1_client.is_v1_endpoint is True
    assert str(v1_client._client.base_url) == "https://my-resource.openai.azure.com/openai/v1/"

    classic_client = AzureOpenAILLMClient(
        azure_endpoint="https://my-resource.openai.azure.com/",
        api_key="az-key",
        api_version="2024-10-21",
        deployment="gpt-4o",
    )
    assert classic_client.is_v1_endpoint is False
    assert classic_client.azure_endpoint == "https://my-resource.openai.azure.com"


def test_azure_client_requires_endpoint_and_deployment():
    with pytest.raises(ValueError, match="AZURE_OPENAI_ENDPOINT"):
        AzureOpenAILLMClient(azure_endpoint="", api_key="k", deployment="d")
    with pytest.raises(ValueError, match="AZURE_OPENAI_DEPLOYMENT"):
        AzureOpenAILLMClient(azure_endpoint="https://x.openai.azure.com/", api_key="k", deployment="")


async def test_azure_client_complete_json_parses_response():
    client = AzureOpenAILLMClient(
        azure_endpoint="https://my-resource.openai.azure.com/",
        api_key="az-key",
        api_version="2024-10-21",
        deployment="gpt-4o-deploy",
    )

    async def fake_create(**kwargs):
        assert kwargs["model"] == "gpt-4o-deploy"
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"intent": "grievance", "assistant_reply": "Where is the pothole?"}'
                    )
                )
            ]
        )

    client._client.chat.completions.create = fake_create  # type: ignore[method-assign]
    result = await client.complete_json([{"role": "user", "content": "Big pothole"}])
    assert result["intent"] == "grievance"
    assert result["assistant_reply"] == "Where is the pothole?"
