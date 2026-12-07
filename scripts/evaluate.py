"""Evaluate an already-indexed synthetic knowledge base through the public API."""

import argparse
import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from time import monotonic

import httpx


def evaluate(client, cases, kb, k, strategy, rerank, retrieval_only):
    calls = []
    for case in cases:
        payload = dict(
            kb_id=kb, question=case["question"], rerank=rerank, top_k=k, strategy=strategy
        )
        start = monotonic()
        response = client.post("/v1/retrieve", json=payload)
        response.raise_for_status()
        retrieved = response.json()
        required = set(case["documents"])
        positions = [i for i, hit in enumerate(retrieved, 1) if hit["filename"] in required]
        found = {retrieved[i - 1]["filename"] for i in positions}
        result = dict(
            recall=len(found) / len(required) if required else None,
            precision=len(positions) / k if required else None,
            reciprocal=1 / positions[0] if positions else 0 if required else None,
        )
        if not retrieval_only:
            response = client.post("/v1/query", json=payload)
            response.raise_for_status()
            answer = response.json()
            text = answer["answer"].casefold()
            result["citation_correctness"] = (
                all(item["filename"] in required for item in answer["citations"])
                if answer["citations"]
                else None
            )
            result["faithfulness_proxy"] = (
                all(fragment.casefold() in text for fragment in case["expected"])
                and not any(fragment.casefold() in text for fragment in case.get("forbidden", []))
                if required
                else None
            )
            result["unsupported_handling"] = answer["unsupported"] if not required else None
        result["latency_ms"] = round((monotonic() - start) * 1000, 2)
        calls.append(result)
    scores = {
        key: mean(valid) if (valid := [row[key] for row in calls if row[key] is not None]) else None
        for key in calls[0]
    }
    ordered = sorted(row["latency_ms"] for row in calls)
    scores["p95_ms"] = ordered[math.ceil(len(ordered) * 0.95) - 1]
    return dict(strategy=strategy, rerank=rerank, cases=len(calls), top_k=k, **scores)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kb_id")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--report", type=Path, default=Path("evaluation-report.json"))
    parser.add_argument("--top-k", type=int, default=5, choices=range(1, 16))
    parser.add_argument("--retrieval-only", action="store_true")
    args = parser.parse_args()
    token = os.environ["RAG_EVAL_TOKEN"]
    cases = json.loads(Path("datasets/questions.json").read_text())
    report = json.loads(args.report.read_text()) if args.report.exists() else {"runs": []}
    with httpx.Client(
        base_url=args.url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=180,
        trust_env=False,
    ) as client:
        capabilities = client.get("/v1/capabilities")
        capabilities.raise_for_status()
        variants = [("semantic", False), ("keyword", False), ("hybrid", False)]
        if capabilities.json()["reranker"]:
            variants.append(("hybrid", True))
        for strategy, rerank in variants:
            run = evaluate(
                client, cases, args.kb_id, args.top_k, strategy, rerank, args.retrieval_only
            )
            run.update(timestamp=datetime.now(UTC).isoformat(), model=capabilities.json()["model"])
            report["runs"].append(run)
            print(json.dumps(run))
    args.report.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
