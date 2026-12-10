FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir ".[demo]" && useradd -m -u 10001 mg && mkdir -p /app/.data && chown mg:mg /app/.data
COPY demo ./demo
USER mg
EXPOSE 5080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=10 CMD python -c "from urllib.request import urlopen; assert urlopen('http://127.0.0.1:5080/health',timeout=2).status==200"
CMD ["python","-m","demo.server","--host","0.0.0.0","--db","/app/.data/storage.db"]
