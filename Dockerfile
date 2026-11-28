FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080

WORKDIR /app

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY target_service ./target_service
COPY orchestrator ./orchestrator
COPY frontend ./frontend
COPY run.py ./

EXPOSE 8080

CMD ["python", "run.py"]
