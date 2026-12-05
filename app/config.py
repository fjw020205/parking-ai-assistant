"""应用配置：全部从环境变量读取，默认值仅用于本地演示。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    root: Path
    data_dir: Path
    db_path: Path
    kb_dir: Path
    backup_dir: Path
    access_code: str
    cookie_secure: bool
    cookie_name: str
    session_days: int
    max_message_len: int
    mcp_url: str
    mcp_timeout: float
    llm_provider: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_timeout: float
    asr_provider: str
    asr_secret_id: str
    asr_secret_key: str
    asr_region: str
    asr_timeout: float
    embedding_enabled: bool
    embedding_model: str
    embedding_min_score: float
    backup_interval_hours: int
    backup_keep: int
    version: str

    @property
    def demo_mode(self) -> bool:
        return self.llm_provider != "openai" or not self.llm_api_key

    @property
    def asr_enabled(self) -> bool:
        return self.asr_provider == "tencent" and bool(self.asr_secret_id and self.asr_secret_key)


def load_settings() -> Settings:
    data_dir = Path(os.getenv("PARKING_DATA_DIR", str(ROOT / "data"))).resolve()
    return Settings(
        root=ROOT,
        data_dir=data_dir,
        db_path=Path(os.getenv("PARKING_DB_PATH", str(data_dir / "parking.db"))),
        kb_dir=data_dir / "kb",
        backup_dir=data_dir / "backups",
        # 演示用默认口令，上线必须用环境变量 PARKING_ACCESS_CODE 覆盖
        access_code=os.getenv("PARKING_ACCESS_CODE", "demo2026"),
        cookie_secure=_env_bool("PARKING_COOKIE_SECURE", False),
        cookie_name="parking_session",
        session_days=_env_int("PARKING_SESSION_DAYS", 7),
        max_message_len=_env_int("PARKING_MAX_MESSAGE_LEN", 2000),
        mcp_url=os.getenv("PARKING_MCP_URL", "http://127.0.0.1:8765/mcp"),
        mcp_timeout=_env_float("PARKING_MCP_TIMEOUT", 10.0),
        llm_provider=os.getenv("PARKING_LLM_PROVIDER", "mock").strip().lower(),
        llm_api_key=os.getenv("PARKING_LLM_API_KEY", "").strip(),
        llm_base_url=os.getenv("PARKING_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        llm_model=os.getenv("PARKING_LLM_MODEL", "gpt-4o-mini"),
        llm_timeout=_env_float("PARKING_LLM_TIMEOUT", 20.0),
        asr_provider=os.getenv("PARKING_ASR_PROVIDER", "tencent").strip().lower(),
        asr_secret_id=os.getenv("PARKING_ASR_SECRET_ID", "").strip(),
        asr_secret_key=os.getenv("PARKING_ASR_SECRET_KEY", "").strip(),
        asr_region=os.getenv("PARKING_ASR_REGION", "ap-shanghai").strip(),
        asr_timeout=_env_float("PARKING_ASR_TIMEOUT", 20.0),
        embedding_enabled=_env_bool("PARKING_EMBEDDING", True),
        embedding_model=os.getenv("PARKING_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5"),
        embedding_min_score=_env_float("PARKING_EMBEDDING_MIN_SCORE", 0.5),
        backup_interval_hours=_env_int("PARKING_BACKUP_INTERVAL_HOURS", 24),
        backup_keep=_env_int("PARKING_BACKUP_KEEP", 7),
        version="1.2.0",
    )


settings = load_settings()
