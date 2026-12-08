# The agent's computer: Debian with sudo, dev tools, Claude Code, opencode and Antigravity CLI (agy).
# Its only network is the internal sandbox network; the egress proxy is its only way out.
FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.source=https://github.com/CyrusBrown/l0wagent

# Pin with --build-arg CLAUDE_CODE_VERSION=x.y.z (the adapter tracks the CLI's headless interface).
ARG CLAUDE_CODE_VERSION=stable
# opencode (for opencode Go) is pinned: its `run --format json` events are what the adapter reads.
ARG OPENCODE_VERSION=1.18.31
# Antigravity CLI (`agy`, for Google AI Pro) is pinned to one release build: its `--output-format stream-json`
# events are what the adapter reads. Build id and sha512s come from its installer's manifests
# (https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_<arch>.json).
ARG AGY_BUILD=1.5.23-4790387785728000
ARG AGY_SHA512_AMD64=cc4e39f1b45ea810ffebb0616d0d411202462429078fc95bd70ca944f6d9845c55b07c2a768107b19460aa8b7cdd83ec6894d050d43eba56dcee36414ca88397
ARG AGY_SHA512_ARM64=88cae256113f33260a6bff218c23e69724f07d2e62a50637b0195b5082abd73e7d2189fde58ed7ee8d6014b1720e71feab529f9a3579ddc26834c3c9eeeaa4e3
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl wget git jq ripgrep fd-find tini sudo procps psmisc less nano vim-tiny \
      unzip zip xz-utils bzip2 file tree sqlite3 build-essential pkg-config \
      nodejs npm openssh-client rsync dnsutils htop tmux bash-completion util-linux cron \
 && rm -rf /var/lib/apt/lists/*

# Claude Code (native build), installed system-wide; updates come from rebuilding the image.
RUN curl -fsSL https://claude.ai/install.sh | bash -s -- ${CLAUDE_CODE_VERSION} \
 && cp -L /root/.local/bin/claude /usr/local/bin/claude \
 && rm -rf /root/.local/share/claude /root/.local/bin/claude \
 && /usr/local/bin/claude --version

# opencode, installed system-wide from npm (the package ships a native binary per platform).
RUN npm install -g --prefix /usr/local "opencode-ai@${OPENCODE_VERSION}" \
 && /usr/local/bin/opencode --version

# Antigravity CLI (`agy`, for Google AI Pro via Google OAuth): one native binary, checked against its sha512.
ARG TARGETARCH
RUN case "${TARGETARCH:-$(dpkg --print-architecture)}" in \
      amd64) d=linux-x64; f=cli_linux_x64.tar.gz; sum="${AGY_SHA512_AMD64}";; \
      arm64) d=linux-arm; f=cli_linux_arm64.tar.gz; sum="${AGY_SHA512_ARM64}";; \
      *) exit 1;; esac \
 && cd /tmp && curl -fsSL -o agy.tar.gz "https://storage.googleapis.com/antigravity-public/antigravity-cli/${AGY_BUILD}/${d}/${f}" \
 && echo "${sum}  agy.tar.gz" | sha512sum -c - \
 && tar -xzf agy.tar.gz antigravity && install -m 0755 antigravity /usr/local/bin/agy && rm -f agy.tar.gz antigravity \
 && /usr/local/bin/agy --version

RUN pip install --no-cache-dir uv \
 && python -m venv /opt/runner/venv \
 && /opt/runner/venv/bin/pip install --no-cache-dir "fastapi==0.115.*" "uvicorn==0.32.*" "anyio>=4"

RUN useradd -m -u 1000 -s /bin/bash agent \
 && echo 'agent ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agent \
 && echo 'Defaults env_keep += "HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy"' > /etc/sudoers.d/proxy \
 && chmod 0440 /etc/sudoers.d/* \
 && mkdir -p /workspace /work/_inbox /cache /home/agent/.local/bin /home/agent/.claude \
 && ln -s /work/_inbox/_ext /external \
 && chown -R agent:agent /workspace /work /cache /home/agent

# The reviewer's account (S24): no sudo, its own home. The agent's home is 0700 (the entrypoint
# re-applies it on the volume), so the reviewer reads /workspace and /work only as "other".
RUN useradd -m -u 1001 -s /bin/bash reviewer \
 && chmod 0755 /home/reviewer \
 && chmod 0700 /home/agent \
 && git config --system --add safe.directory /workspace \
 && git config --system --add safe.directory '/work/*'

COPY runner/ /opt/runner/
COPY bin/ /usr/local/bin/
COPY seed/ /opt/seed/
# Extensions' managed folders: control writes /work/_inbox/_ext/<name>/<folder>/, the agent reads them as
# /external/<name>/<folder>/ (read-only like the rest of /work).
COPY entrypoint.sh /usr/local/sbin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/assistant /usr/local/bin/assistant-hook /usr/local/sbin/entrypoint.sh /opt/runner/fake_claude.py /opt/runner/fake_opencode.py /opt/runner/fake_gemini.py

ENV PATH=/home/agent/.local/bin:$PATH \
    NPM_CONFIG_PREFIX=/home/agent/.local \
    DISABLE_AUTOUPDATER=1 \
    AGY_CLI_DISABLE_AUTO_UPDATE=true \
    AGY_CLI_FORCE_FILE_TOKEN_STORAGE=true \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 \
    WORKSPACE=/workspace \
    RUNNER_STATE_DIR=/home/agent/.runner

WORKDIR /workspace
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/sbin/entrypoint.sh"]
