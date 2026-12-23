"""
tool_registry.py - the "menu" the model reads, plus the lookup that connects
each menu item to the real Python function.

Two halves that must always agree:
  TOOL_MENU  -> descriptions the MODEL reads (names, what they do, inputs)
  AVAILABLE  -> the actual FUNCTIONS our code runs
"""
import inspect

from src import tools
from src.audit import log_event

# Functions that want to be told about every tool call (the web UI uses this)
LISTENERS = []

# What the model sees. It never sees our Python code, only this description.
TOOL_MENU = [
    {
        "type": "function",
        "function": {
            "name": "analyze_stock",
            "description": (
                "Analyze ALL products at once. Returns, for each product: stock on hand, "
                "average daily sales, days of stock left, supplier lead time, a status "
                "(urgent, reorder_soon, ok, overstocked, dead_stock) and a suggested "
                "order quantity. Use this for any question about stock levels, "
                "what is running out, or what to reorder."
            ),
            # This tool needs no inputs, so the "properties" box is empty.
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_supplier",
            "description": (
                "Look up one supplier by its id (like 'S1'). Returns the supplier's "
                "name, contact person, email and delivery lead time in days."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "supplier_id": {
                        "type": "string",
                        "description": "The supplier id, for example 'S1'",
                    }
                },
                "required": ["supplier_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_inventory",
            "description": (
                "List every product with its current stock on hand, cost, supplier id "
                "and minimum order quantity. Use only when you need raw inventory "
                "details; analyze_stock is better for restocking decisions."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_order_for_supplier",
            "description": (
                "Draft the purchase order for ONE supplier. You only give the supplier id: "
                "the tool itself picks the products that need reordering and the quantities, "
                "and calculates the totals. Only prepares a draft, nothing is sent. "
                "Call it once for each supplier that has products to reorder."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "supplier_id": {
                        "type": "string",
                        "description": "The supplier id, for example 'S1'",
                    }
                },
                "required": ["supplier_id"],
            },
        },
    },
]

# Name the model uses  ->  the real function our code runs
AVAILABLE = {
    "analyze_stock": tools.analyze_stock,
    "get_supplier": tools.get_supplier,
    "get_inventory": tools.get_inventory,
    "draft_order_for_supplier": tools.draft_order_for_supplier,
}


def _execute_tool(name: str, args: dict):
    """
    Safely run a tool the model asked for. Never crashes: if something is
    wrong, it returns {"error": ...} so the model can read it and try again.
    """
    function = AVAILABLE.get(name)
    if function is None:
        return {"error": f"Unknown tool '{name}'. Available tools: {list(AVAILABLE)}"}

    # Small models sometimes invent extra inputs (e.g. "filter"). Drop any
    # input the function doesn't actually accept.
    accepted = inspect.signature(function).parameters
    clean_args = {k: v for k, v in (args or {}).items() if k in accepted}

    try:
        return function(**clean_args)
    except TypeError as e:  # e.g. a required input is missing
        return {"error": f"Bad inputs for {name}: {e}. Check the tool description and try again."}
    except Exception as e:  # any other bug: report it, don't crash the agent
        return {"error": f"{name} failed: {type(e).__name__}: {e}"}



def run_tool(name: str, args: dict):
    """Run a tool (safely) and record what happened in the action log."""
    result = _execute_tool(name, args)
    failed = isinstance(result, dict) and "error" in result
    log_event("tool_call", tool=name, args=args, ok=not failed,
              error=result["error"] if failed else None)
    for listener in LISTENERS:
        listener(name, args, result)
    return result