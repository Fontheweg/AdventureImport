# Basis-Image per Build-Argument austauschbar (z. B. lokal getaggt)
ARG BASIS=python:3.13-slim
FROM ${BASIS}

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Leaflet einmalig beim Build holen (Prüfsumme fest) – zur Laufzeit kein CDN nötig
RUN python -c "import hashlib,urllib.request as u; d=u.urlopen('https://registry.npmjs.org/leaflet/-/leaflet-1.9.4.tgz',timeout=60).read(); assert hashlib.sha256(d).hexdigest()=='84c65a256e50657896f54c33bd857b6849ebe94c817803be818bf32a3dde0b77','Leaflet: Pruefsumme falsch'; open('/tmp/leaflet.tgz','wb').write(d)" \
 && mkdir -p /app/static/vendor \
 && tar -xzf /tmp/leaflet.tgz -C /tmp package/dist/leaflet.js package/dist/leaflet.css \
 && mv /tmp/package/dist/leaflet.js /tmp/package/dist/leaflet.css /app/static/vendor/ \
 && rm -rf /tmp/leaflet.tgz /tmp/package

COPY main.py track.py timezones.py ./
COPY static/ ./static/

RUN useradd --system --uid 10001 --no-create-home app
USER 10001

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]
