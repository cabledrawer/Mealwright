# syntax=docker/dockerfile:1
# Mealwright: one container serving the API and the web app (spec section 3).
# Base images are pinned by digest; change them on purpose, in their own commit.

# --- 1. Build the web app ---------------------------------------------------------------
# The website is only static files, the same on every platform, so it is built once on the build
# machine's own platform. Building it under emulation froze the arm64 build of v0.10.0.
FROM --platform=$BUILDPLATFORM node:24-trixie-slim@sha256:7f486cabe892bff8fef04c0f7da8dba84a560be3e4e2740b7a86afc57ebec315 AS web
ENV NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false
WORKDIR /src/frontend
# The libraries first, from the package files alone: this layer is reused until a library
# changes, so a change to the app's own code doesn't install them all again.
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci
COPY frontend/ ./
# The app shows its own version (written in at build time); the version lives in one place.
COPY backend/pyproject.toml /src/backend/pyproject.toml
RUN npm run build

# --- 2. Install the backend into a virtual environment ----------------------------------
FROM python:3.14-slim-trixie@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d AS api
COPY --from=ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
# Pillow is only ever installed from its ready-made wheel (amd64 and arm64), never built
# here from source: if no wheel fits, the build stops.
# --locked (not just --frozen): a uv.lock that no longer matches pyproject.toml stops the
# build instead of being installed as it is.
RUN uv sync --locked --no-dev --no-install-project --no-build-package pillow
COPY backend/ ./
RUN uv sync --locked --no-dev --no-editable --no-build-package pillow

# --- 3. The image that runs --------------------------------------------------------------
FROM python:3.14-slim-trixie@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d
# Security fix (cabledrawer 8 Nov): the base image's zlib has CVE-2026-76844 and CVE-2026-85091
# (both HIGH), fixed in Debian's 1:1.3.dfsg+really1.3.1-1+deb13u1. Install exactly that version and
# nothing else, then remove apt's lists. Drop this once python:3.14-slim-trixie ships it.
# Security fix (cabledrawer 5 Dec): openssl, libssl3t64 and openssl-provider-legacy have
# CVE-2026-107494 and CVE-2026-124709 (both HIGH), fixed in 3.5.10-1~deb13u1; libzstd1 has
# CVE-2026-124851, fixed in 1.5.7+dfsg-1+deb13u1. Same rule: those exact versions, nothing else.
# The newest python:3.14-slim-trixie (5 Dec) still has openssl 3.5.9 and libzstd1 1.5.7+dfsg-1.
RUN apt-get update \
 && apt-get install --yes --no-install-recommends --only-upgrade \
      zlib1g=1:1.3.dfsg+really1.3.1-1+deb13u1 \
      openssl=3.5.10-1~deb13u1 \
      libssl3t64=3.5.10-1~deb13u1 \
      openssl-provider-legacy=3.5.10-1~deb13u1 \
      libzstd1=1.5.7+dfsg-1+deb13u1 \
 && rm -rf /var/lib/apt/lists/*
# A user with no login and no home folder; everything Mealwright keeps lives in /data.
# pip isn't needed at run time (uv installed everything above), and it carries its own
# copies of other libraries, so remove it.
RUN python -m pip uninstall --yes --quiet pip \
 && groupadd --system --gid 10001 mealwright \
 && useradd --system --uid 10001 --gid mealwright --no-create-home \
      --home-dir /nonexistent --shell /usr/sbin/nologin mealwright \
 && mkdir /data && chown mealwright:mealwright /data
COPY --from=api /app/backend/.venv /app/backend/.venv
COPY --from=web /src/frontend/build /app/frontend
# The licence notices of every library and font in the image (0.9.5), for anyone who has the image.
COPY THIRD-PARTY-NOTICES.md /app/THIRD-PARTY-NOTICES.md
ENV PATH=/app/backend/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MEALWRIGHT_DATA_DIR=/data \
    MEALWRIGHT_FRONTEND_DIR=/app/frontend
# The labels come last, so a new version, date or commit only changes the last layers and
# every layer above stays cached. The release build passes the three build arguments
# (docs/hardening.md); a plain `docker build` leaves them "unknown".
ARG VERSION=unknown
ARG CREATED=unknown
ARG REVISION=unknown
LABEL org.opencontainers.image.title="Mealwright" \
      org.opencontainers.image.description="Self-hosted meal planning, pantry and shopping." \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      org.opencontainers.image.source="<source repository URL>" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.created="${CREATED}" \
      org.opencontainers.image.revision="${REVISION}"
USER mealwright
VOLUME /data
EXPOSE 8080
# Asks the app itself, on the container's own loopback address. /api/v1/health answers 200 only when the database answers a trivial query (0.9.5).
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:8080/api/v1/health', timeout=4).status == 200 else 1)"]
CMD ["python", "-m", "mealwright"]
