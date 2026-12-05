from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./studygroup.db"
    max_room_members: int = 5
    secret_key: str = "dev-only-change-me"
    upload_dir: str = "./uploads"


settings = Settings()
