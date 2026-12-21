"""F17: sumar el `count` de enlaces duplicados no pasa del tope por enlace (1e9)."""

from tests.test_graph_ops_pure import new, new_state, run


def test_duplicate_links_sum_is_clamped() -> None:
    st = new_state()
    link = {"tmp_id": "l", "source_id": "a", "target_id": "b", "_count": 1_000_000_000}
    run(
        st,
        (
            "add_entities",
            {"entities": [new("a", "rastro.Domain", "a.com"), new("b", "rastro.Domain", "b.com")]},
        ),
        ("add_links", {"links": [link]}),
        ("add_links", {"links": [{**link, "tmp_id": "l2"}]}),
        ("add_links", {"links": [{**link, "tmp_id": "l3"}]}),
    )
    (stored,) = st.links.values()
    assert stored["count"] == 1_000_000_000
