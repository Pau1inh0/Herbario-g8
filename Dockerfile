FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 HF_HOME=/modelos

# torch versión CPU: la VM gratuita no tiene GPU (sirve para ARM y para x86)
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt

# el modelo de embeddings queda dentro de la imagen: el servidor arranca sin descargar nada
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
ENV HF_HUB_OFFLINE=1

COPY src ./src
COPY web ./web
COPY data ./data
RUN useradd --uid 1000 herbario && mkdir -p /registro && chown -R herbario /registro /modelos
USER herbario
EXPOSE 8000
CMD ["uvicorn", "web.servidor:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
