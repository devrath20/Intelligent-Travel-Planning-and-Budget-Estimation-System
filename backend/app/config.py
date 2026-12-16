from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "TripWise Travel Planner"
    database_path: str = "data/roamwise.db"
    geoapify_api_key: str = ""
    opentripmap_api_key: str = ""
    amadeus_api_key: str = ""
    amadeus_api_secret: str = ""
    amadeus_environment: str = "test"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
