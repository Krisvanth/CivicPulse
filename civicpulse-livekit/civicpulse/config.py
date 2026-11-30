from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # Paths
    root_dir: Path = PACKAGE_ROOT
    skills_dir: Path = field(default_factory=lambda: PACKAGE_ROOT / "skills")
    database_url: str = f"sqlite:///{PACKAGE_ROOT / 'civicpulse.db'}"

    # OpenAI-compatible LLM
    llm_provider: str = "auto"  # auto | openai | azure
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 30.0

    # Azure OpenAI (classic endpoint with api-version & deployment)
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_deployment: str = ""

    # Admin API auth
    admin_api_key: str = ""

    # SMTP & User Email
    user_email: str = "citizen@civicpulse.local"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = False
    smtp_from_email: str = "noreply@civicpulse.local"
    smtp_max_retries: int = 3
    smtp_enabled: bool = False

    # Department email overrides (env DEPT_EMAIL_<KEY>)
    department_email_overrides: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "Settings":
        target_env = env_file or (PACKAGE_ROOT / ".env.local")
        if target_env.is_file():
            load_dotenv(target_env, override=False)

        raw_db = os.environ.get("DATABASE_URL", "").strip()
        if not raw_db:
            db_url = f"sqlite:///{PACKAGE_ROOT / 'civicpulse.db'}"
        elif raw_db.startswith("sqlite:///") and not raw_db.startswith("sqlite:////") and raw_db != "sqlite:///:memory:":
            rel_path = raw_db.removeprefix("sqlite:///")
            db_url = f"sqlite:///{(PACKAGE_ROOT / rel_path).resolve()}"
        else:
            db_url = raw_db

        overrides: dict[str, str] = {}
        for key, value in os.environ.items():
            if key.startswith("DEPT_EMAIL_") and value.strip():
                dept_key = key.removeprefix("DEPT_EMAIL_").lower()
                overrides[dept_key] = value.strip()

        return cls(
            root_dir=PACKAGE_ROOT,
            skills_dir=Path(os.environ.get("SKILLS_DIR", str(PACKAGE_ROOT / "skills"))),
            database_url=db_url,
            llm_provider=os.environ.get("LLM_PROVIDER", "auto").strip().lower() or "auto",
            llm_api_key=os.environ.get("LLM_API_KEY", "").strip(),
            llm_base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").strip(),
            llm_model=os.environ.get("LLM_MODEL", "gpt-4o-mini").strip(),
            llm_timeout_seconds=float(os.environ.get("LLM_TIMEOUT_SECONDS", "30")),
            azure_openai_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip(),
            azure_openai_api_key=os.environ.get("AZURE_OPENAI_API_KEY", "").strip(),
            azure_openai_api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21").strip(),
            azure_openai_deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT", "").strip(),
            admin_api_key=os.environ.get("ADMIN_API_KEY", "").strip(),
            user_email=os.environ.get("USER_EMAIL", "").strip()
            or os.environ.get("SMTP_FROM_EMAIL", "citizen@civicpulse.local").strip(),
            smtp_host=os.environ.get("SMTP_HOST", "localhost").strip(),
            smtp_port=int(os.environ.get("SMTP_PORT", "1025")),
            smtp_username=os.environ.get("SMTP_USERNAME", "").strip(),
            smtp_password=os.environ.get("SMTP_PASSWORD", "").strip(),
            smtp_use_tls=_parse_bool(os.environ.get("SMTP_USE_TLS"), False),
            smtp_from_email=os.environ.get("SMTP_FROM_EMAIL", "noreply@civicpulse.local").strip(),
            smtp_max_retries=max(1, int(os.environ.get("SMTP_MAX_RETRIES", "3"))),
            smtp_enabled=_parse_bool(os.environ.get("SMTP_ENABLED"), False),
            department_email_overrides=overrides,
        )

    def use_azure_openai(self) -> bool:
        if self.llm_provider == "azure":
            return True
        if self.llm_provider == "openai":
            return False
        return bool(self.azure_openai_endpoint)
