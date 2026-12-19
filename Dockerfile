# Stage 1: Build React + Vite TypeScript frontend
FROM node:22-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI + AWS Bedrock runtime serving API + built SPA
FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    AWS_REGION=us-east-1 \
    S3_BUCKET=visionhack-user3-eyewear-345391062080 \
    S3_DATASET_KEY=odin_synthetic_customers_real_catalog.zip \
    S3_EMBEDDINGS_KEY=catalog_embeddings_titan_v2.npz \
    DATA_CACHE_DIR=/tmp/visionhack_data

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && \
    pip install --no-cache-dir --no-deps amazon-transcribe==0.6.4

COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

EXPOSE 8080
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8080"]
