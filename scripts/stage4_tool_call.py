"""
stage4_tool_call.py - the model asks for a tool, we run it, the model answers.
Run from the project root:  python scripts/stage4_tool_call.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ollama
from rich.console import Console
from rich.panel import Panel

from src import config
from src.tool_registry import TOOL_MENU, run_tool

console = Console()
client = ollama.Client(host=config.OLLAMA_HOST)

SYSTEM_PROMPT = (
    "You are StockPilot, a restocking assistant for a small clothing boutique. "
    "You can NOT see the shop's stock or supplier data yourself, so for any "
    "question about THIS shop's products, stock, sales or suppliers, use a tool "
    "and never guess numbers. For general questions (definitions, explanations, "
    "advice) answer directly WITHOUT using a tool. Be concise."
)

def run_one_question(question: str):
    console.rule(f"[bold]Question: {question}")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    # ---- ROUND TRIP 1: give the model the question AND the tool menu ----
    response = client.chat(
        model=config.OLLAMA_MODEL,
        messages=messages,
        tools=TOOL_MENU,                    # <- the menu
        options={"temperature": 0.2},
    )
    reply = response.message
    messages.append(reply)                  # keep it in the conversation history

    # Did the model answer directly, or ask for a tool?
    if not reply.tool_calls:
        console.print("[yellow]The model did NOT use a tool. It answered from its own head:[/yellow]")
        console.print(Panel(reply.content, title="Answer (unverified!)"))
        return

    # ---- OUR CODE runs each requested tool ----
    for call in reply.tool_calls:
        name = call.function.name
        args = call.function.arguments      # a dict, e.g. {"supplier_id": "S1"}
        console.print(f"[cyan]MODEL ASKED FOR:[/cyan] {name}({args})")

        result = run_tool(name, args)       # <- the real Python runs here (safely)

        preview = json.dumps(result, default=str)
        console.print(f"[green]TOOL RETURNED:[/green] {preview[:160]}...")

        # Hand the result back, labelled as coming from a tool
        messages.append({
            "role": "tool",
            "tool_name": name,
            "content": json.dumps(result, default=str),
        })

    # ---- ROUND TRIP 2: the model reads the results and writes the answer ----
    final = client.chat(
        model=config.OLLAMA_MODEL,
        messages=messages,
        tools=TOOL_MENU,
        options={"temperature": 0.2},
    )
    console.print(Panel(final.message.content, title="Final answer", border_style="cyan"))


# Experiment 1: a tool with NO inputs. Same question that made it hallucinate in Stage 1.
run_one_question("How many red cotton t-shirts do we have in stock, and when will they run out?")

# Experiment 2: a tool WITH an input
run_one_question("Who is supplier S1 and how long does their delivery take?")

# Experiment 3: a question that needs NO tool
run_one_question("What does 'lead time' mean?")