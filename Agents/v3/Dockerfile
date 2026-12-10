FROM public.ecr.aws/docker/library/python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    libgdal-dev \
    gdal-bin \
    && rm -rf /var/lib/apt/lists/*

# Install CPU-only PyTorch first to keep the ECS image compact (~950MB vs 3GB+ CUDA)
RUN pip install --no-cache-dir torch==2.13.0 --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

# Pre-cache BGE embedding model so ECS replicas boot without HuggingFace cold-start delay
RUN TRANSFORMERS_VERBOSITY=debug python -c "from transformers import PreTrainedModel; from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"

COPY Agents/ ./Agents/
COPY CMIP6Data/ ./CMIP6Data/
COPY ERA5Data/ ./ERA5Data/

WORKDIR /app/Agents

ENV PYTHONUNBUFFERED=1 \
    BEDROCK_REGION=us-east-2 \
    BEDROCK_MODEL_ID=us.anthropic.claude-sonnet-5 \
    BEDROCK_FALLBACK_MODEL_ID=us.anthropic.claude-haiku-4-5-20251001-v1:0

EXPOSE 8501

CMD ["streamlit", "run", "app_new_streamlitv2.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true", "--server.fileWatcherType=none"]
