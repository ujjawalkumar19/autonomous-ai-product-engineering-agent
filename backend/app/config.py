from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://agent:agent@db:5432/agent"
    jwt_secret: str
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4.1-mini"
    embedding_model: str = "text-embedding-3-small"
    sandbox_worker_url: str = ""
    sandbox_worker_token: str = ""
    auto_investigation_target: str = ""
    auto_investigation_org_ids: str = ""
    github_token: str = ""
    github_allowed_repository: str = ""
    github_base_branch: str = "main"
    demo_mode: bool = False


settings = Settings()
