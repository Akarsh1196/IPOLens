"""Mock LLM: no key, no cost, fully deterministic.

It is NOT smart. For answers it simply picks the sentences that share the most
words with the question (an "extractive" answer). That is enough to run the
whole app, the tests and the CI evals without any API key.
"""

import json
import math
import re

from app.llm.base import LLMResult, ToolChoice
from app.textutil import split_sentences

_STOP = set(
    "the a an of and or to in on for is are was were be by with what which who how much many does do "
    "did it its this that from at as has have had their there than then into about company".split()
)


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 1}


def _passages(user: str) -> list[tuple[str, str]]:
    return re.findall(r'<passage id="(\d+)"[^>]*>(.*?)</passage>', user, flags=re.S)


class MockProvider:
    name = "mock"
    model = "mock"

    def complete(self, system: str, user: str, max_tokens: int = 700, task: str = "answer") -> LLMResult:
        if task == "judge":
            return LLMResult(self._judge(user), provider="mock")
        return LLMResult(self._answer(user), provider="mock")

    # -- answer: pick the best-matching sentences from the passages ----------
    def _answer(self, user: str) -> str:
        q = re.search(r"<question>(.*?)</question>", user, flags=re.S)
        qw = words(q.group(1)) if q else set()
        sents = [(pid, s) for pid, text in _passages(user) for s in split_sentences(text) if len(s) >= 15]
        # Words that appear in many sentences (company name, page headers) carry little meaning: weight by rarity.
        df = {w: sum(w in words(s) for _, s in sents) for w in qw}
        weight = {w: math.log(len(sents) / d) if d else 0.0 for w, d in df.items()}
        scored = []
        for i, (pid, sent) in enumerate(sents):
            score = sum(weight[w] for w in qw & words(sent))
            scored.append((score, i, pid, sent))
        scored.sort(key=lambda t: (-t[0], t[1]))
        best = [s for s in scored[:3] if s[0] > 0]
        if not best:
            return "Not found in the uploaded filings."
        parts = [f"{sent} [{pid}]" for _, _, pid, sent in best]
        return "Based on the retrieved passages: " + " ".join(parts)

    # -- judge: are the answer's sentences supported by the passages? --------
    def _judge(self, user: str) -> str:
        ans = re.search(r"<answer>(.*?)</answer>", user, flags=re.S)
        passages = " ".join(t for _, t in _passages(user))
        pw = words(passages)
        sents = [s for s in split_sentences(ans.group(1) if ans else "") if len(s) > 15]
        unsupported = [s for s in sents if words(s) and len(words(s) & pw) / len(words(s)) < 0.5]
        return json.dumps({"supported": not unsupported, "unsupported_claims": unsupported[:3]})

    # -- tool choice: simple keyword router -----------------------------------
    def choose_tool(self, question: str, tools: list[dict], context: str = "") -> ToolChoice:
        q = question.lower()
        names = {t["name"] for t in tools}

        def company_id() -> int | None:
            best = None
            for m in re.finditer(r"id\s*(\d+)\s*=\s*(.+)", context):
                cid, name = int(m.group(1)), m.group(2).strip().lower()
                key = re.sub(r"\s*\(.*?\)", "", name).split()[0]
                if key in q:
                    best = cid
            return best

        def pick(name: str, **a) -> ToolChoice:
            return ToolChoice(name if name in names else None, {k: v for k, v in a.items() if v is not None})

        if re.search(r"which companies|what companies|what.*loaded|list.*compan|available compan", q):
            return pick("list_companies")
        if re.search(r"backtest|how accurate.*gmp|gmp.*accura|track record", q):
            return pick("gmp_backtest_summary")
        cid = company_id()
        if re.search(r"\b(compare|versus|vs\.?|side by side)\b", q):
            ids = [int(i) for i in re.findall(r"id\s*(\d+)\s*=", context)][:2]
            metric = self._metric(q)
            return pick("compare_companies", company_ids=ids, metrics=[metric or "revenue"])
        if "gmp" in q or "grey market" in q or "premium" in q:
            return pick("get_gmp", company_id=cid, include_history=True if "history" in q else None)
        if re.search(
            r"price band|lot size|open date|close date|listing date|allotment|issue size|when does",
            q,
        ):
            return pick("get_ipo_details", company_id=cid)
        metric = self._metric(q)
        if metric:
            fy = re.search(r"fy\s?(20\d\d)", q)
            return pick(
                "get_financials",
                company_id=cid,
                metric=metric,
                fiscal_year=f"FY{fy.group(1)}" if fy else None,
            )
        return pick("search_filing", company_id=cid, question=question)

    @staticmethod
    def _metric(q: str) -> str | None:
        table = [
            ("revenue", "revenue"),
            ("sales", "revenue"),
            ("ebitda", "ebitda"),
            ("profit after tax", "pat"),
            ("pat", "pat"),
            ("profit", "pat"),
            ("net worth", "net_worth"),
            ("borrowing", "total_borrowings"),
            ("debt", "total_borrowings"),
            ("eps", "eps"),
            ("roe", "roe"),
            ("roce", "roce"),
        ]
        for key, metric in table:
            if re.search(rf"\b{key}", q):
                return metric
        return None
