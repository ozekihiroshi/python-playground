# Python Playground

Lightweight browser-based Python 3.12 notebook playground designed for open self-study courses (Japanese & English) and Moodle LTI 1.3 integration on resource-constrained hosts.

## Features
- **Zero-login guest mode**: Edits persist in browser `localStorage`; Moodle LTI 1.3 users persist notebooks in SQLite (`/data/playground.sqlite`).
- **Ephemeral sandbox runner**: Each execution spawns an isolated Docker container (`--network none`, `--read-only`, memory/CPU/PID/timeout caps) with Python 3.12, `pandas`, `matplotlib` (with Japanese IPA font support & inline PNG capture), `openpyxl`, and `pytest`.
- **Moodle return flow**: Accepts `?lesson=<path>&return=<encoded_moodle_url>` so learners return directly to the exact Moodle lesson page.

## Build & Run
1. Place course notebook materials under `materials/` (and `runner/materials/` for runtime data files).
2. Copy `.env.example` to `.env` and set `APP_SECRET` (and optional `LTI_*` settings).
3. Build images and start:
   ```bash
   DOCKER_BUILDKIT=0 docker build -t python-playground-runner:20261204 runner
   DOCKER_BUILDKIT=0 docker build -t python-playground-web:20261204 .
   docker compose up -d
   ```
