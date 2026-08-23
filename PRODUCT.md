# Product Note

## Which additional problem I picked

I picked **Problem 1: Proactive Issue Detection**.

I added a "Team View" page in the app (only reachable after logging in,
meant for internal staff even though I didn't build separate internal
login for it - it's just a second page). It shows three things:

1. **SLA risk table** - goes through all open tickets, guesses severity
   (P1/P2/P3) from the ticket text, figures out the SLA target time based
   on the account's plan (or their contract override if they have one),
   and flags tickets as "on track" / "at risk" (80%+ of SLA time used) /
   "breached".

2. **Similar ticket groups** - uses TF-IDF similarity to find open tickets
   that look like they might be about the same issue. If tickets from
   different accounts get grouped together, I flag it as "multiple
   customers affected" since that's probably a bigger/more urgent problem.

3. **Known issue matches** - compares ticket text against the "Known
   Issues" section in the product operations guide pdf, so if a customer's
   ticket matches something already known and documented, the support team
   doesn't have to re-investigate from scratch.

I picked this problem instead of Problem 2 (trust/reliability) because I
felt like I could already show a decent amount of "trust and reliability"
thinking inside the main chatbot itself (the CURRENT vs DEPRECATED
document handling, the source priority order, and not letting the LLM do
money math) - so building a whole separate feature for that felt repetitive.
Whereas proactive detection was something the main chatbot literally cannot
do at all (it can only react to what's asked), so it felt like the more
useful thing to add.

## What else I would build if continuing this

If I kept working on this beyond the assessment, in order of what I think
matters most:

1. **Real authentication** - obviously a fake login dropdown isn't
   something you'd actually ship. Need real login + session tokens.

2. **Persisting escalations to a real database** - right now they live in
   a python list in memory and disappear if the app restarts. Should go
   into an actual db and probably also actually notify the human support
   team (email/slack) when one is created.

3. **Better severity classification** - right now severity is guessed from
   keywords in the ticket text which is pretty rough. Would be better if
   this was a real field set when the ticket is created, or use a proper
   classifier.

4. **Feedback loop on chatbot answers** - like a thumbs up/down on each
   answer so ParcelPilot can see what kind of questions the bot is bad at
   answering and improve the docs / prompt over time.

5. **Handling image/attachment uploads** - customers might want to attach a
   screenshot of an error, current chatbot is text-only.

## What I left out on purpose

- Internal-only login/permissions for the Team View page - I just made it
  a second page in the same app instead of a properly separate internal
  tool with its own auth, since the assessment says "at least one" chatbot
  and I focused most of my time on the customer-facing one.
- Didn't add a vector database / embeddings for document search since 6
  documents is small enough that TF-IDF is fine, would only add complexity.
- No automated tests written (would add pytest tests for the calculation
  functions especially, since those are the most important to get exactly
  right).

## One metric I'd track

**% of customer questions answered without needing an escalation.**

Basically: out of all conversations, how many ended with the chatbot giving
a confident, policy-backed answer versus how many had to be escalated to a
human. If this number is going down over time (or if certain topics keep
getting escalated), that's a signal that either the chatbot needs
improvement, or that the policy docs themselves are unclear /
missing something, which is useful feedback either way.
