FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
# Prebuilt Vite front door (frontend/dist). The app serves it at /; the
# build is reproducible with `npm run build` in frontend/.
COPY frontend/dist ./frontend/dist
# Non-root, and a writable data directory that the compose data volume mounts.
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /app/data \
 && chown -R app:app /app
ENV PYTHONPATH=/app/src HOST=0.0.0.0 PORT=8123 \
    CASHFLOW_ALLOW_NON_LOCAL=1
EXPOSE 8123
USER app
HEALTHCHECK CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8123')+'/health')"
CMD ["python","-m","cashflow.web.app"]
