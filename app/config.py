from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Default Postgres (docker compose). Set DATABASE_URL=sqlite:///./kestrel.db if Docker is down.
    database_url: str = "postgresql+psycopg2://kestrel:kestrel@localhost:5432/kestrel"
    openai_api_key: str = ""
    kestrel_vision_model: str = "gpt-4o"
    kestrel_reasoning_model: str = "gpt-4o-mini"
    frames_per_clip: int = 4
    upload_dir: str = "./uploads"
    confidence_weak_threshold: float = 0.55
    max_agent_steps: int = 12

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()