from app.core.tracing import MetricsWindow, Trace, percentile


def test_percentile_nearest_rank():
    values = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    assert percentile(values, 50) == 50
    assert percentile(values, 95) == 100
    assert percentile([], 50) is None


def test_trace_and_metrics_summary():
    window = MetricsWindow(size=3)
    for routing, error in [("llm", None), ("keyword", "TimeoutError: x"), ("llm", None), ("llm", None)]:
        trace = Trace(routing=routing)
        trace.add_llm_call(100.0, input_tokens=200, output_tokens=50)
        trace.add_tool("library.search_books", 20.0, ok=error is None, error=error)
        trace.llm_error = error
        window.record(trace.finish("llm" if routing == "llm" else "fallback"))
    summary = window.summary()
    assert summary["requests"] == 3  # window keeps the last 3
    assert summary["routing"] == {"keyword": 1, "llm": 2}
    assert summary["tool_error_rate"] == round(1 / 3, 3)
    assert summary["avg_tokens_per_llm_request"] == {"input": 200.0, "output": 50.0}
