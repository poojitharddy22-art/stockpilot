"""
stage1_chat.py - four small experiments with the local LLM.
Run from the project root:  python scripts/stage1_chat.py
"""
import sys
from pathlib import Path

# Let this script import from src/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ollama
from rich.console import Console
from rich.panel import Panel

from src import config

console = Console()

# The client is our "phone line" to the Ollama server on your PC
client = ollama.Client(host=config.OLLAMA_HOST)


def ask(messages, temperature=0.2):
    """Send a list of messages to the model and return its text reply."""
    response = client.chat(
        model=config.OLLAMA_MODEL,
        messages=messages,
        options={"temperature": temperature},  # low = focused, predictable
    )
    return response["message"]["content"]


def show(title, text):
    console.print(Panel(text, title=title, border_style="cyan"))


# ---------- Experiment 1: the simplest possible chat ----------
reply = ask([
    {"role": "user", "content": "In one sentence, why do shops run out of stock?"}
])
show("1. Basic question", reply)

# ---------- Experiment 2: a system message changes behaviour ----------
reply = ask([
    {"role": "system",
     "content": "You are StockPilot, a restocking assistant for a small clothing "
                "boutique. Answer in at most two short sentences."},
    {"role": "user", "content": "How should I decide how much to reorder?"},
])
show("2. With a system message", reply)

# ---------- Experiment 3: the model has no access to YOUR data ----------
reply = ask([
    {"role": "system", "content": "You are StockPilot, a restocking assistant."},
    {"role": "user", "content": "How many red cotton t-shirts do we have in stock right now?"},
])
show("3. Asking about data it can't see (watch for made-up numbers!)", reply)

# ---------- Experiment 4: the model has no memory ----------
# Call A: tell it something
ask([{"role": "user", "content": "My shop is called Daisy & Co."}])

# Call B: a brand-new call WITHOUT the history -> it can't know
reply = ask([{"role": "user", "content": "What is my shop called?"}])
show("4a. No history sent", reply)

# Call C: we re-send the whole conversation -> now it "remembers"
history = [
    {"role": "user", "content": "My shop is called Daisy & Co."},
    {"role": "assistant", "content": "Nice to meet you! How can I help Daisy & Co.?"},
    {"role": "user", "content": "What is my shop called?"},
]
reply = ask(history)
show("4b. History re-sent", reply)