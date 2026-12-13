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

    # push-уведомления курьерам; без ключей кнопка push в кабинете не показывается
    vapid_subject: str = ""
    vapid_public_key: str = Field("", pattern=r"^[A-Za-z0-9_-]*$")
    vapid_private_key: SecretStr = SecretStr("")

    # онлайн-оплата: без ключей способ оплаты остаётся «не подключён» (NOT_CONFIGURED)
    site_url: str = Field("", pattern=r"^(https?://[^/\s]+)?$")  # для адресов возврата
    # провайдеры в рабочем режиме через запятую; остальные показываются как тестовые
    payments_live: str = Field("", pattern=r"^[a-z, ]*$")
    click_service_id: int = 0
    click_merchant_id: int = 0
    click_merchant_user_id: int = 0
    click_secret_key: SecretStr = SecretStr("")
    payme_merchant_id: str = Field("", pattern=r"^[A-Za-z0-9]*$")
    payme_login: str = ""
    payme_key: SecretStr = SecretStr("")
    payme_checkout_url: str = "https://checkout.paycom.uz"
    paynet_service_id: int = 0
    paynet_login: str = ""
    paynet_password: SecretStr = SecretStr("")
    uzum_base_url: str = Field("", pattern=r"^(https://[^\s]+)?$")  # выдаёт Uzum: тест или прод
    uzum_terminal_id: str = ""
    uzum_api_key: SecretStr = SecretStr("")

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key.get_secret_value())

    @property
    def admin_ids(self) -> frozenset[int]:
        return frozenset(int(part) for part in self.admin_tg_ids.split(",") if part.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
