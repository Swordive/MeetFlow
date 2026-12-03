FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# ffmpeg/ffprobe: audio validation and conversion. libsndfile: audio I/O for the ML libraries. DejaVu: PDF text.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libsndfile1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-ml.txt ./
RUN pip install -r requirements.txt

# Real transcription and diarization: build with  INSTALL_ML=true  (several GB; CPU-only PyTorch by default).
# For an NVIDIA GPU set TORCH_INDEX_URL=https://download.pytorch.org/whl/cu121 (or your CUDA version).
ARG INSTALL_ML=false
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN if [ "$INSTALL_ML" = "true" ]; then \
      pip install -r requirements-ml.txt --extra-index-url "$TORCH_INDEX_URL"; \
    fi
# GPU only (see docker-compose.gpu.yml): the cuBLAS and cuDNN 9 libraries CTranslate2 (faster-whisper) needs on an NVIDIA GPU.
ARG INSTALL_CUDA_LIBS=false
RUN if [ "$INSTALL_CUDA_LIBS" = "true" ]; then \
      pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"; \
    fi

COPY . .
RUN useradd --create-home appuser \
    && mkdir -p /app/storage /home/appuser/.cache \
    && chown -R appuser /app /home/appuser
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
