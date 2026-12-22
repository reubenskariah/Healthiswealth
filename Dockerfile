FROM python:3.11-slim

WORKDIR /app

COPY engine/requirements.txt ./engine/requirements.txt
RUN pip install --no-cache-dir -r engine/requirements.txt

COPY data ./data
COPY engine ./engine
COPY scripts ./scripts

EXPOSE 8000

CMD ["uvicorn", "engine.main:app", "--host", "0.0.0.0", "--port", "8000"]
