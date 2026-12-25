"""Deterministic, bounded preference ranking; no LLM authority or external data."""
from collections import Counter
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MEAL_TERMS = {
    "breakfast": ("idli","dosa","vada","upma","paratha","sprouts","poha"),
    "lunch": ("thali","biryani","rice","dal","paneer","khichdi","bowl","chicken","curry"),
    "snack": ("chaat","puri","dabeli","vada pav","roll","brownie","custard","salad","chikki"),
    "dinner": ("thali","biryani","rice","dal","paneer","khichdi","bowl","noodles","chicken","curry"),
    "late-night": ("khichdi","idli","upma","salad","roll","bowl","rice"),
}

def meal_period(hour=None):
    """Use IST on the server, independent of hosting timezone; injectable for tests."""
    hour = datetime.now(IST).hour if hour is None else hour
    if not 0 <= hour <= 23:
        raise ValueError("hour must be 0–23")
    if 5 <= hour < 11:return "breakfast"
    if 11 <= hour < 15:return "lunch"
    if 15 <= hour < 18:return "snack"
    if 18 <= hour < 23:return "dinner"
    return "late-night"

def history_preferences(history):
    """Frequency per non-cancelled order, with most recent occurrence as tie-break."""
    counts=Counter()
    latest={}
    for order in history:  # Store.history returns newest first
        if order["status"]=="CANCELLED":continue
        seen=set()
        for item in order["items"]:
            key=item["id"]
            if key in seen:continue
            seen.add(key);counts[key]+=1
            latest.setdefault(key,item)
    return counts, latest

def rank_context(dishes, period, history):
    """Reorder ONLY already-filtered MCP results, never introduce catalogue IDs."""
    counts,_=history_preferences(history)
    terms=MEAL_TERMS[period]
    def score(d):
        fit=any(t in d["name"].casefold() for t in terms)
        return (not fit,-counts[d["id"]],-d["rating"],d["eta_minutes"],d["price"],d["id"])
    return sorted(dishes,key=score)

def context_reason(dishes,period,history):
    counts,_=history_preferences(history)
    fit=any(any(t in d["name"].casefold() for t in MEAL_TERMS[period]) for d in dishes)
    source=f"Here are {period} picks" if fit else f"I found compatible options, though none of these closely match a typical {period}"
    if any(counts[d["id"]] for d in dishes):source+="; some also match your previous orders"
    return source+". Choose a dish to review; nothing has been added."
