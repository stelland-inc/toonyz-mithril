# RLM PoC runner image (P1-3). Deps baked in so nothing is installed at run time (the network is closed).
FROM python:3.12-slim
RUN pip install --no-cache-dir dill==0.3.9 requests && useradd -m -u 10001 rlm
USER 10001
WORKDIR /workspace
