FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY vte ./vte
RUN pip install --no-cache-dir .

EXPOSE 8000
CMD ["uvicorn", "vte.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
