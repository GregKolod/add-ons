FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir shazamio aiohttp paho-mqtt tzdata

WORKDIR /app
COPY main.py index.html /app/

CMD ["python", "-u", "/app/main.py"]
