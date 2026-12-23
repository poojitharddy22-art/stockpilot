"""
agent.py - the agent loop.

THINK -> ACT -> OBSERVE, repeated until the model stops asking for tools
(or we hit the step limit). When the model says it is done, we VERIFY that
it really did the work before accepting the answer.
"""
import json

import ollama
from rich.console import Console

from src import config
from src.tool_registry import TOOL_MENU, run_tool

console = Console()

SYSTEM_PROMPT = """You are StockPilot, a restocking agent for a small clothing boutique.
You cannot see the shop's data yourself: use your tools and never guess numbers.

When asked to prepare orders, follow this workflow:
1. Call analyze_stock once.
2. Note the supplier_id of every product whose status is "urgent" or "reorder_soon".
   Those suppliers need an order. Products that are "ok", "overstocked" or
   "dead_stock" are never ordered.
3. For EACH supplier that needs an order, call draft_order_for_supplier with just
   the supplier_id. The tool chooses the products and quantities itself.
4. If a tool returns an error, read the message and fix your inputs.
5. Do NOT write the final report until draft_order_for_supplier has returned
   successfully for EVERY supplier that needs an order.
6. Write a SHORT final summary for the shop owner, in plain English:
   (a) 2 to 4 sentences on what needs ordering and why (mention days of stock left);
   (b) one line each for overstocked and dead-stock products that should NOT be
       reordered, with a suggestion (e.g. a discount).
   Do NOT write emails or purchase orders: they are generated automatically
   from the drafts you made.
Use only the supplier names, contact names and totals returned by the tools:
never invent names, prices or quantities.
Never say an order or email has been sent: they are DRAFTS waiting for the owner's approval.
For general questions, answer directly without using tools."""


def _compact(result) -> str:
    """Turn a tool result into compact JSON text (fewer tokens = faster, cheaper)."""
    return json.dumps(result, default=str, separators=(",", ":"))


def run_agent(task: str, max_steps: int = None, client=None, verbose: bool = True) -> dict:
    """
    Run the agent on a task. Returns a dict:
      answer  - the final text from the model
      drafts  - the purchase orders it successfully drafted (one per supplier)
      steps   - how many model calls it used
      stopped - "finished", "incomplete" or "max_steps"
    """
    max_steps = max_steps or config.MAX_STEPS
    client = client or ollama.Client(host=config.OLLAMA_HOST)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    drafts = {}        # supplier_id -> latest successful draft (avoids duplicates)
    call_counts = {}   # for spotting the agent repeating itself
    needed = set()     # suppliers that analyze_stock says need an order
    analyzed = False   # has the agent looked at the stock yet?
    nudges = 0         # how many times we have sent the agent back to work

    for step in range(1, max_steps + 1):
        if verbose:
            console.rule(f"[bold]Step {step} - THINK")

        # THINK: the model looks at everything so far and decides what to do
        response = client.chat(
            model=config.OLLAMA_MODEL,
            messages=messages,
            tools=TOOL_MENU,
            options={"temperature": 0.2, "num_ctx": config.NUM_CTX},
            keep_alive="30m",   # <-- new: keep the model in memory for 30 minutes
        )
    
        msg = response.message
        messages.append(msg)

        # No tool requested = the model thinks it is done
        if not msg.tool_calls:
            answer = msg.content or "(The model returned an empty answer.)"

            # VERIFY, don't trust: did it really do the work it claims?
            missing = sorted(needed - set(drafts))
            if not analyzed and "order" in task.lower():
                problem = ("You have not looked at the stock yet. Call analyze_stock first, "
                           "then draft the orders.")
            elif missing:
                        problem = ("You are not finished. You have not yet called draft_order_for_supplier "
                           f"for supplier(s): {', '.join(missing)}. Call it once for each of "
                           "them now (just the supplier_id). "
                           "Do not write the final report until all orders are drafted.")
            else:
                problem = None

            if problem and nudges < 2:
                nudges += 1
                if verbose:
                    console.print(f"[yellow]CHECK FAILED - sending the agent back to work:[/yellow] {problem}")
                messages.append({"role": "user", "content": problem})
                continue
            if problem:  # nudges used up: be honest instead of pretending
                answer = f"WARNING: INCOMPLETE. {problem}\n\n(Unverified draft from the model:)\n{answer}"
                return {"answer": answer, "drafts": list(drafts.values()),
                        "steps": step, "stopped": "incomplete"}

            return {"answer": answer, "drafts": list(drafts.values()),
                    "steps": step, "stopped": "finished"}

        # ACT + OBSERVE: run each requested tool and report the result back
        for call in msg.tool_calls:
            name = call.function.name
            args = call.function.arguments or {}
            if verbose:
                console.print(f"[cyan]ACT:[/cyan] {name}({json.dumps(args, default=str)[:150]})")

            # Guardrail: stop endless loops of the identical call
            key = (name, json.dumps(args, sort_keys=True, default=str))
            call_counts[key] = call_counts.get(key, 0) + 1
            if call_counts[key] > 2:
                result = {"error": "You already made this exact call twice. Use the "
                                   "earlier result and move on to the next step."}
            else:
                result = run_tool(name, args)

            if name == "analyze_stock" and isinstance(result, list):
                analyzed = True
                needed = {r["supplier_id"] for r in result
                          if r["status"] in ("urgent", "reorder_soon")}

            if name == "draft_order_for_supplier" and isinstance(result, dict) and "error" not in result:
                drafts[result["supplier_id"]] = result

            if verbose:
                color = "red" if isinstance(result, dict) and "error" in result else "green"
                console.print(f"[{color}]OBSERVE:[/{color}] {_compact(result)[:150]}...")

            messages.append({"role": "tool", "tool_name": name, "content": _compact(result)})

    # Ran out of steps: stop safely instead of looping forever
    return {"answer": f"Stopped after {max_steps} steps without finishing.",
            "drafts": list(drafts.values()), "steps": max_steps, "stopped": "max_steps"}