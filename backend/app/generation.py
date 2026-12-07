import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from .config import settings
from .metrics import STAGE_TIME, TOKENS
from .schemas import Citation

INSUFFICIENT = "I don’t have enough information in the selected sources to answer."
SYSTEM = (Path(__file__).parent / "prompts" / "answer_v1.txt").read_text()
MARKER = re.compile(r"\[S(\d{1,3})\]", re.IGNORECASE)


@dataclass
class Completion:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class Generator(Protocol):
    def complete(self, messages: list[dict[str, str]], temperature: float) -> Completion: ...


class Ollama:
    def complete(self, messages: list[dict[str, str]], temperature: float) -> Completion:
        conf = settings()
        payload = {
            "model": conf.ollama_model,
            "messages": messages,
            "stream": True,
            "keep_alive": "2m",
            "options": {
                "temperature": temperature,
                "num_predict": conf.max_output_tokens,
                "num_ctx": conf.context_window,
            },
        }
        for attempt in range(2):
            try:
                with (
                    STAGE_TIME.labels("inference").time(),
                    httpx.Client(timeout=conf.ollama_timeout, trust_env=False) as client,
                    client.stream(
                        "POST", f"{conf.ollama_url.rstrip('/')}/api/chat", json=payload
                    ) as response,
                ):
                    response.raise_for_status()
                    parts = []
                    for line in response.iter_lines():
                        if not line:
                            continue
                        item = json.loads(line)
                        if item.get("error"):
                            raise RuntimeError("Inference failed")
                        parts.append(item.get("message", {}).get("content", ""))
                        if item.get("done"):
                            result = Completion(
                                "".join(parts),
                                item.get("prompt_eval_count", 0),
                                item.get("eval_count", 0),
                            )
                            TOKENS.labels("input").inc(result.input_tokens)
                            TOKENS.labels("output").inc(result.output_tokens)
                            return result
                    raise RuntimeError("Inference ended before completion")
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt:
                    raise
        raise RuntimeError("Inference unavailable")


def context(question: str, hits: list[dict]) -> tuple[list[dict[str, str]], list[Citation]]:
    config = settings()
    # Reserve UTF-8 bytes conservatively for prompt text and model formatting.
    remaining = config.context_window - config.max_output_tokens - len(SYSTEM.encode())
    remaining -= len(json.dumps(question, ensure_ascii=False).encode()) + 160
    sources: list[dict[str, str]] = []
    citations = []
    for hit in hits:
        if remaining < 100:
            break
        label = f"S{len(sources) + 1}"
        max_bytes = min(1100, remaining - 55)
        excerpt = hit["body"].encode()[:max_bytes].decode(errors="ignore")
        source = {"source": label, "text": excerpt}
        while excerpt and len(json.dumps(source, ensure_ascii=False).encode()) > remaining:
            excerpt = excerpt[: len(excerpt) // 2]
            source["text"] = excerpt
        if not excerpt:
            break
        sources.append(source)
        remaining -= len(json.dumps(source, ensure_ascii=False).encode()) + 2
        citations.append(Citation(excerpt=excerpt, **hit))
    return [
        {"role": "system", "content": SYSTEM},
        {
            "role": "user",
            "content": json.dumps({"question": question, "sources": sources}, ensure_ascii=False),
        },
    ], citations


def validate_answer(answer: str, citations: list[Citation]) -> tuple[str, list[Citation]]:
    answer = answer.strip()
    markers = [int(match) for match in MARKER.findall(answer)]
    if not answer or not markers or any(not 1 <= index <= len(citations) for index in markers):
        return INSUFFICIENT, []
    used = list(dict.fromkeys(markers))
    relabel = {original: i for i, original in enumerate(used, 1)}
    answer = MARKER.sub(lambda match: f"[S{relabel[int(match[1])]}]", answer)
    return answer, [citations[i - 1] for i in used]


def generate(provider: Generator, question: str, hits: list[dict], temperature: float):
    messages, citations = context(question, hits)
    if not citations:
        return INSUFFICIENT, [], Completion("")
    completion = provider.complete(messages, temperature)
    answer, used = validate_answer(completion.text, citations)
    return answer, used, completion
