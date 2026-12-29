FROM python:3.11-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends chromium >/dev/null && pip install -q anthropic pydantic python-dotenv httpx
