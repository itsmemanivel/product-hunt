from product_hunt.graph import build_graph
from product_hunt.schemas import ClusterAssignments, Observation


class FakeLLM:
    def structured(self, schema, system, payload):
        if schema is Observation:
            return Observation(
                cluster="invoice-reconciliation",
                problem="Manual invoice reconciliation",
                customer_segment="Small businesses",
                source=payload["source"],
                source_url=str(payload["source_url"]),
                evidence_quote="I reconcile invoices manually every week",
                published_at=payload.get("published_at"),
                confidence=0.9,
            )
        if schema is ClusterAssignments:
            return ClusterAssignments(assignments=[])
        from product_hunt.schemas import Opportunity, RejectionReview, Score
        if schema is Opportunity:
            return Opportunity(cluster="invoice-reconciliation", problem="Manual invoice reconciliation", customer="Small businesses", score=Score(demand=10, frequency=8, severity=8, payment=10, gap=8, reach=10, feasibility=8, recurring=5, interests=5), review=RejectionReview())
        return schema()


def test_graph_produces_no_unreviewed_survivor():
    graph = build_graph(FakeLLM())
    result = graph.invoke({"run_id": "test", "documents": [{"source": "reddit", "source_url": "https://example.com", "text": "manual work", "published_at": "2026-12-19"}]})
    assert result["opportunities"] == []


def test_graph_skips_one_bad_document_and_keeps_processing():
    class PartiallyFailingLLM(FakeLLM):
        def structured(self, schema, system, payload):
            if schema is Observation and payload.get("source") == "bad":
                raise ValueError("invalid model response")
            return super().structured(schema, system, payload)

    graph = build_graph(PartiallyFailingLLM())
    result = graph.invoke({"run_id": "test", "documents": [
        {"source": "bad", "source_url": "https://bad.example", "text": "bad"},
        {"source": "good", "source_url": "https://good.example", "text": "manual work"},
    ]})
    assert len(result["observations"]) == 1
    assert result["observations"][0]["source"] == "good"
    assert result["errors"]
