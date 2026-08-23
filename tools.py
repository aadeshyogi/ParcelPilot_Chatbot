# tools.py
# All the tools that the AI agent can call.
# Very important: every tool here only works with the CURRENT logged in
# customer's account_id. The account_id is passed by our own app code, the
# AI model never gets to choose which account_id to use. This is how we
# make sure one customer cannot see another customer's data even if they
# ask weirdly in the chat.

from datetime import datetime
import data_store
from documents import get_doc_search

# This is the format OpenAI wants for function/tool calling
TOOLS_LIST = [
    {
        "type": "function",
        "function": {
            "name": "search_documents",
            "description": "Search ParcelPilot policies, SOP, product docs and the customer's own agreement (if they have one). Use this for any question about rules, SLA, fees, known issues etc. Each result tells you if the document is CURRENT or DEPRECATED - never use a DEPRECATED doc as the current rule.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "what to search for, in plain english"
                    }
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_data",
            "description": "Get the logged-in customer's own account info, orders, or support tickets. Automatically scoped to their account only.",
            "parameters": {
                "type": "object",
                "properties": {
                    "what": {
                        "type": "string",
                        "enum": ["account", "orders", "tickets"],
                        "description": "which kind of data to fetch"
                    },
                    "record_id": {
                        "type": "string",
                        "description": "optional - a specific order_id or ticket_id, leave empty to get all"
                    }
                },
                "required": ["what"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_order_outcome",
            "description": "Calculate cancellation fee OR service credit eligibility for an order. Always use this tool for money related calculations, do NOT try to calculate the amount yourself from the policy text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "calc_type": {
                        "type": "string",
                        "enum": ["cancellation", "service_credit"]
                    }
                },
                "required": ["order_id", "calc_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_escalation",
            "description": "Creates a support escalation ticket for the human support team to handle. This actually changes data (state-changing action) so ONLY call this after the customer has clearly said yes / confirmed. If not confirmed yet, just describe what you plan to escalate and ask them first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {"type": "string"},
                    "description": {"type": "string"},
                    "priority": {"type": "string", "enum": ["P1", "P2", "P3"]},
                    "order_id": {"type": "string", "description": "optional related order"},
                    "ticket_id": {"type": "string", "description": "optional related ticket"}
                },
                "required": ["subject", "description", "priority"]
            }
        }
    },
]

# storing escalations in a normal python list for now (in-memory).
# in a real app this would go to a database.
escalations_list = []


def tool_search_documents(args, account_id):
    query = args["query"]
    results = get_doc_search().search(query, my_account_id=account_id)
    if len(results) == 0:
        return {"results": [], "note": "nothing found for this query"}
    return {"results": results}


def tool_get_my_data(args, account_id):
    store = data_store.get_store()
    what = args["what"]
    record_id = args.get("record_id")

    if what == "account":
        return {"account": store.get_account(account_id)}
    elif what == "orders":
        return {"orders": store.get_orders(account_id, order_id=record_id)}
    elif what == "tickets":
        return {"tickets": store.get_tickets(account_id, ticket_id=record_id)}
    else:
        return {"error": "unknown 'what' value"}


def tool_calculate_order_outcome(args, account_id):
    store = data_store.get_store()
    order_id = args["order_id"]
    calc_type = args["calc_type"]

    orders = store.get_orders(account_id, order_id=order_id)
    if len(orders) == 0:
        return {"error": f"Order {order_id} not found on your account."}

    order = orders[0]

    if calc_type == "cancellation":
        return data_store.calculate_cancellation(account_id, order)
    else:
        return data_store.calculate_service_credit(account_id, order)


def tool_create_escalation(args, account_id):
    # this is the ONLY tool that changes data, so this needs confirmation
    # before it runs (handled in agent.py, not here)
    new_escalation = {
        "escalation_id": "ESC-" + str(1001 + len(escalations_list)),
        "account_id": account_id,
        "subject": args["subject"],
        "description": args["description"],
        "priority": args["priority"],
        "order_id": args.get("order_id"),
        "ticket_id": args.get("ticket_id"),
        "created_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "open",
    }
    escalations_list.append(new_escalation)
    return {"created": True, "escalation": new_escalation}


# this set tells the agent loop which tools need confirmation before running
STATE_CHANGING_TOOLS = {"create_escalation"}

# map tool name -> function, used to actually run the tool
TOOL_FUNCTIONS = {
    "search_documents": tool_search_documents,
    "get_my_data": tool_get_my_data,
    "calculate_order_outcome": tool_calculate_order_outcome,
    "create_escalation": tool_create_escalation,
}


def run_tool(name, args, account_id):
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"tool '{name}' does not exist"}
    return fn(args, account_id)


def get_escalations_for_account(account_id):
    result = []
    for e in escalations_list:
        if e["account_id"] == account_id:
            result.append(e)
    return result


def get_all_escalations():
    return escalations_list
