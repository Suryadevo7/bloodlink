# Full (non-slim) image: it already ships libgomp1, the OpenMP runtime LightGBM needs,
# so the build does not depend on reaching a Debian package mirror.
FROM python:3.13

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src:/app \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src ./src
COPY scripts ./scripts
COPY dashboard ./dashboard
COPY alembic.ini .

# Synthetic data and models are deterministic (fixed seed), so build them into the image.
RUN python src/generate.py \
    && python -m bloodlink.train_forecast \
    && python -m bloodlink.train_response \
    && python -m bloodlink.evaluate > /dev/null

EXPOSE 8000 8501
CMD ["uvicorn", "bloodlink.api:app", "--host", "0.0.0.0", "--port", "8000"]
