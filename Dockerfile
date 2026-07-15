FROM python:3.12-slim

WORKDIR /app

COPY app.py /app/app.py
COPY gui /app/gui
COPY docker-entrypoint.sh /app/docker-entrypoint.sh

ENV PORT=8890
ENV JOB_AGENT_DB_PATH=/data/job_agent.db
ENV JOB_AGENT_IMPORT_INTERVAL_SECONDS=3600
ENV JOB_AGENT_AUTO_IMPORT=1

EXPOSE 8890

ENTRYPOINT ["/app/docker-entrypoint.sh"]
