# Outreach Engine: the hosted online demo, as one container.
# Build:  docker build -t outreach-engine .
# Run:    docker run -p 7860:7860 -e ANTHROPIC_API_KEY=sk-ant-... outreach-engine
# Without ANTHROPIC_API_KEY, visitors can still run it with their own key.

FROM node:22-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    OE_HOSTED=1 \
    PORT=7860 \
    OE_STATE_DIR=/tmp/outreach-engine
RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app . .
COPY --from=web --chown=app /src/web/dist ./web/dist
USER app
EXPOSE 7860
CMD ["python", "-m", "server", "--hosted"]
