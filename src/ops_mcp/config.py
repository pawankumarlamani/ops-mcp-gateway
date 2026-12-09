from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    db_path: str = "ops_enterprise.db"
    environment: str = "development"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "gpt-4o-mini"

    model_config = SettingsConfigDict(env_prefix="OPS_", env_file=".env", extra="ignore")


settings = Settings()