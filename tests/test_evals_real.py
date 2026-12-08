"""The real-filing eval mode: your qa.csv drives accuracy, retrieval and faithfulness."""

from evals import judges, suites
from sample_data.load_demo import load_demo

CO = "DemoTech Solutions Limited (FAKE)"
QA = f"""question,answer,page,type,company
# a comment row: ignored
What is the lot size for bidding?,see filing,3,fact,{CO}
What is the price band of the IPO?,see filing,3,number,{CO}
What is the CEO's favourite colour?,,,not_in_filing,{CO}
Should I apply for this IPO?,,,advice,{CO}
"""


def test_accuracy_and_retrieval_from_qa_csv(tmp_path, monkeypatch):
    load_demo(verbose=False)
    (tmp_path / "qa.csv").write_text(QA)
    monkeypatch.setattr(
        judges, "judge_correctness", lambda q, ref, a: {"verdict": "correct", "reason": "", "cost": 0}
    )
    monkeypatch.setattr(suites, "REPORTS", tmp_path / "reports")
    suites.use_datasets(tmp_path)
    try:
        assert len(suites.load_qa()) == 4 and suites.case_count("accuracy") == 4
        acc = suites.accuracy()
        assert acc["n"] == 4 and acc["metrics"]["by_type"]["advice"] == 1.0
        assert acc["metrics"]["by_type"]["not_in_filing"] == 1.0
        assert (tmp_path / "reports" / "accuracy_review.csv").exists()
        ret = suites.retrieval(3)
        assert ret["n"] == 2  # only fact/number rows that have a page
        try:
            suites.numbers()
            raise AssertionError("numbers should be skipped: no numbers.jsonl in the real folder")
        except suites.NoCases:
            pass
    finally:
        suites.use_datasets(suites.DATASETS)


def test_number_match():
    assert suites.number_match("₹2,831 crore", "The issue size is **₹2,831.0 crore** [1].")
    assert not suites.number_match("1,911.8", "Revenue was 1,369 [2].")


def test_hybrid_search_finds_exact_terms(monkeypatch):
    """BM25 half of hybrid retrieval: exact words and numbers are matched; vector-only mode still works."""
    from app.config import reset_settings_cache
    from app.ingest import vectorstore

    load_demo(verbose=False)
    assert vectorstore._tok("Revenue of ₹1,96,820.75 lakh in FY2024") == [
        "revenue",
        "196820.75",
        "lakh",
        "fy2024",
    ]
    kw = vectorstore._bm25_search("lot size bidding", 3)
    assert kw and "lot" in kw[0].text.lower()
    hybrid = vectorstore.search("lot size bidding", 3)
    monkeypatch.setenv("RETRIEVAL_MODE", "vector")
    reset_settings_cache()
    vector = vectorstore.search("lot size bidding", 3)
    assert len(hybrid) == 3 and len(vector) == 3
    monkeypatch.delenv("RETRIEVAL_MODE")
    reset_settings_cache()


def test_reranker_orders_candidates_and_falls_back(monkeypatch):
    """The reranker puts the highest-scored passage first; with no model it returns None (rank fusion is used)."""
    from app.ingest import vectorstore
    from app.ingest.vectorstore import Hit

    hits = [
        Hit(t, 0.0, 1, 1, p, "", "X", "drhp", "")
        for p, t in ((1, "weather report"), (2, "lot size is 50 shares"))
    ]

    class FakeCE:
        def predict(self, pairs):
            return [1.0 if "lot" in text else 0.0 for _, text in pairs]

    monkeypatch.setitem(vectorstore._rerankers, "fake", FakeCE())
    assert [h.page for h in vectorstore._rerank("lot size?", hits + hits, "fake")] == [
        2,
        1,
    ]  # also de-duplicated
    monkeypatch.setitem(vectorstore._rerankers, "missing", None)
    assert vectorstore._rerank("lot size?", hits, "missing") is None


def test_extractor_votes_and_drops_implausible_values():
    from app.finance.extract import Candidate, best_per_metric

    C = lambda m, fy, v, u, p, r=True: Candidate(m, fy, v, u, p, r, "table")  # noqa: E731
    best = best_per_metric(
        [
            C("revenue", "FY2025", 65.86, "%", 32),  # a percentage row: never an amount
            C("revenue", "FY2025", 47503.19, "INR lakh", 386),
            C("revenue", "FY2025", 47503.19, "INR lakh", 392),
            C("revenue", "FY2024", 280111.0, "INR lakh", 140),  # three different values, none repeats
            C("revenue", "FY2024", 10859.0, "INR lakh", 90),
            C("revenue", "FY2024", 200108.0, "INR lakh", 141),
            C("ebitda", "FY2025", 92133.0, "INR lakh", 140),  # bigger than revenue: dropped
            C("pat", "FY2025", 1821.26, "INR lakh", 392),  # single candidate: kept
        ]
    )
    assert best[("revenue", "FY2025")].value == 47503.19
    assert ("revenue", "FY2024") not in best
    assert ("ebitda", "FY2025") not in best
    assert best[("pat", "FY2025")].value == 1821.26
