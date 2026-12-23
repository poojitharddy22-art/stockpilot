"""
app.py - the StockPilot web app.   Run:  python -m streamlit run app.py

Four tabs: run the agent, review/approve its drafts, see the stock analysis,
and read the activity log. It reuses the same code as the command-line scripts.
"""
import json
import time

import pandas as pd
import streamlit as st

from src import config, open_orders, outbox, tool_registry, tools
from src.agent import run_agent
from src.pipeline import run_pipeline
from src.audit import LOG_FILE, log_event

st.set_page_config(page_title="StockPilot", layout="wide")

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("StockPilot")
    st.caption("An AI restocking agent that always asks before it acts.")
    st.write(f"**Shop:** {config.SHOP_NAME}")
    st.write(f"**Model:** {config.OLLAMA_MODEL} (runs locally)")
    st.write(f"**Approval limit:** ${config.ORDER_APPROVAL_LIMIT:,.0f}")
    st.write(f"**Max agent steps:** {config.MAX_STEPS}")

if not config.DB_PATH.exists():
    st.error("No database found. In a terminal, run: python scripts/generate_data.py")
    st.stop()

# A message that should survive the page refresh after a button click
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

pending = outbox.list_pending()
tab_run, tab_review, tab_stock, tab_log = st.tabs(
    ["Run agent", f"Review orders ({len(pending)})", "Stock overview", "Activity log"]
)

# ------------------------------------------------------------------ tab 1: run
with tab_run:
    st.subheader("Ask the agent to work")
    st.write("The agent analyzes stock, drafts purchase orders and saves them for your review. "
             "**Nothing is sent until you approve it.**")
    mode = st.radio("Mode",
                    ["Fast: code runs the steps, the AI writes the advice",
                     "Agent: the AI decides every step (slower, can answer free-form tasks)"],
                    horizontal=True)
    fast = mode.startswith("Fast")
    task = st.text_input("Task", value="Check our stock and prepare this week's orders.",
                         disabled=fast, help="Free-form tasks need Agent mode.")

    if st.button("Run agent", type="primary"):
        log_event("run_started", task=task, model=config.OLLAMA_MODEL, source="web_app")

        with st.status("Agent is working... (a local model can take a few minutes)", expanded=True) as status:
            # Show each tool call live as the agent makes it
            def on_tool_call(name, args, result):
                failed = isinstance(result, dict) and "error" in result
                mark = ":red[ERROR]" if failed else ":green[OK]"
                st.write(f"{mark} `{name}({json.dumps(args)})`")

            tool_registry.LISTENERS.append(on_tool_call)
            try:
                t0 = time.perf_counter()
                result = (run_pipeline if fast else run_agent)(task, verbose=False)
                result["seconds"] = round(time.perf_counter() - t0, 1)
            except Exception as e:  # e.g. Ollama is not running
                status.update(label="The agent could not run", state="error")
                st.error(f"{type(e).__name__}: {e}")
                st.info("Is the Ollama app running? Check with: ollama list")
                st.stop()
            finally:
                tool_registry.LISTENERS.remove(on_tool_call)

            log_event("run_finished", stopped=result["stopped"], steps=result["steps"],
                      seconds=result["seconds"], mode="fast" if fast else "agent",
                      suppliers_drafted=[d["supplier_id"] for d in result["drafts"]])
            outbox.save_drafts(result["drafts"])  # the agent only PROPOSES
            ok = result["stopped"] == "finished"
            status.update(label=f"Done in {result['seconds']:.0f} seconds" if ok else "Finished with a warning",
                          state="complete" if ok else "error", expanded=False)
        st.session_state["last_result"] = result
        st.rerun()

    result = st.session_state.get("last_result")
    if result:
        if result["stopped"] != "finished":
            st.warning(f"The agent stopped early ({result['stopped']}). Check the drafts carefully.")
        st.markdown("#### Summary")
        st.write(result["answer"].replace("$", "\\$"))  # "$" would otherwise start a math formula
        if result.get("timings"):
            st.caption("Time: " + " | ".join(f"{k} {v}s" for k, v in result["timings"].items())
                       + f" | total {result['seconds']}s")
        if result["drafts"]:
            st.markdown("#### Orders it drafted (calculated by our tools)")
            rows = [{"Supplier": d["supplier_name"],
                     "Items": ", ".join(f'{l["quantity"]} x {l["sku"]}' for l in d["lines"]),
                     "Order total": f'${d["order_total"]:,.2f}'} for d in result["drafts"]]
            st.dataframe(pd.DataFrame(rows), hide_index=True)
            st.info("Go to the **Review orders** tab to approve or reject them.")

# ------------------------------------------------------------------ tab 2: review
with tab_review:
    st.subheader("Orders waiting for your decision")
    if not pending:
        st.info("No drafts waiting. Run the agent first.")

    for record in pending:
        order = record["order"]
        sid = order["supplier_id"]
        with st.container(border=True):
            left, right = st.columns([3, 1])
            left.markdown(f"### {order['supplier_name']}")
            right.metric("Order total", f"${order['order_total']:,.2f}")

            lines = pd.DataFrame(order["lines"])[
                ["sku", "product_name", "quantity", "unit_cost", "line_total", "status", "days_of_stock_left"]]
            st.dataframe(lines, hide_index=True)
            with st.expander("Email that will be sent"):
                st.code(record["email"], language=None)

            needs_extra = record["needs_extra_approval"]
            if needs_extra:
                st.warning(f"This order is above your ${config.ORDER_APPROVAL_LIMIT:,.0f} approval limit.")
                confirm = st.text_input("Type APPROVE to unlock the approve button", key=f"confirm_{sid}")
            reason = st.text_input("Reason if rejecting (optional)", key=f"reason_{sid}")

            approve_locked = needs_extra and confirm != "APPROVE"
            b1, b2, _ = st.columns([1, 1, 4])
            if b1.button("Approve", key=f"approve_{sid}", type="primary", disabled=approve_locked):
                outbox.approve(sid)
                st.session_state["flash"] = f"Approved {order['supplier_name']}. Filed in outbox/sent (sending is simulated)."
                st.rerun()
            if b2.button("Reject", key=f"reject_{sid}"):
                outbox.reject(sid, reason)
                st.session_state["flash"] = f"Rejected {order['supplier_name']}. Nothing was sent."
                st.rerun()

    # Past decisions, read from the filing folders
    decided = []
    for folder in (outbox.SENT, outbox.REJECTED):
        for path in folder.glob("*.json"):
            rec = json.loads(path.read_text(encoding="utf-8"))
            decided.append({"Decided at": rec["decided_at"], "Supplier": rec["order"]["supplier_name"],
                            "Total": f'${rec["order"]["order_total"]:,.2f}',
                            "Decision": rec["status"], "Reason": rec.get("reason", "")})
    if decided:
        st.markdown("#### Past decisions")
        st.dataframe(pd.DataFrame(decided).sort_values("Decided at", ascending=False), hide_index=True)

# ------------------------------------------------------------------ tab 3: stock
with tab_stock:
    st.subheader("Stock health")
    analysis = pd.DataFrame(tools.analyze_stock())
    counts = analysis["status"].value_counts()
    cols = st.columns(5)
    for col, status in zip(cols, ["urgent", "reorder_soon", "ok", "overstocked", "dead_stock"]):
        col.metric(status.replace("_", " ").title(), int(counts.get(status, 0)))

    colors = {"urgent": "#f8d7da", "reorder_soon": "#fff3cd", "ok": "#d4edda",
              "overstocked": "#d1ecf1", "dead_stock": "#e2d9f3"}
    shown = analysis[["sku", "product_name", "stock_on_hand", "on_order", "avg_daily_sales",
                      "days_of_stock_left", "supplier_lead_time_days", "status", "suggested_order_qty"]]
    shown = shown.copy()
    shown["days_of_stock_left"] = pd.to_numeric(shown["days_of_stock_left"], errors="coerce")
    styled = (shown.style
              .map(lambda v: f"background-color: {colors.get(v, '')}; color: #222", subset=["status"])
              .format({"avg_daily_sales": "{:.1f}", "days_of_stock_left": "{:.1f}"}, na_rep="-"))
    st.dataframe(styled, hide_index=True)
    st.caption("Urgent = will run out before a delivery could arrive. Reorder soon = tight. "
               "Overstocked = more than 90 days of stock. Dead stock = no recent sales. "
               "Stock already on order counts as covered.")

    st.markdown("#### Orders on the way")
    on_the_way = open_orders.list_open()
    if not on_the_way:
        st.caption("Nothing is on the way. Approved orders appear here until you mark them received.")
    for ref in dict.fromkeys(r["order_ref"] for r in on_the_way):   # each order once, in order
        rows = [r for r in on_the_way if r["order_ref"] == ref]
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{rows[0]['supplier_name']}** - ordered {rows[0]['ordered_at']}, "
                        f"expected by {rows[0]['expected_by']}")
            c1.caption(", ".join(f"{r['quantity']} x {r['product_name']}" for r in rows))
            if c2.button("Mark received", key=f"recv_{ref}"):
                res = open_orders.receive(ref)
                if "error" in res:
                    st.session_state["flash"] = res["error"]
                else:
                    log_event("order_received", order_ref=ref, units=res["units"])
                    st.session_state["flash"] = (f"Received {res['units']} units from "
                                                 f"{rows[0]['supplier_name']}. Shelf stock updated.")
                st.rerun()

# ------------------------------------------------------------------ tab 4: log
with tab_log:
    st.subheader("Activity log")
    st.caption("Every tool call, saved draft, approval and rejection. Newest first. Never edited.")
    if LOG_FILE.exists():
        events = [json.loads(line) for line in LOG_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
        log_df = pd.DataFrame([{k: str(v) for k, v in e.items()} for e in events]).fillna("")
        st.dataframe(log_df.iloc[::-1], hide_index=True)
    else:
        st.info("Nothing logged yet.")