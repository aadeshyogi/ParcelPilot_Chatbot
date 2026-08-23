# app.py
# Main streamlit app file. This is the customer-facing chatbot for ParcelPilot.
#
# Login is just a dropdown to "pretend" to be one of the 4 customers in the
# excel sheet (real login system was out of scope for this assessment).
#
# I also added a small "Team View" page for the extra credit part of the
# assignment (Problem 1 - proactive issue detection) - it's meant for
# ParcelPilot staff, not customers, kept it very simple.

import os
import streamlit as st
import pandas as pd

import agent
import data_store
import tools
import insights

st.set_page_config(page_title="ParcelPilot Support", page_icon="📦")

# ---- get the openai key ----
# either from environment variable, or from streamlit secrets file
if not os.environ.get("OPENAI_API_KEY"):
    try:
        os.environ["OPENAI_API_KEY"] = st.secrets["OPENAI_API_KEY"]
    except Exception:
        pass


def no_api_key():
    return os.environ.get("OPENAI_API_KEY") in (None, "")


# ---- session state setup ----
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.account_id = None
    st.session_state.account_name = None
    st.session_state.chat_session = None
    st.session_state.chat_history = []   # what we show on screen
    st.session_state.tool_log = []       # tools used, shown in sidebar


def do_login(account_id, account_name):
    st.session_state.logged_in = True
    st.session_state.account_id = account_id
    st.session_state.account_name = account_name
    st.session_state.chat_session = agent.ChatSession(account_id)
    st.session_state.chat_history = []
    st.session_state.tool_log = []


def do_logout():
    st.session_state.logged_in = False
    st.session_state.account_id = None
    st.session_state.account_name = None
    st.session_state.chat_session = None
    st.session_state.chat_history = []
    st.session_state.tool_log = []


# --------------------------------------------------------
# LOGIN PAGE
# --------------------------------------------------------
def login_page():
    st.title("📦 ParcelPilot Support")
    st.write("Pick a customer account to log in as (demo login, no real password needed)")

    if no_api_key():
        st.warning("OPENAI_API_KEY is not set. Add it in .streamlit/secrets.toml or as an environment variable before chatting.")

    store = data_store.get_store()
    accounts = store.all_accounts()

    for acc in accounts:
        col1, col2, col3 = st.columns([3, 2, 1])
        col1.write(f"**{acc['account_name']}**")
        col2.write(acc["plan"] + " plan")
        if col3.button("Login", key="login_" + acc["account_id"]):
            do_login(acc["account_id"], acc["account_name"])
            st.rerun()


# --------------------------------------------------------
# CHAT PAGE
# --------------------------------------------------------
def chat_page():
    st.title("📦 ParcelPilot Support Chat")
    st.caption(f"Logged in as: {st.session_state.account_name} ({st.session_state.account_id})")

    col_chat, col_side = st.columns([3, 1])

    with col_chat:
        # show old messages
        for msg in st.session_state.chat_history:
            if msg["role"] == "user":
                with st.chat_message("user"):
                    st.write(msg["text"])
            elif msg["role"] == "bot":
                with st.chat_message("assistant"):
                    st.write(msg["text"])
            elif msg["role"] == "confirm_box":
                pending = msg["data"]
                with st.chat_message("assistant"):
                    st.info(f"I want to run this action: **{pending['tool']}**")
                    st.json(pending["input"])
                    if msg.get("done"):
                        st.caption("(already handled)")
                    else:
                        c1, c2 = st.columns(2)
                        yes_clicked = c1.button("Yes, confirm", key="yes_" + str(id(msg)))
                        no_clicked = c2.button("No, cancel", key="no_" + str(id(msg)))
                        if yes_clicked:
                            msg["done"] = True
                            result = agent.user_confirmed_action(st.session_state.chat_session, True)
                            handle_result(result)
                            st.rerun()
                        if no_clicked:
                            msg["done"] = True
                            result = agent.user_confirmed_action(st.session_state.chat_session, False)
                            handle_result(result)
                            st.rerun()

        user_input = st.chat_input("Type your question here...")
        if user_input:
            if no_api_key():
                st.error("Cannot chat - OPENAI_API_KEY missing.")
            else:
                st.session_state.chat_history.append({"role": "user", "text": user_input})
                with st.spinner("thinking..."):
                    result = agent.send_message(st.session_state.chat_session, user_input)
                handle_result(result)
                st.rerun()

        st.write("---")
        st.write("Some example questions you can try:")
        examples = [
            "Can I cancel my order without paying a fee?",
            "My pickup was late, do I get a service credit?",
            "What tickets do I have open right now?",
        ]
        ex_cols = st.columns(3)
        for i, ex in enumerate(examples):
            if ex_cols[i].button(ex, key="example_" + str(i)):
                st.session_state.chat_history.append({"role": "user", "text": ex})
                with st.spinner("thinking..."):
                    result = agent.send_message(st.session_state.chat_session, ex)
                handle_result(result)
                st.rerun()

    with col_side:
        st.subheader("Tools used")
        if len(st.session_state.tool_log) == 0:
            st.caption("No tools called yet.")
        else:
            # show most recent first
            for entry in reversed(st.session_state.tool_log[-10:]):
                st.write(f"`{entry['tool']}`")
                st.caption(str(entry["input"]))

        st.write("---")
        if st.button("Log out"):
            do_logout()
            st.rerun()


def handle_result(result):
    # this takes the dict returned from agent.py and updates the screen state
    if result["reply"]:
        st.session_state.chat_history.append({"role": "bot", "text": result["reply"]})

    for t in result["tools_used"]:
        st.session_state.tool_log.append(t)

    if result["confirmation_needed"] is not None:
        st.session_state.chat_history.append({"role": "confirm_box", "data": result["confirmation_needed"]})


# --------------------------------------------------------
# TEAM VIEW PAGE (bonus - proactive issue detection)
# --------------------------------------------------------
def team_view_page():
    st.title("📊 Team View (internal)")
    st.caption("This page is meant for the ParcelPilot support team, not customers - shows tickets that might need attention right now.")
    st.caption(f"Data snapshot time: {data_store.SNAPSHOT_TIME}")

    report = insights.get_full_report()

    st.subheader("1. Tickets close to breaching SLA")
    sla_data = report["sla_risk"]
    if len(sla_data) == 0:
        st.write("No open tickets right now.")
    else:
        df = pd.DataFrame(sla_data)
        st.dataframe(df, use_container_width=True)

    st.subheader("2. Tickets that look similar / could be the same issue")
    groups = report["similar_groups"]
    if len(groups) == 0:
        st.write("Didn't find any groups of similar tickets.")
    else:
        for g in groups:
            flag = "MULTIPLE CUSTOMERS AFFECTED!" if g["multiple_customers"] else "same customer"
            st.write(f"**{', '.join(g['ticket_ids'])}** - {flag}")
            for tid, subj in zip(g["ticket_ids"], g["subjects"]):
                st.write(f"- {tid}: {subj}")

    st.subheader("3. Tickets matching a known product issue")
    ki_matches = report["known_issue_matches"]
    if len(ki_matches) == 0:
        st.write("No matches found.")
    else:
        df2 = pd.DataFrame(ki_matches)
        st.dataframe(df2, use_container_width=True)

    st.write("---")
    st.subheader("Escalations created so far (all customers)")
    all_esc = tools.get_all_escalations()
    if len(all_esc) == 0:
        st.write("None yet.")
    else:
        st.dataframe(pd.DataFrame(all_esc), use_container_width=True)


# --------------------------------------------------------
# MAIN
# --------------------------------------------------------
if not st.session_state.logged_in:
    login_page()
else:
    page = st.sidebar.radio("Go to", ["Chat", "Team View (internal)"])
    if page == "Chat":
        chat_page()
    else:
        team_view_page()
