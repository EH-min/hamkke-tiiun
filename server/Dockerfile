FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Seoul

WORKDIR /app

# editable 설치(-e .)로 두어야 app/services/kits.py의 parents[2]/config/roadmap_templates.json 경로가 /app/config를 가리킨다.
COPY pyproject.toml ./
COPY app ./app
COPY agent ./agent
COPY config ./config

RUN pip install --no-cache-dir -e .

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
