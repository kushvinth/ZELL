# Self-hosting ZELL

ZELL is two parts: a Python server that keeps everything in one SQLite file, and a web interface. The
model runs wherever you like, on the same computer or behind an OpenAI-compatible address.

## Start it with Docker

```bash
git clone https://github.com/kushvinth/zell
cd zell
docker compose up --build
```

Open <http://localhost:3000>. The sample study opens without a model. To run your own studies, give ZELL
one of these:

| Your model | What to set |
| --- | --- |
| Ollama on the same computer | Nothing. On Linux, Ollama has to listen beyond itself: start it with `OLLAMA_HOST=0.0.0.0` and keep port 11434 closed to other machines |
| Ollama in Docker too | `LLM_BASE_URL=http://ollama:11434 docker compose --profile ollama up --build` |
| LM Studio, vLLM, llama.cpp or a hosted service | `LLM_PROVIDER=openai`, `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` if it needs one |

You can switch models, or download one through Ollama, in ZELL's settings.

## Start it without Docker

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and Node 22.

```bash
cd backend
uv sync
uv run uvicorn main:app --port 8000
```

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. The development server passes `/api` on to port 8000. If the ZELL server is
somewhere else, start it with `ZELL_API=http://other-machine:8000 npm run dev`.

For a permanent setup, run `npm run build` and serve `frontend/dist` with any web server that also passes
`/api` and `/health` to the ZELL server. [`frontend/nginx.conf`](../frontend/nginx.conf) shows how.

## Settings

Set these in the environment or in an `.env` file, next to `docker-compose.yml` with Docker and in `backend/`
without it. All of them are optional.

| Setting | Default | What it does |
| --- | --- | --- |
| `LLM_PROVIDER` | `ollama` | `ollama`, or `openai` for any OpenAI-compatible server |
| `LLM_BASE_URL` | `http://localhost:11434` | Where the model server is |
| `LLM_MODEL` | `qwen2.5:1.5b-instruct` | The model to start with. Settings can change it later |
| `LLM_API_KEY` | none | Sent to the model server. The interface never sees it |
| `LLM_MAX_CONCURRENT` | 4 | Questions asked at once. Match it to what your model server handles |
| `LLM_MAX_TOKENS` | 700 | The longest answer |
| `LLM_TEMPERATURE` | 0.8 | How much answers vary |
| `LLM_TOP_P` | 0.95 | How many unlikely words are considered |
| `LLM_CONTEXT` | 4096 | Context length asked of Ollama |
| `LLM_TIMEOUT` | 1080 | Seconds to wait for one answer |
| `ZELL_DB_PATH` | `agents.db` | The database file |
| `ZELL_AGENTS_DATA_DIR` | `agents_data` | Persona folders from older releases, read once at start |
| `ZELL_OCCUPATIONS` | built in | Your own [occupations file](../backend/app/data/SOURCES.md) |
| `ZELL_MAX_POPULATION` | 10000 | The most people a population can hold |
| `ZELL_MAX_CYCLES` | 100 | The most cycles a run can have |
| `CORS_ORIGINS` | none | Other addresses that may use the server, separated by commas. Any port on this computer is always allowed |
| `FRONTEND_PORT`, `BACKEND_PORT` | 3000, 8000 | Docker only |
| `VITE_API_BASE` | same address | Build time only. The server's address, when the interface lives somewhere else |

## How long a study takes

One question per person per cycle, for every timeline. A run of 24 people over 4 weeks is 96 questions. A
branch after week 2 adds 48, and each unchanged rerun another 48.

ZELL shows an estimate once it has timed a few answers. On a 2013 laptop with two cores and no graphics card,
`qwen2.5:3b-instruct` gave about one answer every two minutes. Start with 12 people and 2 or 3 cycles, look at the
checks on the Dashboard, then decide whether to scale up.

## Before others can reach it

ZELL has no accounts. Anyone who can open it can read, change and delete every study, and spend your model's
time.

- Put it behind a reverse proxy with TLS and a login, such as Caddy, Traefik or nginx.
- Only the interface needs to be reachable. Remove the backend's `ports` from `docker-compose.yml` if nothing
  else uses the API directly.
- Keep the model server off the public internet.

ZELL sends nothing anywhere except to your model server. The one exception is the optional Streets map, which
loads its tiles from CARTO when someone turns it on. The default map is drawn from a file that ships with ZELL.

## Backups and upgrades

Everything is in the database file. Copy it while ZELL is stopped, or while it runs with:

```bash
sqlite3 backend/agents.db ".backup zell-backup.db"
```

To keep or move one study, export it as a `.zell` file and open that file in any ZELL.

An upgrade adds what it needs to the database when it starts. Runs from releases before branching can still be
read and exported, but not branched, continued or interviewed, because they have no saved states.

Run one server process per database. The queue of runs lives inside it, so more workers would run things twice.
After a crash or a restart, unfinished runs are marked as interrupted and **Resume** carries on from the last
finished cycle.

## Using the API

The server documents every endpoint at <http://localhost:8000/docs>. A whole study from the command line:

```bash
api=http://localhost:8000/api

# Is the model ready?
curl $api/llm/health

# Twelve people from two countries. The same seed always gives the same people.
curl $api/population -H "Content-Type: application/json" \
  -d '{"count": 12, "countries": ["Portugal", "Spain"], "seed": 12, "write_personas": false}'

# Three weeks, starting with one event
curl $api/runs -H "Content-Type: application/json" \
  -d '{"event": "From Monday, petrol is rationed to 15 litres a week.", "cycles": 3, "year": 2026, "seed": 7}'

# How far it is
curl $api/runs/status

# Branch after week 1, with one change. Use the run_id from above.
curl $api/runs/RUN_ID/fork -H "Content-Type: application/json" \
  -d '{"cycle": 1, "schedule": [{"cycle": 2, "event": "Buses and trains become free."}]}'

# What the change did, then the report. Use the first of the run_ids from above.
curl $api/runs/BRANCH_ID/compare
curl "$api/runs/BRANCH_ID/export?format=tex" -o report.tex
```

`format` can be `pdf`, `tex`, `html`, `md`, `csv`, `jsonl` or `zell`.

## When something is wrong

| You see | Try |
| --- | --- |
| “Can't reach the model server” | Check the address in Settings. In Docker, `localhost` means the container, so use `host.docker.internal` |
| “isn't a model server”, “Unexpected endpoint” | Something else answers at that address. Check `LLM_BASE_URL`, and set `LLM_PROVIDER=openai` if it isn't Ollama |
| “isn't available on the model server” | Download the model in Settings or with `ollama pull` |
| “Only 5 of 12 agents gave a usable answer” | The model is too small for structured answers, or `LLM_MAX_TOKENS` is too low |
| “The ZELL server isn't answering (502)” | The backend is starting or has stopped. `docker compose logs backend` says why |
| Everyone answers alike | Write personas for the people, raise the temperature or use a larger model |

`/health` answers when the server is up, and `/api/llm/health` when the model is.
