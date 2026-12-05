import pytest

from paper_cli.errors import PaperError
from paper_cli.ids import canonical_id, parse_identifier


@pytest.mark.parametrize("raw,kind,value", [
    ("10.1038/nature14539", "doi", "10.1038/nature14539"),
    ("https://doi.org/10.1038/NATURE14539", "doi", "10.1038/nature14539"),
    ("PMID:26017442", "pmid", "26017442"),
    ("26017442", "pmid", "26017442"),
    ("PMC8371605", "pmcid", "PMC8371605"),
    ("pmc:8371605", "pmcid", "PMC8371605"),
    ("arXiv:1706.03762v5", "arxiv", "1706.03762v5"),
    ("hep-th/9901001", "arxiv", "hep-th/9901001"),
    ("https://arxiv.org/abs/1706.03762", "arxiv", "1706.03762"),
    ("W2919115771", "openalex", "W2919115771"),
    ("NCT04280705", "nct", "NCT04280705"),
    ("https://pubmed.ncbi.nlm.nih.gov/26017442/", "pmid", "26017442"),
    ("https://pmc.ncbi.nlm.nih.gov/articles/PMC8371605/", "pmcid", "PMC8371605"),
    ("https://clinicaltrials.gov/study/NCT04280705", "nct", "NCT04280705"),
])
def test_parse_identifier(raw, kind, value):
    ident = parse_identifier(raw)
    assert ident.kind == kind
    assert ident.value == value


def test_invalid_identifier():
    with pytest.raises(PaperError) as exc:
        parse_identifier("not-an-id")
    assert exc.value.type == "validation"


def test_canonical_prefers_pmid():
    assert canonical_id({"doi": "10.1/x", "pmid": "123"}) == "pmid:123"
    assert canonical_id({"doi": "10.1/X"}) == "doi:10.1/X"
