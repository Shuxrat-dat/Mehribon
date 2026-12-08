FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH
WORKDIR /app

RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY assets ./assets

# папка создаётся заранее, чтобы общий volume принадлежал обычному пользователю
RUN useradd --create-home app && mkdir /app/media && chown app /app/media
USER app
