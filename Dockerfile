# RTL-Gym toolchain image: used for per-episode sandboxes, for scoring, and for the quickstart.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PIP_BREAK_SYSTEM_PACKAGES=1
RUN apt-get update && apt-get install -y --no-install-recommends \
        iverilog yosys python3 python3-pip procps ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
RUN pip3 install --no-cache-dir anthropic pytest numpy scikit-learn
# rtlgym package (for run_formal's CDC lint inside sandboxes). Scoring/quickstart mount the
# repo at /repo, which takes precedence when the working directory is /repo.
COPY rtlgym /opt/rtlgym/rtlgym
ENV PYTHONPATH=/opt/rtlgym
WORKDIR /repo
