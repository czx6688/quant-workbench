import os
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
REQUIRED_SCHEMA = "0015_ai_profiles"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="QW_", env_file=ROOT / ".env", extra="ignore"
    )

    app_name: str = "Quant Workbench"
    jobs_enabled: bool = True
    qlib_python: Path = ROOT / "var" / "qlib-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    mining_data_dir: Path | None = None
    rd_spool: Path | None = None
    rd_compute_spool: Path | None = None
    agent_spool_root: Path | None = None
    database_url: str = f"sqlite:///{(ROOT / 'var' / 'workbench.db').as_posix()}"
    ai_endpoint: str = ""
    ai_model: str = ""
    ai_api_key: SecretStr = SecretStr("")

