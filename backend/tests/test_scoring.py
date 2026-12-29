import math

from evals.scoring import RoutingScorer, compare_faithful, mcnemar_exact, retrieval_metrics, wilson_interval


def test_routing_scorer_exact_and_server_accuracy():
    scorer = RoutingScorer("t")
    scorer.add({"id": 1, "category": "a", "q": "x", "expected": [["library.search_books"]]}, {"library.search_books"})
    scorer.add({"id": 2, "category": "a", "q": "y", "expected": [["events.list_upcoming_events"], ["events.list_events"]]}, {"events.list_events"})
    scorer.add({"id": 3, "category": "b", "q": "z", "expected": [["academics.summary"]]}, {"academics.low_attendance"})
    summary = scorer.summary()
    assert summary["accuracy"] == 2 / 3
    assert summary["server_accuracy"] == 1.0  # the miss picked a sibling tool on the right server


def test_wilson_interval_contains_point_estimate():
    low, high = wilson_interval(18, 30)
    assert low < 0.6 < high and 0 <= low and high <= 1


def test_mcnemar():
    assert mcnemar_exact(0, 0) == 1.0
    assert math.isclose(mcnemar_exact(10, 0), 2 / 2**10)
    assert mcnemar_exact(5, 5) == 1.0


def test_retrieval_metrics():
    ranked = [["a", "b"], ["b", "b", "a"], ["c"]]
    expected = [{"a"}, {"a"}, {"z"}]
    metrics = retrieval_metrics(ranked, expected, ks=(1, 3))
    assert metrics["recall@1"] == 1 / 3
    assert metrics["recall@3"] == 2 / 3
    assert math.isclose(metrics["mrr"], (1 + 1 / 2) / 3)  # duplicate "b" does not push "a" down


def test_compare_faithful_pairs_answers():
    without = [{"faithfulness": f} for f in (0.5, 1.0, 1.0, None)]
    with_checker = [{"faithfulness": f} for f in (1.0, 1.0, 0.8, 1.0)]
    result = compare_faithful(without, with_checker)
    assert (result["pairs"], result["only_with_checker"], result["only_without_checker"]) == (3, 1, 1)
    assert result["mcnemar_p"] == 1.0
