from paper_cli.formats import to_bibtex, to_csl_json, to_nbib, to_ris
from paper_cli.models import Paper


def sample():
    return Paper(
        ids={"pmid": "123", "doi": "10.1/x"},
        title="Deep learning",
        authors=["LeCun, Yann", "Bengio, Yoshua"],
        journal="Nature", year=2015, volume="521", issue="7553", pages="436–444",
        type="article",
        abstract="An abstract.", url="https://doi.org/10.1/x", source=["pubmed"],
    )


def test_bibtex():
    text = to_bibtex(sample())
    assert text.startswith("@article{lecun2015deep,")
    assert "author = {LeCun, Yann and Bengio, Yoshua}" in text
    assert "pages = {436--444}" in text
    assert "doi = {10.1/x}" in text


def test_ris():
    text = to_ris(sample())
    assert "TY  - JOUR" in text
    assert "AU  - LeCun, Yann" in text
    assert "SP  - 436" in text
    assert "EP  - 444" in text
    assert text.rstrip().endswith("ER  -")


def test_csl_json():
    data = to_csl_json(sample())
    assert data["type"] == "article-journal"
    assert data["author"][0] == {"family": "LeCun", "given": "Yann"}
    assert data["issued"]["date-parts"] == [[2015]]


def test_nbib():
    text = to_nbib(sample())
    assert "PMID- 123" in text
    assert "AU  - LeCun Y" in text
