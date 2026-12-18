########
# Pinned `uv` binary, copied into the stages that install Python deps
#
FROM ghcr.io/astral-sh/uv:0.13.7 AS uv


########
# Python dependencies builder
#
FROM python:3.13-slim-bookworm AS python-builder

WORKDIR /app
ENV LANG=C.UTF-8
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH="/venv/bin:$PATH"
ENV UV_PROJECT_ENVIRONMENT=/venv
# Overrides a local `.python-version` when the repo is mounted in. A version, not a path, so `uv pip` still finds `/venv` first on `PATH`
ENV UV_PYTHON=3.13
ENV UV_PYTHON_DOWNLOADS=never
ENV UV_NO_CACHE=1
ENV UV_COMPILE_BYTECODE=1

COPY docker/bin/apt-install /usr/local/bin/
RUN apt-install ca-certificates gettext build-essential libxml2-dev libxslt1-dev libxslt1.1 libpq-dev
COPY --from=uv /uv /usr/local/bin/

COPY pyproject.toml uv.lock ./

# Install Python deps
RUN uv sync --locked --no-dev


########
# Lockfile updates for `make compile-requirements`
#
# Kept separate from `python-builder`, whose `uv sync --locked` fails while
# `pyproject.toml` and `uv.lock` disagree, which is exactly when this is needed
#
FROM python:3.13-slim-bookworm AS uv-lock

WORKDIR /app
ENV UV_PYTHON=3.13
ENV UV_PYTHON_DOWNLOADS=never
ENV UV_NO_CACHE=1

COPY --from=uv /uv /usr/local/bin/


########
# assets builder and dev server
#
FROM node:24-slim AS assets

ENV PATH=/app/node_modules/.bin:$PATH
WORKDIR /app

# copy dependency definitions
COPY package.json package-lock.json ./

# install dependencies
RUN npm ci --verbose

# copy supporting files and media
COPY eslint.config.js .stylelintrc prettier.config.cjs .prettierignore webpack.config.js webpack.static.config.js ./
COPY ./webpack ./webpack
COPY ./media ./media
COPY ./tests/unit ./tests/unit

RUN npm run build --verbose


########
# django app runtime: the OS packages and the Python environment, without the code
#
FROM python:3.13-slim-bookworm AS app-runtime

# Extra python env
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
ENV PATH="/venv/bin:$PATH"

# add non-priviledged user
RUN adduser --uid 1000 --disabled-password --gecos '' --no-create-home webdev

WORKDIR /app
EXPOSE 8000

COPY docker/bin/apt-install /usr/local/bin/
# CI sets this to the ISO week, so the cached package layer, which ships in the release image,
# picks up Debian security updates at least weekly.
ARG APT_REFRESH_WEEK=local
RUN apt-install ca-certificates curl gettext git libmagickwand-dev libpq-dev libxslt1.1 sqlite3

# copy in Python environment
COPY --from=python-builder /venv /venv

COPY docker/gitconfig /etc/


########
# django app container: the runtime plus the code
#
FROM app-runtime AS app-base

# changes infrequently
COPY ./bin ./bin
COPY ./etc ./etc
COPY ./lib ./lib
COPY ./root_files ./root_files
COPY ./scripts ./scripts
COPY ./wsgi ./wsgi
COPY manage.py LICENSE CMS_CHANGELOG.md ./

# changes more frequently
COPY ./docker ./docker
COPY ./springfield ./springfield
COPY ./l10n ./l10n
COPY ./media ./media


########
# dev and test dependencies, built on the runtime so a code change doesn't reinstall them
#
FROM app-runtime AS devapp-deps

RUN apt-install make
COPY docker/bin/ssllabs-scan /usr/local/bin/ssllabs-scan
ENV UV_PROJECT_ENVIRONMENT=/venv
ENV UV_PYTHON=3.13
ENV UV_PYTHON_DOWNLOADS=never
ENV UV_NO_CACHE=1
ENV UV_COMPILE_BYTECODE=1
COPY --from=uv /uv /usr/local/bin/
COPY pyproject.toml uv.lock ./
RUN uv sync --locked

# for bpython
RUN mkdir /home/webdev/
RUN touch /home/webdev/.pythonhist
RUN chown -R webdev /home/webdev/


########
# expanded webapp image for testing and dev
#
FROM devapp-deps AS devapp

COPY --from=app-base /app /app
COPY ./setup.cfg ./.coveragerc ./conftest.py ./
COPY ./tests ./tests

# ThumbnailChoiceBlock (wagtail-thumbnail-choice-block >=0.3.0) scans its
# thumbnail_directory when the CMS blocks are imported, which happens during
# `migrate` in run-sync-all.sh below. The icons resolve via assets/ (populated
# from media/ by `npm run static`), which isn't in the image yet, so copy just
# that directory first. Copying icons-only (not all of assets/) keeps the
# expensive run-sync-all layer cached across unrelated asset changes.
COPY --from=assets /app/assets/img/firefox/flare/icons /app/assets/img/firefox/flare/icons

# GIT_SHA changes on every CI build, so the network fetch below reruns rather than being reused
# from the pushed image. Local builds keep the default and stay cached.
ARG GIT_SHA=latest
ENV GIT_SHA=${GIT_SHA}

RUN bin/run-sync-all.sh

RUN chown webdev:webdev -R .

USER webdev
CMD ["./bin/run-tests.sh"]

# media
RUN mkdir -p /app/custom-media
RUN chown -R webdev:webdev /app/custom-media


########
# final image for deployment
#
FROM app-base AS release

ARG DEMO_SERVER_ADMIN_USERS
ENV DEMO_SERVER_ADMIN_USERS=${DEMO_SERVER_ADMIN_USERS}

# ThumbnailChoiceBlock (wagtail-thumbnail-choice-block >=0.3.0) scans its
# thumbnail_directory when the CMS blocks are imported, which happens during
# `migrate` in run-sync-all.sh below. The icons resolve via assets/ (populated
# from media/ by `npm run static`), so the icon directory must be present before
# run-sync-all runs. Copying icons-only (the full assets/ is copied below) keeps
# the expensive run-sync-all layer cached across unrelated asset changes.
COPY --from=assets /app/assets/img/firefox/flare/icons /app/assets/img/firefox/flare/icons

# As in devapp: rerun the network fetch below on every CI build.
ARG GIT_SHA=latest
ENV GIT_SHA=${GIT_SHA}

RUN bin/run-sync-all.sh

COPY --from=assets /app/assets /app/assets

RUN honcho run --env docker/envfiles/prod.env docker/bin/build_staticfiles.sh

# Change User
RUN chown webdev:webdev -R .
USER webdev
CMD ["./bin/run.sh"]

RUN echo "${GIT_SHA}" > ./root_files/revision.txt
