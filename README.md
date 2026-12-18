# LLM fallback gateway

A team gets six requests per minute. Its primary model times out. Should the backup still run if the team has spent its last credit? This FastAPI gateway makes that decision before each upstream call and exposes the outcome in a metric.

## Try a failure and recovery

Use Python 3.11+ in a virtual environment.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
uvicorn app:create_app --factory
```

In a second terminal:

```sh
curl -s http://localhost:8000/generate -H 'X-Team-Key: demo-key' \
  -H 'Content-Type: application/json' -d '{"prompt":"Summarize the inventory handoff."}'
curl -s http://localhost:8000/metrics
```

The offline primary simulates an outage. The local backup returns a labeled acknowledgement. Look for one unavailable attempt and one success. Six requests consume the initial token bucket. Tokens replenish continuously. The bundled demo credentials work with the offline route.

## Routing and accounting

The caller selects a team through its API key. The server owns provider order, credentials and model IDs. Timeouts, network failures, rate limits and selected transient server errors advance to the next provider. A permanent error stops the chain. An upstream refusal is terminal. Requests are single-turn and non-streaming.

Each dispatched attempt uses one monthly credit, including a timeout whose billing outcome is unknown. A successful fallback can therefore use two credits. These credits limit attempts rather than predicting a vendor invoice. Local SQLite transactions serialize concurrent admissions. With Redis, atomic Lua scripts maintain the shared bucket and ledger. The UTC month determines the spend key; a crash after charging can conservatively consume a credit.

To use live inference, set `GATEWAY_TEAMS` to JSON mapping a secret key to a team policy, e.g. `{"your-generated-key":{"name":"analytics","rpm":12,"budget":100}}`. Set `PROVIDER_ORDER` to a comma-separated list and configure the matching models:

| Adapter | Environment |
| --- | --- |
| OpenAI | `OPENAI_MODEL`, `OPENAI_API_KEY` |
| Anthropic | `ANTHROPIC_MODEL`, `ANTHROPIC_API_KEY` |
| Ollama | `OLLAMA_MODEL`, optionally `OLLAMA_URL` for a non-default server |

## Inspect the gateway

`docker compose up --build` starts the demo with Redis, Prometheus and a provisioned Grafana dashboard. Send the curl request above and open [Provider attempts](http://localhost:3000/d/gateway-attempts). Prometheus scrapes every five seconds. Both published ports bind to localhost. The counter is process-local and resets on restart. Spans named `provider.attempt` carry the provider name and can be exported by configuring an OpenTelemetry SDK for the process. Metrics and spans omit prompts, keys and generated text.

This is a local portfolio service. Its example rate and monthly budget are intentionally small enough to exercise interactively.
