FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY cloud/collector_requirements.txt ./requirements.txt
COPY src ./src
COPY collectors ./collectors
COPY cloud/collector_loop.py ./collector_loop.py

RUN pip install --no-cache-dir -r requirements.txt

ENV PYTHONPATH=/app/src

CMD ["python", "collector_loop.py"]
