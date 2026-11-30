from __future__ import annotations

from dataclasses import dataclass

from civicpulse.config import Settings
from civicpulse.db.database import Database, init_database
from civicpulse.db.repository import ComplaintRepository
from civicpulse.email.base import EmailProvider
from civicpulse.email.service import EmailService
from civicpulse.email.smtp import LocalMockEmailProvider, SMTPEmailProvider
from civicpulse.llm.client import (
    AzureOpenAILLMClient,
    LLMClient,
    OpenAICompatibleLLMClient,
)
from civicpulse.orchestrator.orchestrator import ComplaintOrchestrator
from civicpulse.orchestrator.session import InMemorySessionStore
from civicpulse.skills.loader import SkillLoader


@dataclass
class CivicPulseContainer:
    settings: Settings
    skill_loader: SkillLoader
    database: Database
    repository: ComplaintRepository
    email_provider: EmailProvider
    email_service: EmailService
    llm_client: LLMClient
    session_store: InMemorySessionStore
    orchestrator: ComplaintOrchestrator


def build_container(
    settings: Settings | None = None,
    *,
    llm_client: LLMClient | None = None,
    email_provider: EmailProvider | None = None,
) -> CivicPulseContainer:
    cfg = settings or Settings.from_env()
    skill_loader = SkillLoader(
        cfg.skills_dir,
        email_overrides=cfg.department_email_overrides,
    )
    database = init_database(cfg.database_url, skill_loader=skill_loader)
    repository = ComplaintRepository(database)

    if email_provider is not None:
        provider = email_provider
    elif cfg.smtp_enabled:
        provider = SMTPEmailProvider(
            host=cfg.smtp_host,
            port=cfg.smtp_port,
            username=cfg.smtp_username,
            password=cfg.smtp_password,
            use_tls=cfg.smtp_use_tls,
        )
    else:
        provider = LocalMockEmailProvider()

    email_service = EmailService(
        provider=provider,
        repository=repository,
        from_email=cfg.user_email or cfg.smtp_from_email,
        max_retries=cfg.smtp_max_retries,
    )

    if llm_client is not None:
        resolved_llm: LLMClient = llm_client
    elif cfg.use_azure_openai():
        resolved_llm = AzureOpenAILLMClient(
            azure_endpoint=cfg.azure_openai_endpoint,
            api_key=cfg.azure_openai_api_key or cfg.llm_api_key,
            api_version=cfg.azure_openai_api_version,
            deployment=cfg.azure_openai_deployment or cfg.llm_model,
            timeout_seconds=cfg.llm_timeout_seconds,
        )
    else:
        resolved_llm = OpenAICompatibleLLMClient(
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_base_url,
            model=cfg.llm_model,
            timeout_seconds=cfg.llm_timeout_seconds,
        )

    session_store = InMemorySessionStore()
    orchestrator = ComplaintOrchestrator(
        skill_loader=skill_loader,
        llm_client=resolved_llm,
        repository=repository,
        email_service=email_service,
        session_store=session_store,
    )

    return CivicPulseContainer(
        settings=cfg,
        skill_loader=skill_loader,
        database=database,
        repository=repository,
        email_provider=provider,
        email_service=email_service,
        llm_client=resolved_llm,
        session_store=session_store,
        orchestrator=orchestrator,
    )
