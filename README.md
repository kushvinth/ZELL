<p align="center">
  <img src="./assets/banner.jpeg" alt="ZELL" width="600">
</p>

<p align="center">
  <strong>Run a society twice. Change one thing.</strong>
</p>

<p align="center">
  <a href="https://github.com/kushvinth/zell/actions/workflows/backend.yml?query=branch%3Amain"><img src="https://img.shields.io/github/actions/workflow/status/kushvinth/zell/backend.yml?branch=main&style=for-the-badge&label=tests" alt="Tests"></a>
  <a href="https://github.com/kushvinth/zell/releases"><img src="https://img.shields.io/github/v/release/kushvinth/zell?include_prereleases&style=for-the-badge" alt="GitHub release"></a>
  <a href="https://github.com/kushvinth/zell/blob/main/LICENSE"><img src="https://img.shields.io/github/license/kushvinth/zell?style=for-the-badge" alt="MIT License"></a>
  <a href="https://github.com/kushvinth/zell/issues"><img src="https://img.shields.io/github/issues/kushvinth/zell?style=for-the-badge" alt="Open issues"></a>
</p>

ZELL fills a map with simulated people, tells them what happened, and records what each of them thinks, does and says.
Then it lets you go back to any week, change one thing, and run it again next to a copy where nothing changed. You see
what your change did, person by person, and whether the difference is bigger than chance.

It runs on your own computer, with your own model.

[Quick start](#quick-start) · [How it works](docs/METHOD.md) · [Self-hosting](docs/SELF_HOSTING.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/timelines-dark.png">
  <img src="./assets/timelines-light.png" alt="Two timelines of the same people compared: the change, a verdict, and the difference in each measure with its interval">
</picture>

## Why run it twice

Ask a language model the same question twice and you can get two answers. So one run tells you a story, but not whether
your idea changed anything. ZELL turns every “what if” into a small experiment:

1. **Branch.** Pick any week of a run. Add an event, take one away, tell different people first, or change the weather,
   the news or the model.
2. **Control.** The same people continue from the same moment without your change.
3. **Drift.** The unchanged timeline runs again with different luck, to show how far results move on their own.
4. **Verdict.** A difference only counts as clear when it is larger than its own margin of error and larger than that
   drift. Otherwise ZELL says it could be chance.

The [method](docs/METHOD.md) fits on a few pages, formulas included.

## What you can do with it

| | |
| --- | --- |
| **Watch both timelines on one map** | Who decides differently because of your change, and where they would have gone without it. The globe needs no internet |
| **Put one person in two worlds** | Read the same person side by side, with your change and without it |
| **Try several ideas at once** | Branch the same week up to six ways in one go, or tell 10%, 30% and everyone the same thing. Compare the options side by side or with each other |
| **Repeat it with other people** | Draw a new group with the same mix of countries, ages and occupations. Each group gets a verdict, then everyone together |
| **Follow a message** | Tell only nurses, or half of Spain. See who hears it from whom, and how the words change on the way |
| **Ask anyone, at any moment** | Interview a person as they were in week 2. Poll everyone in both timelines, and see who chose differently and why |
| **Ask why** | Put a question to the records. ZELL gives the verdict, names who decided differently, and sets them beside themselves without your change. Your model underlines the words that answer the question. It can't add any |
| **Export a report** | PDF, LaTeX, HTML or Markdown with numbered figures, intervals and checks. CSV and JSON Lines for your own analysis |
| **Hand over a study** | One `.zell` file holds everything. Whoever opens it can continue it, branch it and interview the same people |
| **Catch a bad run** | ZELL says so when people act alike, repeat themselves or stop answering |
| **Choose who takes part** | Draw people from real country and province sizes, describe a group in a sentence, or import your own panel |

A few more things are hidden around the place. Those you'll have to find.

<table>
  <tr>
    <td width="50%"><img src="./assets/map.png" alt="The map: portraits around the Mediterranean, coloured by how each person's decisions differ between timelines"></td>
    <td width="50%"><img src="./assets/worlds.png" alt="Two worlds: one person's answers with and without the change, week by week"></td>
  </tr>
  <tr>
    <td><img src="./assets/workbench.png" alt="The workbench: a poll put to the same people in both timelines"></td>
    <td><img src="./assets/report.png" alt="The first pages of an exported PDF report"></td>
  </tr>
</table>

Everything in these pictures comes from the sample study, recorded with `qwen2.5:3b-instruct` on a laptop. Open it from the
welcome screen. It doesn't need a model.

## Quick start

With [Docker](https://docs.docker.com/get-docker/):

```bash
git clone https://github.com/kushvinth/zell
cd zell
docker compose up --build
```

Open <http://localhost:3000>. ZELL looks for [Ollama](https://ollama.com) on the same computer. Settings can download a model
for you, or start one in Docker as well:

```bash
LLM_BASE_URL=http://ollama:11434 docker compose --profile ollama up --build
```

Without Docker, with Python 3.12, [uv](https://docs.astral.sh/uv/) and Node 22:

```bash
cd backend && uv sync && uv run uvicorn main:app --port 8000
```

```bash
cd frontend && npm ci && npm run dev
```

Open <http://localhost:5173>.

LM Studio, vLLM, llama.cpp and hosted services work too, through any OpenAI-compatible address. The
[self-hosting guide](docs/SELF_HOSTING.md) has every setting, the API and what to do when something is wrong.

## What it can't tell you

A study shows how one language model plays these people. It is not a survey and not a forecast. Use it to find questions,
explanations and weak spots in a plan, then test those with real people.

ZELL has no accounts, so anyone who can open it can change everything in it. Put it behind a login
[before others can reach it](docs/SELF_HOSTING.md#before-others-can-reach-it).

## Where the ideas come from

Others have built parts of this. [Inject, Fork, Compare](https://arxiv.org/abs/2509.13712) named the three moves, and
[WhatIf](https://arxiv.org/abs/2604.17615) lets policymakers steer and compare simulations. [MiroFish](https://github.com/666ghj/MiroFish)
goes from a document to a simulation to a report, and [AnyLogic](https://anylogic.help/anylogic/experiments/parameter-variation.html)
has long repeated runs to tell a result from noise. ZELL puts these in one place, on your own computer, with an unchanged
control behind every comparison.

Maps and populations come from Natural Earth, GeoNames, the World Bank and the Countries States Cities Database.
[Sources and licenses](backend/app/data/SOURCES.md)

## Working on ZELL

The server is Python with FastAPI and SQLite, the interface React with MapLibre.
[CONTRIBUTING.md](CONTRIBUTING.md) has the setup and the checks to run. Pull requests are welcome, AI-assisted ones included.

[Code of conduct](CODE_OF_CONDUCT.md) · [Support](SUPPORT.md) · [Funding](.github/FUNDING.yml) · [MIT License](LICENSE)

[![Star history](https://api.star-history.com/svg?repos=kushvinth/zell&type=date&legend=top-left)](https://www.star-history.com/#kushvinth/zell&type=date&legend=top-left)
