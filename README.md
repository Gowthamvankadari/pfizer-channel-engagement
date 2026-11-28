# Channel desk pilot

Claims desk and supply planning, built as two LangGraph workflows over one set of data and rules.
Fictional teaching case. Pfizer Limited is not involved.

```
app.py              FastAPI routes only
config.py           every policy number, with the page it comes from
agent/data.py       loads the CSVs in data/ once, cleans the codes
agent/rules.py      business rules in plain Python (tested)
agent/match.py      product name to SKU, never guessed
agent/extract.py    read the claim email (model, or a plain reader when no key is set)
agent/tools.py      lookups over data/
agent/graph.py      claims graph
agent/planner.py    supply planning graph
agent/llm.py        the only file that knows the model provider (OpenRouter)
data/               the seven CSVs from the data pack (see data/README.md)
public/             claims screen (index.html) and planner screen (planner.html)
tests/              pytest, no API key needed
checks/             16 sample emails with expected outcomes
Architecture/       architecture note and diagram
discovery/          discovery note and the notebook that backs its numbers
```

## Run it on your laptop

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # put your OpenRouter key in .env (optional: it runs without one)
pytest -q
python checks/run_checks.py
uvicorn app:app --reload
```

Open http://127.0.0.1:8000. Pick a sample email and press Run. The planner is at /planner.html.

## With and without a model key

- **No key:** a plain rule-based reader extracts the claim fields and the reply is a template. Everything else is the same. This is what the tests and the check set use.
- **With a key:** the model reads the email into a fixed schema and drafts the reply. Code still decides the outcome. The model path has been tested only with a fake model so far.

## What it does not do

- It reads pasted or sample emails, not a live mailbox.
- It cannot see the signed claim form, the sealed cartons or the LR copy (CO-POL-014 s5.3). The reviewer confirms them.
- Reviewer and planner decisions are kept in the browser tab only (Vercel keeps no data between requests).
- Demand in the planner is order based: there is no data on stockist sales.
- Cover thresholds for "short" (under 1 month) and "long" (over 3 months) are pilot settings in `config.py`, not policy.

## Deploy

Push to a private GitHub repo, import it in Vercel, add `OPENROUTER_API_KEY` as an environment variable, deploy.
