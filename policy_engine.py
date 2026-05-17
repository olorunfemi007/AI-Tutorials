from fastapi import FastAPI
from pydantic import BaseModel
import re
import requests

app = FastAPI()

LITELLM_URL = "http://localhost:4000/v1/chat/completions"


class ChatRequest(BaseModel):
    user_id: str
    team_id: str
    message: str


def contains_secret(text: str) -> bool:
    secret_patterns = [
        r"AKIA[0-9A-Z]{16}",                     # AWS access key
        r"(?i)aws_secret_access_key",
        r"(?i)api[_-]?key\s*[:=]",
        r"(?i)password\s*[:=]",
        r"(?i)private[_-]?key",
        r"-----BEGIN PRIVATE KEY-----",
        r"sk-[A-Za-z0-9]{20,}"                  # API-key style pattern
    ]

    return any(re.search(pattern, text) for pattern in secret_patterns)


def contains_pii(text: str) -> bool:
    pii_patterns = [
        r"\b\d{3}-\d{2}-\d{4}\b",               # SSN style
        r"\b\d{16}\b",                          # simple card-like number
        r"\b[\w\.-]+@[\w\.-]+\.\w+\b",         # email
        r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b"   # phone
    ]

    return any(re.search(pattern, text) for pattern in pii_patterns)


def classify_task(text: str) -> str:
    lowered = text.lower()

    if any(word in lowered for word in ["terraform", "python", "debug", "code", "script", "function"]):
        return "code_generation"

    if any(word in lowered for word in ["architecture", "design", "strategy", "analyze", "tradeoff"]):
        return "complex_reasoning"

    if any(word in lowered for word in ["summarize", "extract", "classify", "rewrite"]):
        return "document_task"

    return "general"


def estimate_complexity(text: str) -> str:
    word_count = len(text.split())

    if word_count < 50:
        return "simple"

    if word_count < 300:
        return "medium"

    return "complex"


def make_policy_decision(req: ChatRequest) -> dict:
    secret_found = contains_secret(req.message)
    pii_found = contains_pii(req.message)
    task_type = classify_task(req.message)
    complexity = estimate_complexity(req.message)

    if secret_found:
        return {
            "allowed": True,
            "route": "local-llama",
            "reason": "Secret detected. Cloud routing blocked.",
            "allow_cloud": False,
            "fallback_models": [],
            "risk_level": "critical",
            "task_type": task_type,
            "complexity": complexity
        }

    if pii_found:
        return {
            "allowed": True,
            "route": "local-llama",
            "reason": "PII detected. Routed to local model.",
            "allow_cloud": False,
            "fallback_models": [],
            "risk_level": "high",
            "task_type": task_type,
            "complexity": complexity
        }

    if task_type == "code_generation":
        return {
            "allowed": True,
            "route": "claude-sonnet",
            "reason": "Coding task routed to stronger coding model.",
            "allow_cloud": True,
            "fallback_models": ["gpt-4o"],
            "risk_level": "medium",
            "task_type": task_type,
            "complexity": complexity
        }

    if task_type == "complex_reasoning":
        return {
            "allowed": True,
            "route": "claude-sonnet",
            "reason": "Complex reasoning routed to premium model.",
            "allow_cloud": True,
            "fallback_models": ["gpt-4o"],
            "risk_level": "medium",
            "task_type": task_type,
            "complexity": complexity
        }

    if complexity == "simple":
        return {
            "allowed": True,
            "route": "local-llama",
            "reason": "Simple task routed to local model.",
            "allow_cloud": False,
            "fallback_models": ["gpt-4o-mini"],
            "risk_level": "low",
            "task_type": task_type,
            "complexity": complexity
        }

    return {
        "allowed": True,
        "route": "gpt-4o-mini",
        "reason": "Default low-cost cloud route.",
        "allow_cloud": True,
        "fallback_models": ["gpt-4o"],
        "risk_level": "low",
        "task_type": task_type,
        "complexity": complexity
    }


@app.post("/chat")
def chat(req: ChatRequest):
    decision = make_policy_decision(req)

    if not decision["allowed"]:
        return {
            "error": "Request blocked by policy",
            "decision": decision
        }

    payload = {
        "model": decision["route"],
        "messages": [
            {
                "role": "user",
                "content": req.message
            }
        ]
    }

    response = requests.post(
        LITELLM_URL,
        json=payload,
        timeout=60
    )

    return {
        "decision": decision,
        "response": response.json()
    }