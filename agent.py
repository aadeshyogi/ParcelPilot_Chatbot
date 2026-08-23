# agent.py
# This is the "brain" that talks to OpenAI and decides which tool to call.
#
# How it works (basic loop):
#   1. send user message + chat history to gpt-4o-mini along with our tools
#   2. if the model wants to call a tool -> we run it and send the result back
#   3. if the tool is "state changing" (create_escalation) we STOP and wait
#      for the user to press confirm, instead of running it right away
#   4. repeat until the model gives a normal text answer

import os
import json
from openai import OpenAI
import tools

MODEL_NAME = "gpt-4o-mini"

# I wrote this system prompt after reading the assessment pdf carefully.
# Trying to cover: source priority, when to escalate, and to not calculate
# money by itself.
SYSTEM_PROMPT = """You are the customer support chatbot for ParcelPilot, a logistics company.
You are talking to a customer who is already logged in. You can only see and use THIS customer's own data (orders, tickets, account) - the tools are already scoped to their account so you don't need to ask which account they are on.

Important rules about which source to trust more (in case of conflict):
1. The customer's own signed agreement (if they have one) - trust this the most
2. The CURRENT support policy and the CURRENT SOP document
3. The product operations guide
4. Old/past support tickets - these are just for context, they can be WRONG, never treat them as current rule

If a document search result says "DEPRECATED" - that means it is an old/outdated policy. Never use it as the current answer, even if it matches the question well. Mention that it's outdated if it comes up.

For any money calculation (cancellation fee, service credit amount) - ALWAYS use the calculate_order_outcome tool. Do not try to do the math yourself by reading the policy text, the tool has the exact logic.

If something is unclear, or a fact is missing (like carrier_fault is not known), or the situation needs a human judgment call - just be honest about it and offer to escalate. Don't guess or promise something you're not sure about.

Creating an escalation changes real data, so:
- First explain what you are about to escalate and why
- Wait for the customer to clearly agree
- Only then call the create_escalation tool
Never call create_escalation in the same reply where you first suggest it.

Keep your answers short and to the point. Mention which policy/document or which order/ticket you are basing your answer on.
"""


def get_client():
    api_key = os.environ.get("OPENAI_API_KEY")
    return OpenAI(api_key=api_key)


class ChatSession:
    """Holds the conversation for one logged in customer."""

    def __init__(self, account_id):
        self.account_id = account_id
        self.messages = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]
        # if a tool call needs confirmation, we store it here temporarily
        self.waiting_for_confirmation = None


def call_openai(session):
    client = get_client()
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=session.messages,
        tools=tools.TOOLS_LIST,
        tool_choice="auto",
        temperature=0.2,
    )
    return response


def send_message(session, user_message):
    """User typed something new, run one full turn."""
    session.messages.append({"role": "user", "content": user_message})
    return process_turn(session)


def user_confirmed_action(session, said_yes):
    """Called when user clicks Confirm or Cancel on a pending action."""
    if session.waiting_for_confirmation is None:
        return {"reply": "There is nothing to confirm right now.", "tools_used": [], "confirmation_needed": None}

    pending = session.waiting_for_confirmation
    session.waiting_for_confirmation = None

    if said_yes:
        tool_result = tools.run_tool(pending["name"], pending["args"], session.account_id)
    else:
        tool_result = {"cancelled": True, "note": "user did not confirm, do not try this again unless they ask"}

    # send the tool result back to openai so it can continue the conversation
    session.messages.append({
        "role": "tool",
        "tool_call_id": pending["call_id"],
        "content": json.dumps(tool_result, default=str),
    })

    return process_turn(session)


def process_turn(session):
    tools_used_this_turn = []

    # loop max 8 times just so we don't get stuck forever if something goes wrong
    for i in range(8):
        response = call_openai(session)
        msg = response.choices[0].message

        # save what the model said/did into history
        msg_to_save = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            tc_list = []
            for tc in msg.tool_calls:
                tc_list.append({
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments}
                })
            msg_to_save["tool_calls"] = tc_list
        session.messages.append(msg_to_save)

        # no tool call = model gave final answer, we are done
        if not msg.tool_calls:
            return {
                "reply": msg.content or "",
                "tools_used": tools_used_this_turn,
                "confirmation_needed": None
            }

        # otherwise go through each tool call the model wants to make
        for tc in msg.tool_calls:
            tool_name = tc.function.name
            try:
                tool_args = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                tool_args = {}

            tools_used_this_turn.append({"tool": tool_name, "input": tool_args})

            if tool_name in tools.STATE_CHANGING_TOOLS:
                # don't actually run it yet! save it and ask the user first
                session.waiting_for_confirmation = {
                    "call_id": tc.id,
                    "name": tool_name,
                    "args": tool_args,
                }
                return {
                    "reply": msg.content or "",
                    "tools_used": tools_used_this_turn,
                    "confirmation_needed": {"tool": tool_name, "input": tool_args}
                }

            # normal read-only tool, just run it
            result = tools.run_tool(tool_name, tool_args, session.account_id)
            session.messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, default=str),
            })
        # loop again so model can see the tool results and respond

    # if we hit the loop limit without a final answer
    return {
        "reply": "Sorry, that request got a bit too complicated. Can you try asking in a simpler way?",
        "tools_used": tools_used_this_turn,
        "confirmation_needed": None
    }
