import xml.etree.ElementTree as ET

from paper_cli.fulltext import outline, parse_jats, select_sections, truncate_sections
from paper_cli.sources import clinicaltrials, crossref, europepmc, openalex, pubmed
from paper_cli.textutil import expand_pages, reconstruct_abstract

PUBMED_XML = """
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>123456</PMID>
      <Article>
        <ArticleTitle>A test article</ArticleTitle>
        <Abstract><AbstractText Label="BACKGROUND">First part.</AbstractText>
          <AbstractText>Second part.</AbstractText></Abstract>
        <AuthorList>
          <Author><LastName>Doe</LastName><ForeName>Jane</ForeName></Author>
          <Author><CollectiveName>Consortium X</CollectiveName></Author>
        </AuthorList>
        <Journal>
          <Title>Journal of Tests</Title><ISOAbbreviation>J Test</ISOAbbreviation>
          <JournalIssue><Volume>12</Volume><Issue>3</Issue>
            <PubDate><Year>2021</Year><Month>Feb</Month><Day>03</Day></PubDate>
          </JournalIssue>
        </Journal>
        <ELocationID EIdType="doi">10.1000/TEST</ELocationID>
        <Pagination><MedlinePgn>101-8</MedlinePgn></Pagination>
        <PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
      </Article>
    </MedlineCitation>
    <PubmedData><ArticleIdList><ArticleId IdType="pmc">PMC999</ArticleId></ArticleIdList></PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""


def test_pubmed_parse():
    root = ET.fromstring(PUBMED_XML)
    paper = pubmed.parse_article(root.find(".//PubmedArticle"))
    assert paper is not None
    assert paper.ids == {"pmid": "123456", "doi": "10.1000/test", "pmcid": "PMC999"}
    assert paper.title == "A test article"
    assert paper.authors == ["Doe, Jane", "Consortium X"]
    assert "BACKGROUND: First part." in paper.abstract
    assert paper.journal == "Journal of Tests"
    assert (paper.year, paper.date) == (2021, "2021-02-03")
    assert paper.pages == "101–108"
    assert paper.oa is True


EPMC_ITEM = {
    "id": "123456", "source": "MED", "pmid": "123456", "pmcid": "PMC999",
    "doi": "10.1000/test", "title": "A test article",
    "authorString": "Doe J, Roe R.",
    "authorList": {"author": [{"lastName": "Doe", "firstName": "Jane"},
                              {"lastName": "Roe", "firstName": "Richard"}]},
    "journalInfo": {"journal": {"title": "Journal of Tests"}},
    "pubYear": "2021", "firstPublicationDate": "2021-02-03",
    "abstractText": "An abstract.", "isOpenAccess": "Y", "citedByCount": 7,
    "pubTypeList": {"pubType": ["review"]},
    "fullTextUrlList": {"fullTextUrl": [
        {"documentStyle": "pdf", "url": "https://example.org/x.pdf"}]},
}


def test_europepmc_parse():
    paper = europepmc.parse_item(EPMC_ITEM)
    assert paper is not None
    assert paper.ids["pmid"] == "123456"
    assert paper.authors == ["Doe, Jane", "Roe, Richard"]
    assert paper.type == "review"
    assert paper.citations == 7
    assert paper.pdf_url == "https://example.org/x.pdf"
    assert paper.extra["epmc_source"] == "MED"


def test_openalex_abstract_and_parse():
    work = {
        "id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/x",
        "title": "OpenAlex paper", "publication_year": 2022,
        "ids": {"openalex": "https://openalex.org/W1", "pmid": "https://pubmed.ncbi.nlm.nih.gov/9",
                "pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9"},
        "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
        "abstract_inverted_index": {"Hello": [0], "world": [1]},
        "open_access": {"is_oa": True, "oa_status": "gold"},
        "primary_location": {"source": {"display_name": "Journal"}},
        "best_oa_location": {"pdf_url": "https://example.org/p.pdf"},
        "cited_by_count": 4, "referenced_works": ["W2"], "related_works": ["W3"],
        "biblio": {"volume": "1", "issue": "2", "first_page": "3", "last_page": "4"},
    }
    paper = openalex.parse_work(work)
    assert paper is not None
    assert paper.ids["pmcid"] == "PMC9"
    assert paper.abstract == "Hello world"
    assert paper.pdf_url == "https://example.org/p.pdf"
    assert paper.pages == "3-4"


def test_crossref_parse():
    item = {
        "DOI": "10.1/X", "title": ["Crossref paper"],
        "author": [{"given": "Grace", "family": "Hopper"}],
        "container-title": ["Journal"], "published": {"date-parts": [[2020, 5, 2]]},
        "type": "journal-article", "is-referenced-by-count": 12,
        "reference-count": 3, "URL": "https://doi.org/10.1/x",
        "link": [{"content-type": "application/pdf", "URL": "https://example.org/c.pdf"}],
    }
    paper = crossref.parse_item(item)
    assert paper is not None
    assert paper.ids["doi"] == "10.1/x"
    assert paper.authors == ["Grace Hopper"]
    assert paper.date == "2020-05-02"
    assert paper.pdf_url == "https://example.org/c.pdf"


def test_ctgov_summary():
    study = {"protocolSection": {
        "identificationModule": {"nctId": "NCT1", "briefTitle": "Trial"},
        "statusModule": {"overallStatus": "RECRUITING", "startDateStruct": {"date": "2024-01"}},
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Sponsor"}},
        "conditionsModule": {"conditions": ["Melanoma"]},
        "designModule": {"phases": ["PHASE2"], "studyType": "INTERVENTIONAL",
                         "enrollmentInfo": {"count": 40}},
        "armsInterventionsModule": {"interventions": [{"type": "DRUG", "name": "X"}]},
    }}
    row = clinicaltrials.parse_summary(study)
    assert row["nct"] == "NCT1"
    assert row["phases"] == ["PHASE2"]
    assert row["interventions"] == ["DRUG: X"]
    assert row["enrollment"] == 40


JATS = """
<article>
  <front><article-meta>
    <title-group><article-title>Full title</article-title></title-group>
    <abstract><p>Abstract text.</p></abstract>
    <permissions><license license-type="cc-by">Long license text</license></permissions>
  </article-meta></front>
  <body>
    <sec><title>Introduction</title><p>Intro text.</p>
      <sec><title>Background</title><p>Background text.</p></sec>
    </sec>
    <sec><title>Methods</title><p>Methods text.</p></sec>
  </body>
  <back><ref-list><ref><label>1</label><mixed-citation>Reference text.</mixed-citation></ref></ref-list></back>
</article>
"""


def test_jats_sections_and_selection():
    parsed = parse_jats(JATS)
    assert parsed["title"] == "Full title"
    assert parsed["license"] == "cc-by"
    sections = parsed["sections"]
    assert [s["path"] for s in sections] == ["0", "1", "1.1", "2"]
    assert [s["heading"] for s in sections][1:] == ["Introduction", "Background", "Methods"]
    assert [s["path"] for s in select_sections(sections, "1")] == ["1", "1.1"]
    assert [s["path"] for s in select_sections(sections, "methods")] == ["2"]
    clipped, truncated = truncate_sections(sections, 10)
    assert truncated is True
    assert sum(len(s["text"]) for s in clipped) <= 10
    assert outline(sections)[0]["path"] == "0"


def test_expand_pages():
    assert expand_pages("436-44") == "436–444"
    assert expand_pages("269-80") == "269–280"
    assert expand_pages("123") == "123"


def test_reconstruct_abstract():
    assert reconstruct_abstract({"a": [1], "b": [0]}) == "b a"


def test_html_sections_dedupe_and_renumber():
    from paper_cli.textutil import html_to_sections

    document = """
    <html><body><article>
      <h1>A Test Paper</h1>
      <p>Alice and Bob</p>
      <h2>Abstract</h2>
      <p>This is the abstract text that is long enough to be recognized as an abstract section by the parser.</p>
      <h2>Abstract</h2>
      <p>This is the abstract text that is long enough to be recognized as an abstract section by the parser.</p>
      <h2>1 Introduction</h2>
      <p>Intro text.</p>
      <h3>1.1 Background</h3>
      <p>Background text.</p>
      <h2>2 Methods</h2>
      <p>Methods text.</p>
    </article></body></html>
    """
    sections = html_to_sections(document, title="A Test Paper")
    assert [s["path"] for s in sections] == ["0", "1", "1.1", "2"]
    assert [s["heading"] for s in sections] == ["Abstract", "Introduction", "Background", "Methods"]
    assert len([s for s in sections if s["heading"] == "Abstract"]) == 1
