from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: SecretStr
    secret_key: SecretStr = Field(min_length=32)
    admin_username: str = Field(min_length=3)
    admin_password_hash: SecretStr = Field(min_length=20)
    cookie_secure: bool = True
    media_dir: Path = Path("media")
    # имя бота без @; пока пусто, сайт вместо кнопки заказа показывает телефон
    bot_username: str = Field("", pattern=r"^([A-Za-z][A-Za-z0-9_]{4,31})?$")

    # нужны только процессу бота
    bot_token: SecretStr = SecretStr("")
    admin_group_id: int = 0
    admin_tg_ids: str = Field("", pattern=r"^[0-9, ]*$")

    @property
    def admin_ids(self) -> frozenset[int]:
        return frozenset(int(part) for part in self.admin_tg_ids.split(",") if part.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
