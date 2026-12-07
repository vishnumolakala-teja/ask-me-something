"""Seed and evaluate the synthetic dataset through the local public API."""

import argparse
import secrets
from time import monotonic, sleep

import httpx
from evaluate import main as evaluate


def main():
    import os
    import sys
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--report", default="evaluation-report.json")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=180, trust_env=False) as client:
        token = os.getenv("RAG_EVAL_TOKEN")
        if not token:
            response = client.post(
                "/v1/auth/register",
                json={
                    "email": f"synthetic-{secrets.token_hex(8)}@example.com",
                    "password": secrets.token_urlsafe(36),
                },
            )
            response.raise_for_status()
            token = response.json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        response = client.post(
            "/v1/knowledge-bases", json={"name": f"Synthetic {secrets.token_hex(4)}"}
        )
        response.raise_for_status()
        kb = response.json()["id"]
        try:
            files = [
                ("files", (path.name, path.read_bytes()))
                for path in sorted(Path("datasets/sample-documents").glob("*.md"))
            ]
            response = client.post("/v1/documents", data={"kb_id": kb}, files=files)
            response.raise_for_status()
            start = monotonic()
            for item in response.json():
                wait_for_job(client, item["job_id"], start)
            print(f"Indexed {len(files)} documents in {monotonic() - start:.2f}s", flush=True)
            os.environ["RAG_EVAL_TOKEN"] = token
            sys.argv = [sys.argv[0], kb, "--url", args.url, "--report", args.report]
            if args.retrieval_only:
                sys.argv.append("--retrieval-only")
            evaluate()
        finally:
            client.delete(f"/v1/knowledge-bases/{kb}").raise_for_status()


def wait_for_job(client, job, start):
    while monotonic() - start < 180:
        response = client.get(f"/v1/ingestion-jobs/{job}")
        response.raise_for_status()
        item = response.json()
        if item["status"] == "complete":
            return
        if item["status"] == "failed":
            raise RuntimeError(item["error"])
        sleep(0.5)
    raise TimeoutError("Synthetic ingestion exceeded 180 seconds")


if __name__ == "__main__":
    main()
