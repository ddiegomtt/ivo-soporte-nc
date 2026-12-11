FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 jarvis
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# Precarga modelos OCR en la imagen: en runtime no se descarga nada
RUN python -c "from rapidocr import RapidOCR; RapidOCR()"
USER jarvis
ENV JARVIS_DATA_DIR=/data JARVIS_DB=/data/jarvis.db PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
