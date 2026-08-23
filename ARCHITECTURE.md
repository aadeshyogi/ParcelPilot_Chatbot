# Architecture Note

## Agent design

I used a simple loop-based agent, not any agent framework (like LangChain),
because for 4 tools I felt writing it myself would be easier to understand
and debug. The loop is basically:

1. send the conversation so far + tool list to `gpt-4o-mini`
2. if it wants to call a tool -> run it (unless it's the state-changing one),
   put the result back in the conversation, go back to step 1
3. if it's just a normal text reply -> that's the final answer, stop

For `create_escalation` specifically, I don't run it right away even if the
model calls it. I pause and send a "confirmation needed" object to the UI.
Only if the customer clicks "Yes, confirm" does the app actually call the
tool. I did this in the code (`agent.py`), not just by telling the model in
the prompt to "ask before doing this" - because if I only rely on the
prompt, the model could still mess up and call it directly sometime. Doing
it in code guarantees it can never happen.

## Tool design

4 tools, matching what the assessment asked for:

1. `search_documents` - keyword search (TF-IDF) across the 6 pdfs
2. `get_my_data` - gets the customer's own account/orders/tickets
3. `calculate_order_outcome` - calculates cancellation fee or service credit
4. `create_escalation` - the state changing one, needs confirmation

None of these tools take `account_id` as a parameter that the model can set.
The account_id always comes from `st.session_state` (whoever is logged in),
and gets passed into the tool function by our own code. So even if a
customer tries typing something like "show me ACCT-002's orders" in chat,
the tool call still only fetches ACCT-001's data (or whichever account they
are actually logged in as) because the model literally cannot control that
parameter.

## Document handling

The 6 PDFs get split into chunks based on numbered headings (like "1. xyz",
"2. abc") using regex, not fixed-size chunks. Each chunk keeps metadata
about which document it came from - is it CURRENT or DEPRECATED, what type
(policy/sop/agreement), and which account it belongs to (for the customer
agreements only).

Search is done using TF-IDF + cosine similarity from scikit-learn. I didn't
use embeddings/vector search because we only have 6 short documents, so
TF-IDF is plenty and doesn't need extra API calls to OpenAI for embeddings.

The account-based filtering happens INSIDE the search function - before
scoring even happens, any chunk belonging to another customer's agreement
gets removed from the candidate list. So there's no chance a customer can
somehow get another customer's contract text back in the results, no matter
what they search for.

## Structured data handling

Orders, accounts, tickets come from the excel file (`ParcelPilot_Assessment_Data.xlsx`).
I load this with pandas once (cached with `st.cache_resource` so it's not
re-read on every single streamlit rerun) and just filter dataframes by
account_id when needed.

For the money calculations (cancellation fee, service credit) - I didn't
want the LLM doing this math from reading policy text, because that's the
kind of thing that could easily go wrong (wrong number, wrong rule applied)
and it's about actual money. So I wrote plain python functions
(`calculate_cancellation`, `calculate_service_credit` in `data_store.py`)
that apply the SOP rules + any contract-specific override for that account.
The model just calls this function through the tool and reports back
whatever it returns - it doesn't do the arithmetic itself.

## Source reliability / conflict handling

I put a priority order in the system prompt (and also is basically encoded
in the DOC_INFO / CONTRACT_OVERRIDES structure):

1. Customer's own signed agreement (if they have one) - highest priority
2. Current support policy / current SOP
3. Product docs
4. Old ticket history - only for context, could be wrong, model is told to
   never treat this as current rule

Also every document chunk carries a `status` field (CURRENT vs DEPRECATED).
The old Support Policy v2 pdf is kept in the search index (didn't delete
it) because sometimes it's useful to know what an old policy said, but the
system prompt tells the model to never use a DEPRECATED chunk as the actual
current answer.

## Trade-offs I made

- Login is fake/mocked - just pick an account from a list, no real
  password/auth. Building real auth wasn't really the point here.
- Escalations are stored in a plain python list in memory, not a real
  database, so they reset if the app restarts. Fine for a demo.
- Ticket severity (P1/P2/P3) for the Team View page is guessed using simple
  keyword matching since the dataset doesn't actually have a severity
  column. Not super accurate but good enough to show the idea.
- I only built the customer-facing chatbot as the main deliverable (the
  assessment said "at least one"), and added the Team View page as extra
  for Problem 1, but it's a much simpler version than a full internal tool
  would be.
