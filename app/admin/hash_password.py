"""Печатает строку для .env: python -m app.admin.hash_password"""

from getpass import getpass

from argon2 import PasswordHasher


def main() -> None:
    password = getpass("Новый пароль админки: ")
    if len(password) < 10:
        raise SystemExit("Пароль должен быть не короче 10 символов")
    if password != getpass("Повторите пароль: "):
        raise SystemExit("Пароли не совпали")
    # одинарные кавычки нужны: в хеше есть знаки $
    print(f"ADMIN_PASSWORD_HASH='{PasswordHasher().hash(password)}'")


if __name__ == "__main__":
    main()
