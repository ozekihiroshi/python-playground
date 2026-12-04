from __future__ import annotations

import asyncio
from collections import defaultdict, deque
import json
import os
import socket
import time

import docker
from docker.errors import DockerException

RESULT_MARKER = "__PY_PLAYGROUND_RESULT_JSON__:"


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit_per_minute: int) -> bool:
        now = time.monotonic()
        bucket = self._hits[key]
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= limit_per_minute:
            return False
        bucket.append(now)
        return True


class PythonSandboxRunner:
    def __init__(self) -> None:
        self.image = os.environ.get("RUNNER_IMAGE", "python-playground-runner:20261204").strip()
        self.mem_limit = os.environ.get("RUNNER_MEM_LIMIT", "256m").strip()
        self.cpu_limit = float(os.environ.get("RUNNER_CPU_LIMIT", "0.8").strip())
        self.pids_limit = int(os.environ.get("RUNNER_PIDS_LIMIT", "64").strip())
        self.timeout_sec = int(os.environ.get("RUNNER_TIMEOUT_SEC", "15").strip())
        max_conc = max(1, int(os.environ.get("MAX_CONCURRENT_RUNS", "2").strip()))
        self._semaphore = asyncio.Semaphore(max_conc)

    async def execute(self, *, cells: list[dict[str, str]], stdin_text: str = "") -> dict:
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=20.0)
        except TimeoutError:
            return {
                "status": "busy",
                "elapsed_ms": 0,
                "error": "現在ほかのコードが実行中です。数秒おいて再度実行してください。",
                "cells": [],
            }
        try:
            return await asyncio.to_thread(self._run_sync, cells, stdin_text)
        finally:
            self._semaphore.release()

    def _run_sync(self, cells: list[dict[str, str]], stdin_text: str) -> dict:
        started = time.monotonic()
        payload = (
            json.dumps(
                {
                    "cells": [{"id": c["id"], "code": c["source"]} for c in cells],
                    "stdin_text": stdin_text,
                },
                ensure_ascii=False,
            )
            + "\n"
        ).encode("utf-8")

        client = docker.from_env()
        container = None
        try:
            container = client.containers.create(
                image=self.image,
                network_mode="none",
                read_only=True,
                tmpfs={
                    "/work": "rw,noexec,nosuid,size=64m,uid=65534,gid=65534",
                    "/tmp": "rw,noexec,nosuid,size=32m,uid=65534,gid=65534",
                },
                mem_limit=self.mem_limit,
                memswap_limit=self.mem_limit,
                nano_cpus=int(self.cpu_limit * 1_000_000_000),
                pids_limit=self.pids_limit,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                user="65534:65534",
                stdin_open=True,
                detach=True,
            )
            sock = container.attach_socket(params={"stdin": 1, "stream": 1})
            container.start()
            try:
                raw_sock = getattr(sock, "_sock", sock)
                raw_sock.sendall(payload)
                raw_sock.shutdown(socket.SHUT_WR)
            finally:
                sock.close()

            timed_out = False
            try:
                res = container.wait(timeout=self.timeout_sec)
                exit_code = int(res.get("StatusCode", -1))
            except Exception:
                timed_out = True
                try:
                    container.kill()
                except Exception:
                    pass
                exit_code = 137

            raw_out = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")
            raw_err = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")
            elapsed_ms = int((time.monotonic() - started) * 1000)

            if timed_out or exit_code == 137:
                return {
                    "status": "timeout",
                    "elapsed_ms": elapsed_ms,
                    "error": f"実行時間が上限（{self.timeout_sec}秒）またはメモリ上限（{self.mem_limit}）を超えたため終了しました。",
                    "cells": [],
                }

            idx = raw_out.rfind(RESULT_MARKER)
            if idx != -1:
                json_str = raw_out[idx + len(RESULT_MARKER) :].strip()
                parsed = json.loads(json_str)
                parsed["elapsed_ms"] = elapsed_ms
                return parsed

            return {
                "status": "error",
                "elapsed_ms": elapsed_ms,
                "error": (raw_err or raw_out or "実行結果を取得できませんでした。")[:4000],
                "cells": [],
            }
        except DockerException as exc:
            return {
                "status": "error",
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "error": f"サンドボックス起動エラー: {exc}",
                "cells": [],
            }
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    pass
