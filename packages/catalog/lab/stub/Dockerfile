# CloudForge lab stub. Built on your machine by `lab.sh up`; nothing is pulled from CloudForge.
FROM python:3.12.12-slim-bookworm
RUN pip install --no-cache-dir "psycopg[binary]==3.3.9" "redis==8.2.0"
COPY stub.py /app/stub.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8080
CMD ["python", "/app/stub.py"]
