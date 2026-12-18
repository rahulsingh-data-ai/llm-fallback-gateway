import json
import os
from collections import Counter
from threading import Lock

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from opentelemetry import trace
from pydantic import BaseModel, Field

from limits import Limit, LocalLedger, RedisLedger
from providers import Rejected, Unavailable, complete


class Request(BaseModel):
    prompt: str = Field(min_length=1, max_length=4096)


def build(ledger, teams, route, invoke=complete):
    app = FastAPI(title="LLM fallback gateway")
    counts, lock = Counter(), Lock()
    tracer = trace.get_tracer("fallback-gateway")

    def record(provider, result):
        with lock:
            counts[provider, result] += 1

    @app.post("/generate")
    def generate(body: Request, x_team_key: str = Header(default="")):
        team = teams.get(x_team_key)
        if team is None:
            raise HTTPException(401, "Invalid team key")
        try:
            ledger.take(team["name"], team["rpm"])
            for provider in route:
                ledger.charge(team["name"], team["budget"])
                with tracer.start_as_current_span("provider.attempt") as span:
                    span.set_attribute("gateway.provider", provider)
                    try:
                        answer = invoke(provider, body.prompt)
                    except Unavailable:
                        record(provider, "unavailable")
                        continue
                    except (Rejected, ValueError, KeyError, IndexError, TypeError):
                        record(provider, "rejected")
                        raise HTTPException(502, "Provider rejected the request or returned an invalid response")
                    record(provider, "success")
                    return {"provider": provider, "answer": answer}
        except Limit as error:
            raise HTTPException(429, str(error))
        raise HTTPException(503, "All configured providers unavailable")

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics():
        with lock:
            lines = [f'gateway_attempts_total{{provider="{p}",result="{r}"}} {n}'
                     for (p, r), n in sorted(counts.items())]
        return "# TYPE gateway_attempts_total counter\n" + "\n".join(lines) + "\n"
    return app


def create_app():
    route = os.getenv("PROVIDER_ORDER", "demo-offline,demo-local").split(",")
    allowed = {"openai", "anthropic", "ollama", "demo-offline", "demo-local"}
    if len(route) != len(set(route)) or not set(route) <= allowed:
        raise ValueError("Invalid provider order")
    raw = os.getenv("GATEWAY_TEAMS")
    if raw is None and any(not p.startswith("demo-") for p in route):
        raise ValueError("Set GATEWAY_TEAMS before enabling live providers")
    teams = json.loads(raw) if raw else {"demo-key": {"name": "demo", "rpm": 6, "budget": 100}}
    for key, policy in teams.items():
        if not key or not policy["name"] or any(type(policy[k]) is not int or policy[k] < 1 for k in ("rpm","budget")):
            raise ValueError("Each team key needs a name, a positive rpm and a positive budget")
    url = os.getenv("REDIS_URL")
    ledger = RedisLedger(url) if url else LocalLedger(os.getenv("LEDGER_PATH", "gateway.sqlite"))
    return build(ledger, teams, route)
