FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# Dependencies first, so editing the code does not reinstall them.
COPY requirements.lock ./
RUN pip install -r requirements.lock

COPY x_panopticus ./x_panopticus

# The user id matches the host's, so files in ./data belong to you.
ARG UID=1000
RUN useradd --uid ${UID} --create-home app && mkdir -p /data /credentials && chown app /data /credentials
USER app

ENV PANOPTICUS_DATA=/data PANOPTICUS_CREDENTIALS=/credentials PANOPTICUS_HOST=0.0.0.0 PANOPTICUS_PORT=8787
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8787/api/state', timeout=4)"]
CMD ["python", "-m", "x_panopticus"]
