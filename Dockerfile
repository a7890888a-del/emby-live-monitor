FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
LABEL org.opencontainers.image.source="https://github.com/a7890888a-del/emby-live-monitor"
LABEL org.opencontainers.image.title="Emby Live Monitor"
COPY seek-panel/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY admin_server.py monitor_server.py ./
COPY admin-static ./admin-static
COPY public ./public
COPY seek-panel/app.py ./seek-panel/app.py
COPY seek-panel/static ./seek-panel/static
RUN mkdir -p /data /bridge /app/data
