FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt 'psycopg[binary]>=3.2,<4' && useradd --create-home --uid 10001 erp
COPY --chown=erp:erp backend/ .
USER erp
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
