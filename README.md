# StockPilot: an AI restocking agent that always asks before it acts

StockPilot helps a small shop owner decide **what to reorder and how much**. It analyzes sales data in SQLite, works out which products will run out before a delivery could arrive, drafts a purchase order for each supplier, and then **waits for a human to approve** before anything is "sent". It runs entirely on your own computer with a local LLM (Ollama), so no API key is needed and no data leaves the machine.

> The shop, products and sales are synthetic demo data. The "send" step is simulated: an approved email is filed in a folder, not emailed.

## Demo

![Run agent tab](docs/screenshots/01-run-agent.png)

| Review and approve | Stock overview |
|---|---|
| ![Review orders](docs/screenshots/02-review-orders.png) | ![Stock overview](docs/screenshots/03-stock-overview.png) |

<!-- Add your demo video or GIF here, for example: ![Demo](docs/demo.gif) -->

## The problem

A boutique owner juggles dozens of products with different supplier delivery times. Order too late and you lose sales; order too much and cash is stuck in stock. Spreadsheets don't warn you that a product with 18 days of stock will still run out because the supplier needs 21 days to deliver.

## Features

- **Stock analysis in SQL and Python:** sales velocity, days of stock left, supplier lead times, rising demand, overstocked and dead stock.
- **One purchase order per supplier.** Code chooses the products and quantities (rounded up to each supplier's minimum order size). The AI never does arithmetic.
- **Human in the loop:** every order waits in a review queue. Orders above a limit (default $3,000) need the owner to type `APPROVE`.
- **Tracks what is already on order.** Approved orders count as incoming stock, so the agent stops re-ordering what is already on the way. Mark orders received when they arrive.
- **AI advice with a safety check:** the model writes a short paragraph of advice, and code rejects it if it mentions a number or product that is not in the data. After two failures a plain template is used.
- **Two modes:** *Fast* (code runs the fixed steps, one model call) and *Agent* (the model decides each step using tool calling, for free-form questions).
- **Audit log:** every tool call, draft, approval and rejection is appended to a JSON-Lines file and never edited.
- **Evaluated against a hidden answer key**, not just eyeballed.

## How it works

```mermaid
flowchart LR
    A["Sales and stock<br/>(SQLite)"] --> B["analyze_stock<br/>(SQL + Python math)"]
    B --> C["draft_order_for_supplier<br/>(one order per supplier)"]
    B --> D["Local LLM (Ollama)<br/>writes short advice"]
    D --> E{"Grounding check:<br/>numbers and names<br/>must come from the data"}
    E -->|pass| F["Summary shown"]
    E -->|fail twice| G["Template advice"]
    C --> H["Pending drafts"]
    H --> I{"Owner decision"}
    I -->|approve| J["Filed as sent,<br/>recorded as on order,<br/>audit log"]
    I -->|reject| K["Filed as rejected,<br/>audit log"]
```

### Design decisions

- **Numbers from code, words from the model.** An early version let the model choose quantities and write the whole report; it invented products and inflated quantities. Now the tools do all the math and the model only writes advice, which is then checked.
- **Tools that are hard to misuse.** The model names only a supplier; code decides what to order. Tool errors come back as data the model can read, not crashes.
- **Least privilege.** The agent can only *propose* orders. Only the human review path can approve one, and the email send is a separate, simulated step.
- **Untrusted model input.** All SQL uses parameterized queries, because tool arguments come from an LLM. A test tries a SQL-injection string.
- **Guardrails:** step limit, repeated-call detector, a verification check that sends the agent back if it stops early, and graceful fallback when the model is unavailable.

## Results

Measured on a CPU-only laptop (Ollama's `llama3.1:8b`; the integrated GPU was not used).

| Check | Result |
|---|---|
| Tools vs. hidden answer key (12 statuses, 12 rising-demand flags, 10 demand estimates) | **34 / 34 passed** |
| Demand estimate vs. true demand | +6% on average (it deliberately leans high: running out costs more than extra stock) |
| Fast mode, 5 runs: orders identical to the reference orders | **5 / 5** |
| Fast mode, 5 runs: AI advice passed the grounding check on the first try | **5 / 5** |
| Time per run, Fast mode | **about 11 to 15 seconds** |
| Time per run, Agent mode (one informal run) | about 2.5 minutes |

Fast mode is roughly 10 times faster because it makes one model call instead of about seven. Full tables: [`docs/evaluation_llama3.1-8b.md`](docs/evaluation_llama3.1-8b.md). Reproduce them with `python scripts/evaluate.py`. Numbers will differ on your machine, and five runs is a small sample.

## Tech stack

Python, Ollama (`llama3.1:8b`, function calling), SQLite, pandas, Streamlit, rich, python-dotenv.

## Setup

Requires Python 3.10+ and [Ollama](https://ollama.com).

```powershell
git clone https://github.com/poojitharddy22-art/stockpilot.git
cd stockpilot
python -m venv .venv
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env              # macOS/Linux: cp .env.example .env
ollama pull llama3.1:8b
python scripts\check_setup.py       # checks Python, packages and Ollama
python scripts\generate_data.py     # builds the demo database (run this first!)
python -m streamlit run app.py
```

Optional settings in `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_MODEL` | `llama3.1:8b` | model to use |
| `OLLAMA_HOST` | `http://localhost:11434` | where Ollama runs |
| `MAX_STEPS` | `15` | step limit for Agent mode |
| `NUM_CTX` | `8192` | context window sent to the model |
| `ORDER_APPROVAL_LIMIT` | `3000` | orders above this need typing `APPROVE` |
| `SHOP_NAME` | `Daisy & Co.` | name used in supplier emails |

## Usage

**Web app** (`python -m streamlit run app.py`): *Run agent*, *Review orders*, *Stock overview* (including orders on the way), *Activity log*.

**Command line:**

```powershell
python scripts\run_agent.py            # Fast mode, then review in the terminal
python scripts\run_agent.py --agent    # Agent mode (the model decides each step)
python scripts\review_orders.py        # review pending drafts
```

## Tests and evaluation

```powershell
python scripts\test_tools.py           # tools, validation errors, SQL-injection attempt
python scripts\test_open_orders.py     # on-order logic (runs on a temporary copy of the data)
python scripts\evaluate.py             # grade the tools and fast mode against the answer key
python scripts\evaluate.py --model llama3.2:3b   # compare another model
```

## Project structure

```
stockpilot/
├── app.py                  # Streamlit web app (display only, no business logic)
├── requirements.txt
├── .env.example
├── src/
│   ├── config.py           # settings from .env
│   ├── tools.py            # SQL + math: analyze_stock, draft orders
│   ├── open_orders.py      # orders approved but not yet received
│   ├── tool_registry.py    # tool menu for the model, safe execution, logging hook
│   ├── agent.py            # Agent mode: think / act / observe loop with guardrails
│   ├── pipeline.py         # Fast mode: code runs the steps, model writes advice
│   ├── outbox.py           # drafts, approval, rejection (human-in-the-loop)
│   ├── review_cli.py       # terminal review screen
│   └── audit.py            # append-only audit log
├── scripts/                # run, review, generate data, tests, evaluation
├── docs/                   # evaluation results and screenshots
├── data/                   # generated SQLite database (git-ignored)
├── outbox/                 # pending / sent / rejected (git-ignored)
└── logs/                   # audit log (git-ignored)
```

## What I learned

- **An LLM is not a calculator.** My first version let the model pick quantities and write the whole report, and it made up a "Grey Hoodie" that was never in my data. Now my code does all the math and the model only writes a short piece of advice.
- **Fixing it with better design worked better than a better prompt.** I stopped asking the model to be careful and changed the setup so it couldn't make that mistake. The code builds the order list, and a checker rejects any advice with a number or product that isn't in the data.
- **Tool calling is simple once you see it.** The model only asks for a tool, and my code runs it. How I designed each tool (for example, the model just picks a supplier and the code decides what to order) mattered more than I expected.
- **The agent should only suggest, never act.** It can draft orders, but only a person can approve one. Orders over $3,000 need you to type APPROVE, and everything goes in an audit log.
- **Speed matters.** Agent mode took about 2.5 minutes on my laptop (no GPU, so it runs on CPU). When code runs the fixed steps and the model is called once, a run takes about 11 to 15 seconds. The agent loop is better for free-form questions, and fast mode is better for a task I do every week.
- **One good-looking run proves nothing.** I made a hidden answer key and scored the system against it: 34 of 34 checks passed, and fast mode gave the same orders 5 out of 5 times. Five runs is still a small sample, so I don't claim it's perfect.
- **Real systems need memory.** After I approved orders, the agent kept suggesting them again, because it didn't know they were already on the way. Adding "on order" tracking fixed that.
- **Small mistakes cost time.** I put files in the wrong folder, got import errors, and my work laptop blocked `streamlit.exe`. I learned to read the error, check where the file really is, and use `python -m streamlit` instead.

## Limitations and roadmap

- Approved orders are not actually emailed. Next: send through SMTP or the Gmail API from the approve step only.
- Demand is a simple moving average. Next: seasonality and trend forecasting.
- The on-order logic does not check whether a delivery arrives before the shelf runs out, and it has no partial deliveries or cancellations.
- Compare supplier prices and lead times, and suggest the best supplier per product.
- Send an alert (Slack or email) when a product becomes urgent.

## License

Add your preferred license here (for example MIT).