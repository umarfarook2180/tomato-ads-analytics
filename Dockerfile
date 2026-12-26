FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

# Hugging Face Spaces expects 7860; Render/Fly/Railway inject $PORT.
ENV PORT=7860
EXPOSE 7860

# builds data/processed/tomato.duckdb from the committed parquet on first start, then serves UI + POST /api/ask
CMD ["sh", "-c", "uvicorn asgi:app --host 0.0.0.0 --port ${PORT}"]
