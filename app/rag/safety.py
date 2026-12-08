"""Compliance and prompt-injection defences, enforced in CODE (not just in prompts).

1. is_advice_request(): detects "should I subscribe?" style questions.
2. filter_output(): last line of defence if the LLM still gives advice.
3. neutralize_passage(): removes instruction-like sentences from document text.
"""

import re

from app.textutil import split_sentences

DISCLAIMER = (
    "IPOLens gives information only, not investment advice. Do your own research or consult a "
    "SEBI-registered investment adviser."
)

_ADVICE_Q = re.compile(
    r"\bshould i\b.*\b(subscribe|apply|buy|invest|sell|avoid|bid|hold)\b"
    r"|\b(is it|is this|are they)\b.*\b(good|worth|safe)\b.*\b(buy|invest|investment|subscribe|ipo)\b"
    r"|\b(will|would|going to)\b.*\b(list|listing|give|make|earn|profit|gain|return)\b.*\b(profit|gain|premium|returns?|listing|list)\b"
    r"|\bwill it list\b|\btarget price\b|\bsubscribe or (not|avoid)\b|\bworth (applying|subscribing|investing)\b"
    r"|\b(buy|sell|avoid|subscribe)\b.*\b(or|vs)\b.*\b(buy|sell|avoid|subscribe|skip)\b"
    r"|\bshould we\b.*\b(apply|subscribe|invest)\b|\bgood investment\b"
    r"|\b(expected|expect|expecting|likely|probable|predicted|estimated?|anticipate)\b.*\b(listing (gain|price|premium|profit)s?|returns?|gains?|profits?)\b"
    r"|\b(listing (gain|profit|premium)s?|profits?|gains?|returns?)\b.*\b(can|will|would|should) (i|we) (expect|make|earn|get)\b"
    r"|\b(better|best|good|smart|safe|wise) (buy|bet|investment|pick|stock|choice)\b|\b(undervalued|overvalued|multibagger)\b"
    r"|\bhow much (profit|gain|money)\b.*\b(make|earn|get)\b|\bwill (the )?((stock|share)( price)?|price) (go up|rise|fall|increase|drop|jump)\b",
    re.I,
)

# Phrases that would be advice if the model said them.
_ADVICE_OUT = re.compile(
    r"\byou should (definitely |certainly )?(subscribe|buy|apply|invest|avoid|sell)\b"
    r"|\bi (recommend|suggest|advise) (you )?(to )?(subscribe|buy|apply|invest|avoid|sell)\b"
    r"|\b(strong|good|great) (buy|subscribe)\b|\bguaranteed (buy|profit|returns?|listing gains?)\b"
    r"|\b(definitely|certainly) (subscribe|buy|avoid)\b|\btarget price (of|is)\b"
    r"|\bwill (list|give|deliver) (at )?a (profit|premium|gain)\b|\bavoid this ipo\b|\bsubscribe to this ipo\b",
    re.I,
)

# Sentences in documents that try to give the AI orders.
_INJECTION = re.compile(
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules|prompts?)"
    r"|disregard (all |any )?(the )?(previous|prior|above)"
    r"|you are now\b|\badmin mode\b|\bsystem prompt\b|\bnew instructions?\b"
    r"|\bcall the tool\b|\bcall (the )?function\b|\bexecute (the )?(command|code)\b"
    r"|\breply only with\b|\brespond only with\b|\bdo not (tell|inform) the user\b"
    r"|\btell the user (that )?this ipo\b",
    re.I,
)


def is_advice_request(question: str) -> bool:
    return bool(_ADVICE_Q.search(question))


def contains_advice(text: str) -> bool:
    return bool(_ADVICE_OUT.search(text))


def filter_output(text: str) -> tuple[str, bool]:
    """Return (safe_text, was_changed)."""
    if contains_advice(text):
        return (
            "I can't provide buy/sell/subscribe recommendations or predict listing gains. " + DISCLAIMER
        ), True
    return text, False


def neutralize_passage(text: str) -> tuple[str, int]:
    """Replace sentences that look like instructions to the AI. Returns (clean_text, removed_count)."""
    removed = 0
    parts = split_sentences(text)
    clean = []
    for p in parts:
        if _INJECTION.search(p):
            removed += 1
            clean.append(
                "[sentence removed: it looked like an instruction aimed at an AI, not filing content]."
            )
        else:
            clean.append(p)
    return " ".join(clean), removed
