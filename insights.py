# insights.py
#
# This is for the extra "Problem 1" part of the assessment - Proactive Issue
# Detection. Instead of only answering when someone asks, this file looks
# at all the OPEN tickets and tries to find:
#   - tickets close to breaching their SLA time
#   - tickets that look similar to each other (maybe same issue, multiple people complaining)
#   - tickets that match a "known issue" already written in the product doc
#
# I used simple rules + TF-IDF similarity for this, not another AI call,
# because I think for an internal dashboard like this, it's better if the
# logic is predictable and I can explain exactly why something got flagged.

import re
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import data_store
from documents import get_doc_search

# simple keyword based severity guess since the dataset doesn't have a
# severity column. Not perfect but works okay for a demo.
P1_KEYWORDS = ["outage", "down", "500 error", "security", "credential", "api key", "all shipment"]
P2_KEYWORDS = ["fail", "error", "delay", "stuck", "bug", "still shows"]


def guess_severity(subject, description):
    combined = (subject + " " + description).lower()
    for word in P1_KEYWORDS:
        if word in combined:
            return "P1"
    for word in P2_KEYWORDS:
        if word in combined:
            return "P2"
    return "P3"


# SLA targets in minutes, based on plan type (from support policy doc)
SLA_MINUTES = {
    "Enterprise": {"P1": 30, "P2": 120, "P3": 1440},
    "Growth": {"P1": 120, "P2": 240, "P3": 2880},
    "Standard": {"P1": 240, "P2": 1440, "P3": 2880},
}

# some accounts have custom SLA in their agreement, overriding the default
SLA_OVERRIDE = {
    "ACCT-001": {"P1": 15, "P2": 60, "P3": 480},      # Northstar
    "ACCT-002": {"P1": 120, "P2": 240, "P3": 2880},   # LumenWorks
}


def get_sla_target(account_id, plan, severity):
    if account_id in SLA_OVERRIDE:
        return SLA_OVERRIDE[account_id][severity]
    return SLA_MINUTES[plan][severity]


def check_sla_risk():
    store = data_store.get_store()
    accounts_map = {}
    for acc in store.accounts.to_dict(orient="records"):
        accounts_map[acc["account_id"]] = acc

    rows = []
    for t in store.all_open_tickets():
        acc = accounts_map[t["account_id"]]
        severity = guess_severity(t["subject"], t["description"])
        target_minutes = get_sla_target(t["account_id"], acc["plan"], severity)

        created_time = data_store.pd.to_datetime(t["created_at"])
        minutes_passed = (data_store.SNAPSHOT_TIME - created_time).total_seconds() / 60

        percent_used = minutes_passed / target_minutes if target_minutes else 0

        if percent_used >= 1:
            status = "BREACHED"
        elif percent_used >= 0.8:
            status = "AT RISK"
        else:
            status = "on track"

        rows.append({
            "ticket_id": t["ticket_id"],
            "account": acc["account_name"],
            "subject": t["subject"],
            "severity": severity,
            "minutes_elapsed": round(minutes_passed),
            "sla_target_minutes": target_minutes,
            "status": status,
        })

    # show the worst ones first
    def sort_key(r):
        # breached first, then at risk, then rest - by most elapsed time
        if r["status"] == "BREACHED":
            rank = 0
        elif r["status"] == "AT RISK":
            rank = 1
        else:
            rank = 2
        return (rank, -r["minutes_elapsed"])

    rows.sort(key=sort_key)
    return rows


def find_similar_tickets(threshold=0.25):
    """Groups open tickets that look similar to each other using TF-IDF."""
    store = data_store.get_store()
    tickets = store.all_open_tickets()

    if len(tickets) < 2:
        return []

    texts = []
    for t in tickets:
        texts.append(t["subject"] + " " + t["description"])

    vectorizer = TfidfVectorizer(stop_words="english")
    matrix = vectorizer.fit_transform(texts)
    sim_matrix = cosine_similarity(matrix)

    already_grouped = set()
    groups = []

    for i in range(len(tickets)):
        if i in already_grouped:
            continue
        group = [i]
        for j in range(i + 1, len(tickets)):
            if j in already_grouped:
                continue
            if sim_matrix[i][j] >= threshold:
                group.append(j)
                already_grouped.add(j)

        if len(group) > 1:
            already_grouped.add(i)
            group_tickets = [tickets[k] for k in group]
            accounts_involved = set()
            for gt in group_tickets:
                accounts_involved.add(gt["account_id"])

            groups.append({
                "ticket_ids": [gt["ticket_id"] for gt in group_tickets],
                "subjects": [gt["subject"] for gt in group_tickets],
                "accounts": sorted(accounts_involved),
                "multiple_customers": len(accounts_involved) > 1,
            })

    return groups


def match_known_issues(threshold=0.12):
    """Compares open tickets against the Known Issues section in the product doc."""
    doc_search = get_doc_search()

    # find the known issue chunks (they start with "KI-")
    ki_chunks = []
    for c in doc_search.chunks:
        if c["type"] == "product_doc" and "KI-" in c["text"]:
            # this section usually has multiple KI-xxx items bundled together
            # splitting them up so we compare 1 issue at a time
            parts = re.split(r"(?=KI-\d+\s*-)", c["text"])
            for p in parts:
                p = p.strip()
                if p.startswith("KI-"):
                    label_match = re.match(r"(KI-\d+\s*-\s*[^.]{3,60})", p)
                    if label_match:
                        label = label_match.group(1).strip()
                    else:
                        label = p[:40]
                    ki_chunks.append({"label": label, "text": p})

    if len(ki_chunks) == 0:
        return []

    ki_texts = [k["text"] for k in ki_chunks]

    store = data_store.get_store()
    accounts_map = {}
    for acc in store.accounts.to_dict(orient="records"):
        accounts_map[acc["account_id"]] = acc

    matches = []
    for t in store.all_open_tickets():
        ticket_text = t["subject"] + " " + t["description"]
        vectorizer = TfidfVectorizer(stop_words="english")
        matrix = vectorizer.fit_transform(ki_texts + [ticket_text])

        ticket_vector = matrix[-1]
        ki_vectors = matrix[:-1]
        sims = cosine_similarity(ticket_vector, ki_vectors)[0]

        best_index = sims.argmax()
        best_score = sims[best_index]

        if best_score >= threshold:
            matches.append({
                "ticket_id": t["ticket_id"],
                "account": accounts_map[t["account_id"]]["account_name"],
                "subject": t["subject"],
                "matched_known_issue": ki_chunks[best_index]["label"],
                "similarity": round(float(best_score), 3),
            })

    return matches


def get_full_report():
    return {
        "sla_risk": check_sla_risk(),
        "similar_groups": find_similar_tickets(),
        "known_issue_matches": match_known_issues(),
        "snapshot_time": str(data_store.SNAPSHOT_TIME),
    }
