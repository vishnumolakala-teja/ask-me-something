"""Compare local Ollama models using the same short document prompt."""

import argparse
from statistics import median
from time import monotonic

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+")
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=120, trust_env=False) as client:
        for model in args.models:
            measurements = []
            for _ in range(3):
                start = monotonic()
                response = client.post(
                    "/api/generate",
                    json={
                        "model": model,
                        "stream": False,
                        "keep_alive": "1m",
                        "prompt": "Source [S1]: service restart takes 40 seconds. How long? Cite [S1].",
                        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 64},
                    },
                )
                response.raise_for_status()
                result = response.json()
                measurements.append(monotonic() - start)
                print(model, repr(result["response"]), result.get("eval_count"), "output tokens")
            print(f"{model} median wall time {median(measurements):.2f}s")


if __name__ == "__main__":
    main()
