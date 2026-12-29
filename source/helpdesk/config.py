"""Settings, read from the environment or source/.env."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .errors import ConfigError

SOURCE_DIR = Path(__file__).resolve().parent.parent
EFFORTS = ("low", "medium", "high")
READ_MODELS = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
ANSWER_MODELS = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
PLACEHOLDER_KEY = "your-api-key-here"
# A reserved domain, so nothing reaches a real company by accident.
TICKET_TO = "billing-review@authority.example"


@dataclass(frozen=True)
class Settings:
    api_key: str
    read_models: tuple[str, ...]
    answer_models: tuple[str, ...]
    extract_effort: str
    answer_effort: str
    max_workers: int
    database_path: Path
    llm_log_path: Path
    ticket_to: str = TICKET_TO
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""

    @property
    def can_send_email(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    def require_api_key(self) -> str:
        if not self.api_key or self.api_key == PLACEHOLDER_KEY:
            raise ConfigError(
                "No API key found. Copy source/.env.example to source/.env, "
                "set GEMINI_API_KEY, then restart. A key is free at aistudio.google.com."
            )
        return self.api_key


def _effort(name: str, default: str) -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in EFFORTS:
        raise ConfigError(f"{name} must be one of {', '.join(EFFORTS)}, not '{value}'.")
    return value


def _models(name: str, default: str) -> tuple[str, ...]:
    models = tuple(m.strip() for m in os.getenv(name, default).split(",") if m.strip())
    if not models:
        raise ConfigError(f"{name} must name at least one model.")
    return models


def load_settings() -> Settings:
    load_dotenv(SOURCE_DIR / ".env")
    workers = os.getenv("MAX_WORKERS", "3")
    if not workers.isdigit() or int(workers) < 1:
        raise ConfigError(f"MAX_WORKERS must be a whole number above 0, not '{workers}'.")
    port = os.getenv("SMTP_PORT", "465")
    if not port.isdigit():
        raise ConfigError(f"SMTP_PORT must be a number, not '{port}'.")
    return Settings(
        api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        read_models=_models("READ_MODELS", READ_MODELS),
        answer_models=_models("ANSWER_MODELS", ANSWER_MODELS),
        extract_effort=_effort("EXTRACT_EFFORT", "medium"),
        answer_effort=_effort("ANSWER_EFFORT", "medium"),
        max_workers=int(workers),
        database_path=SOURCE_DIR / os.getenv("DATABASE_PATH", "helpdesk.db"),
        llm_log_path=SOURCE_DIR / os.getenv("LLM_LOG_PATH", "../trajectory/llm_calls.jsonl"),
        ticket_to=os.getenv("TICKET_TO", "").strip() or TICKET_TO,
        smtp_host=os.getenv("SMTP_HOST", "").strip(),
        smtp_port=int(port),
        smtp_user=os.getenv("SMTP_USER", "").strip(),
        smtp_password=os.getenv("SMTP_PASSWORD", "").strip(),
    )
