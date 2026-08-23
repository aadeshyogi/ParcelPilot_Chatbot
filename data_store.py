# data_store.py
# This file loads the excel sheet (accounts, orders, tickets) and has
# functions to calculate cancellation fee / service credit.
#
# I kept the fee/credit calculation as normal python functions instead of
# asking the AI model to calculate it, because money calculations should
# be exact and not "guessed" by the LLM. The SOP pdf explains the rules,
# I just coded those rules here.

import os
from datetime import datetime
import pandas as pd
import streamlit as st

DATA_FOLDER = os.path.join(os.path.dirname(__file__), "data")
EXCEL_FILE = os.path.join(DATA_FOLDER, "ParcelPilot_Assessment_Data.xlsx")

# the README sheet in the excel says the dataset snapshot time is this.
# using this as "now" everywhere so answers don't change depending on
# when we actually run the app
SNAPSHOT_TIME = datetime.fromisoformat("2026-08-16 11:00:00")

# I read the 2 customer agreement PDFs manually and found these override
# rules. Putting them here as a dictionary so the numbers are exact.
# (ACCT-003 and ACCT-004 don't have a custom agreement so normal SOP applies)
CONTRACT_OVERRIDES = {
    "ACCT-001": {  # Northstar Logistics
        "no_cancel_fee_before_pickup": True,
        "credit_delay_hours": None,      # None means use default SOP value
        "credit_amount": None,           # None means use default SOP formula
        "credit_monthly_cap": 5000,
    },
    "ACCT-002": {  # LumenWorks
        "no_cancel_fee_before_pickup": False,
        "credit_delay_hours": 4,
        "credit_amount": 300,            # fixed amount, not percentage
        "credit_monthly_cap": None,
    },
}

# default values from the SOP pdf (section 1 and 2)
DEFAULT_CANCEL_FEE = 250
GRACE_PERIOD_MINUTES = 30
DEFAULT_DELAY_THRESHOLD_HOURS = 2
DEFAULT_CREDIT_CAP = 500
DEFAULT_CREDIT_PERCENT = 0.10
MANAGER_APPROVAL_ABOVE = 1000


class Store:
    """Just a small wrapper class around the 3 excel sheets."""

    def __init__(self):
        self.accounts = pd.read_excel(EXCEL_FILE, sheet_name="accounts")
        self.orders = pd.read_excel(EXCEL_FILE, sheet_name="orders")
        self.tickets = pd.read_excel(EXCEL_FILE, sheet_name="tickets")

        # convert date columns to actual datetime, they come as text/object otherwise
        date_cols_orders = ["booked_at", "pickup_window_start", "pickup_window_end",
                             "pickup_actual_at", "cancellation_requested_at"]
        for col in date_cols_orders:
            self.orders[col] = pd.to_datetime(self.orders[col], errors="coerce")

        date_cols_tickets = ["created_at", "last_customer_message_at"]
        for col in date_cols_tickets:
            self.tickets[col] = pd.to_datetime(self.tickets[col], errors="coerce")

    def get_account(self, account_id):
        row = self.accounts[self.accounts["account_id"] == account_id]
        if len(row) == 0:
            return None
        return row_to_dict(row.iloc[0])

    def get_orders(self, account_id, order_id=None):
        # NOTE: this always filters by account_id first -> this is how we
        # make sure a customer can never see another customer's orders
        df = self.orders[self.orders["account_id"] == account_id]
        if order_id is not None:
            df = df[df["order_id"] == order_id]
        result = []
        for _, r in df.iterrows():
            result.append(row_to_dict(r))
        return result

    def get_tickets(self, account_id, ticket_id=None):
        df = self.tickets[self.tickets["account_id"] == account_id]
        if ticket_id is not None:
            df = df[df["ticket_id"] == ticket_id]
        result = []
        for _, r in df.iterrows():
            result.append(row_to_dict(r))
        return result

    # these 2 are only for the internal issue-radar page, not for customer chat
    def all_open_tickets(self):
        df = self.tickets[self.tickets["status"] == "open"]
        return [row_to_dict(r) for _, r in df.iterrows()]

    def all_accounts(self):
        return [row_to_dict(r) for _, r in self.accounts.iterrows()]


def row_to_dict(row):
    # helper to convert a pandas row into a normal python dict
    # (also fixes NaN and Timestamp so it prints nicely)
    d = row.to_dict()
    for key in d:
        val = d[key]
        if isinstance(val, pd.Timestamp):
            if pd.isna(val):
                d[key] = None
            else:
                d[key] = val.strftime("%Y-%m-%d %H:%M:%S")
        else:
            try:
                if pd.isna(val):
                    d[key] = None
            except (TypeError, ValueError):
                pass  # not a value that can be NaN, skip
    return d


@st.cache_resource
def get_store():
    # cache_resource so the excel file is not read again and again on every rerun
    return Store()


# --------------------------------------------------------------
# calculation functions below
# --------------------------------------------------------------

def calculate_cancellation(account_id, order):
    """
    Figures out if an order can be cancelled and what fee applies.
    Logic is from SOP section 1 (see 03_Cancellation_and_Service_Credit_SOP_v4.pdf)
    """
    status = order["status"]
    override = CONTRACT_OVERRIDES.get(account_id, {})

    if status == "DRAFT":
        return {
            "can_cancel": True,
            "fee": 0,
            "reason": "Order is still in DRAFT status so cancelling is free (SOP section 1)."
        }

    if status == "PICKED_UP":
        return {
            "can_cancel": False,
            "fee": None,
            "reason": "Order already picked up, cannot cancel now. Need to use return workflow instead."
        }

    if status == "DELIVERED":
        return {
            "can_cancel": False,
            "fee": None,
            "reason": "Order already delivered, cancellation not possible."
        }

    if status == "BOOKED":
        # check if this customer's contract waives the fee
        if override.get("no_cancel_fee_before_pickup"):
            return {
                "can_cancel": True,
                "fee": 0,
                "reason": "This customer's agreement says no cancellation fee before pickup, no matter how much time has passed."
            }

        booked_time = pd.to_datetime(order["booked_at"])
        if order.get("cancellation_requested_at"):
            cancel_time = pd.to_datetime(order["cancellation_requested_at"])
        else:
            cancel_time = SNAPSHOT_TIME

        diff_minutes = (cancel_time - booked_time).total_seconds() / 60

        if diff_minutes <= GRACE_PERIOD_MINUTES:
            return {
                "can_cancel": True,
                "fee": 0,
                "reason": f"Cancelled within {GRACE_PERIOD_MINUTES} min grace period ({diff_minutes:.0f} min passed), so no fee."
            }
        else:
            return {
                "can_cancel": True,
                "fee": DEFAULT_CANCEL_FEE,
                "reason": f"Cancelled after {diff_minutes:.0f} min (grace period was {GRACE_PERIOD_MINUTES} min), so standard fee of Rs {DEFAULT_CANCEL_FEE} applies."
            }

    # if status is something else we don't know about
    return {"can_cancel": False, "fee": None, "reason": f"Order status '{status}' not recognized."}


def calculate_service_credit(account_id, order):
    """
    Checks if customer gets service credit for a delayed pickup.
    Logic from SOP section 2.
    """
    if order.get("pickup_actual_at"):
        # already picked up, so no "delay" to check
        return {
            "eligible": False,
            "credit": 0,
            "reason": "Order was already picked up so there's no failed-pickup delay here.",
            "needs_manager_approval": False
        }

    # if we don't know whose fault it is, we should NOT guess
    if order.get("carrier_fault") is None or order.get("customer_fault") is None:
        return {
            "eligible": None,
            "credit": None,
            "reason": "Fault information (carrier_fault / customer_fault) is missing for this order. Cannot promise a credit without knowing this first.",
            "needs_manager_approval": False
        }

    if order["customer_fault"] == True:
        return {
            "eligible": False,
            "credit": 0,
            "reason": "Delay was caused by the customer, not eligible for credit.",
            "needs_manager_approval": False
        }

    if order["carrier_fault"] != True:
        return {
            "eligible": False,
            "credit": 0,
            "reason": "Carrier is not marked at fault, so no credit.",
            "needs_manager_approval": False
        }

    # okay carrier is at fault and customer is not at fault, now check delay time
    window_end = pd.to_datetime(order["pickup_window_end"])
    hours_late = (SNAPSHOT_TIME - window_end).total_seconds() / 3600

    override = CONTRACT_OVERRIDES.get(account_id, {})
    threshold = override.get("credit_delay_hours")
    if threshold is None:
        threshold = DEFAULT_DELAY_THRESHOLD_HOURS

    if hours_late <= threshold:
        return {
            "eligible": False,
            "credit": 0,
            "reason": f"Only {hours_late:.1f} hours late, threshold is {threshold} hours, so not eligible yet.",
            "needs_manager_approval": False
        }

    # now calculate the credit amount
    fixed_amount = override.get("credit_amount")
    if fixed_amount is not None:
        credit_amount = fixed_amount
        how = "fixed amount from customer's contract"
    else:
        # default formula = lower of (500) or (10% of shipment fee)
        percent_based = DEFAULT_CREDIT_PERCENT * order["shipment_fee_inr"]
        credit_amount = min(DEFAULT_CREDIT_CAP, percent_based)
        how = f"default formula (lower of Rs {DEFAULT_CREDIT_CAP} or 10% of shipment fee)"

    return {
        "eligible": True,
        "credit": round(credit_amount, 2),
        "reason": f"Pickup was {hours_late:.1f} hrs late (threshold {threshold} hrs), carrier at fault. Credit calculated using {how}.",
        "needs_manager_approval": credit_amount > MANAGER_APPROVAL_ABOVE
    }
