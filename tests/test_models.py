from paper_cli.models import Paper, merge_records, sort_papers


def test_merge_same_doi_prefers_richest_fields():
    a = Paper(ids={"doi": "10.1/x"}, title="A paper", authors=["A One"],
              abstract="short", journal="J", year=2020, citations=3, source=["crossref"])
    b = Paper(ids={"doi": "10.1/x", "pmid": "123"}, title="A paper",
              authors=["A One", "B Two"], abstract="a much longer abstract",
              journal="Journal", year=2020, citations=30, oa=True, source=["pubmed"])
    merged = merge_records([a, b])
    assert len(merged) == 1
    paper = merged[0]
    assert paper.ids["pmid"] == "123"
    assert paper.abstract == "a much longer abstract"
    assert paper.authors == ["A One", "B Two"]
    assert paper.citations == 30
    assert paper.oa is True
    assert paper.source == ["crossref", "pubmed"]


def test_conflicting_doi_same_title_not_merged():
    a = Paper(ids={"doi": "10.1/a"}, title="Same title", year=2020, source=["crossref"])
    b = Paper(ids={"doi": "10.1/b"}, title="Same title", year=2020, source=["crossref"])
    merged = merge_records([a, b])
    assert len(merged) == 2


def test_title_year_merge_without_conflicting_ids():
    a = Paper(ids={"pmid": "1"}, title="A conserved title", year=2021, source=["pubmed"])
    b = Paper(ids={"openalex": "W1"}, title="A conserved title", year=2021, source=["openalex"])
    merged = merge_records([a, b])
    assert len(merged) == 1
    assert merged[0].ids["pmid"] == "1"
    assert merged[0].ids["openalex"] == "W1"


def test_sort_by_citations():
    a = Paper(ids={"doi": "10.1/a"}, title="a", citations=1, source=["x"])
    b = Paper(ids={"doi": "10.1/b"}, title="b", citations=10, source=["x"])
    assert [p.ids["doi"] for p in sort_papers([a, b], "citations")] == ["10.1/b", "10.1/a"]
