import io

from pypdf import PdfWriter

from tgpt.books.catalog import Catalog
from tgpt.books.files import download_pending, index_local_folder
from tgpt.books.finder import find
from tgpt.books.models import BookRecord
from tgpt.books.relevance import score
from tgpt.books.sources import arxiv, dspace, gutenberg

ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2401.01234v2</id>
    <published>2024-01-03T00:00:00Z</published>
    <title>Momentum and Mean Reversion in
      Intraday Trading</title>
    <summary>We study algorithmic trading strategies on the order book.</summary>
    <author><name>A. Author</name></author>
    <author><name>B. Author</name></author>
    <link href="http://arxiv.org/abs/2401.01234v2" rel="alternate" type="text/html"/>
    <link title="pdf" href="http://arxiv.org/pdf/2401.01234v2" rel="related" type="application/pdf"/>
    <category term="q-fin.TR"/>
  </entry>
</feed>"""


def test_arxiv_parse_and_query():
    recs = arxiv.parse_feed(ATOM)
    assert len(recs) == 1
    r = recs[0]
    assert r.source_id == "2401.01234v2" and r.year == "2024"
    assert r.title == "Momentum and Mean Reversion in Intraday Trading"
    assert r.file_url == "https://export.arxiv.org/pdf/2401.01234v2.pdf"
    assert r.authors == ["A. Author", "B. Author"]
    q = arxiv.build_query(["momentum", "order book"], ["q-fin.TR"])
    assert q == '(cat:q-fin.TR) AND (all:momentum OR all:"order book")'


CSV = (
    "Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n"
    '101,Text,2005-01-01,Speculation on the Stock Exchanges,en,"Doe, J.",Stock exchanges; Speculation,HG,Economics\n'
    "102,Text,2005-01-01,A Garden Diary,en,Roe,Gardening,SB,\n"
    "103,Sound,2005-01-01,Wall Street Audio,en,X,Stock exchanges,HG,\n"
    "104,Text,2005-01-01,La Bourse,fr,Y,Stock exchanges,HG,\n"
)


def test_gutenberg_catalog_parse():
    recs = gutenberg.parse_catalog(CSV, ["stock exchange", "speculation"])
    assert [r.source_id for r in recs] == ["101"]  # skips non-matching, audio, and non-English
    r = recs[0]
    assert r.fmt == "txt" and r.file_url == "https://www.gutenberg.org/ebooks/101.txt.utf-8"
    assert "Speculation" in r.subjects and r.authors == ["Doe, J."]


def test_gutenberg_catalog_cached(tmp_path):
    import gzip

    class S:
        calls = 0

        def get(self, url, timeout):
            S.calls += 1
            return FakeResp(gzip.compress(CSV.encode()))

    assert len(gutenberg.search(["speculation"], tmp_path, session=S())) == 1
    assert len(gutenberg.search(["speculation"], tmp_path, session=S())) == 1
    assert S.calls == 1  # second search uses the 7-day cache


def test_polite_http():
    import pytest

    from tgpt.books.http import SourceRefused, check, make_session

    assert "trading-gpt-research" in make_session().headers["User-Agent"]
    with pytest.raises(SourceRefused):
        check(FakeResp(b"", 403), "oapen")
    assert arxiv.polite_pdf_url("http://arxiv.org/pdf/1.pdf") == "https://export.arxiv.org/pdf/1.pdf"


def test_dspace_parse():
    items = [{
        "handle": "20.500.12657/1", "name": "fallback",
        "metadata": [
            {"key": "dc.title", "value": "Financial Markets and Trading"},
            {"key": "dc.contributor.author", "value": "Doe, J."},
            {"key": "dc.date.issued", "value": "2020"},
            {"key": "dc.rights", "value": "CC BY 4.0"},
            {"key": "dc.subject.other", "value": "derivatives"},
        ],
        "bitstreams": [
            {"mimeType": "image/jpeg", "retrieveLink": "/rest/bitstreams/a/retrieve", "bundleName": "THUMBNAIL"},
            {"mimeType": "application/pdf", "retrieveLink": "/rest/bitstreams/b/retrieve", "bundleName": "ORIGINAL"},
        ],
    }]
    r = dspace.parse_items(items, "oapen")[0]
    assert r.title == "Financial Markets and Trading" and r.license == "CC BY 4.0"
    assert r.file_url == "https://library.oapen.org/rest/bitstreams/b/retrieve"
    assert r.landing_url == "https://library.oapen.org/handle/20.500.12657/1"


def test_relevance_separates_markets_from_trade_policy():
    good = BookRecord("x", "1", "Technical Analysis of the Stock Market", subjects=["trading"])
    bad = BookRecord("x", "2", "International Trade Policy and Tariff Wars", abstract="free trade agreements")
    assert score(good) >= 3 > score(bad)


def _pdf_bytes() -> bytes:
    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


class FakeResp:
    def __init__(self, body: bytes, status_code: int = 200):
        self.body = body
        self.content = body
        self.status_code = status_code

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield self.body


class FakeSession:
    def __init__(self, routes):
        self.routes = routes

    def get(self, url, **kw):
        return FakeResp(self.routes[url])


def test_find_download_dedupe_and_reject_html(tmp_path):
    cat = Catalog(tmp_path / "c.sqlite")
    pdf = _pdf_bytes()
    recs = [
        BookRecord("arxiv", "1", "Algorithmic Trading with Options", file_url="https://a.org/1.pdf"),
        BookRecord("oapen", "2", "Stock Market Trading Volatility", file_url="https://b.org/2.pdf"),  # same bytes
        BookRecord("oapen", "3", "Trading Derivatives Portfolio", file_url="https://b.org/3.pdf"),    # HTML page
        BookRecord("doab", "4", "Options Trading Volatility"),                                         # no file
        BookRecord("arxiv", "5", "Trade Policy and Tariffs", file_url="https://a.org/5.pdf"),          # irrelevant
    ]
    report = find(cat, sources=["fake"], searchers={"fake": lambda: recs}, progress=lambda *_: None)
    assert report["fake"] == {"found": 5, "relevant": 4, "new": 4}
    # running again adds nothing new
    assert find(cat, sources=["fake"], searchers={"fake": lambda: recs}, progress=lambda *_: None)["fake"]["new"] == 0

    routes = {"https://a.org/1.pdf": pdf, "https://b.org/2.pdf": pdf, "https://b.org/3.pdf": b"<html>login</html>"}
    stats = download_pending(cat, tmp_path / "files", per_host_delay=0,
                             session_factory=lambda: FakeSession(routes), progress=lambda *_: None)
    assert stats == {"downloaded": 1, "duplicate": 1, "failed": 1}
    counts = cat.counts()
    assert counts["no_file"] == 1 and counts["downloaded"] == 1
    assert len(list((tmp_path / "files").rglob("*.pdf"))) == 1
    assert not list((tmp_path / "files").rglob("*.part"))


def test_index_local_folder(tmp_path):
    folder = tmp_path / "mybooks"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.pdf").write_bytes(_pdf_bytes())
    (folder / "sub" / "copy.pdf").write_bytes(_pdf_bytes())  # identical file
    cat = Catalog(tmp_path / "c.sqlite")
    stats = index_local_folder(cat, folder, progress=lambda *_: None)
    assert stats == {"indexed": 1, "duplicate": 1}
    row = cat.rows("indexed")[0]
    assert row["pages"] == 1 and row["has_text"] == 0  # blank page = flagged for OCR


def test_openlibrary_keeps_only_public_and_picks_file():
    from tgpt.books.sources import openlibrary

    payload = {"docs": [
        {"key": "/works/OL1W", "title": "Studies in Tape Reading", "author_name": ["Rollo Tape"],
         "first_publish_year": 1910, "ia": ["studiesintaperea00tape"], "ebook_access": "public",
         "subject": ["Stock exchanges", "Speculation"]},
        {"key": "/works/OL2W", "title": "Modern Options Book", "ia": ["modernopt0000x"],
         "ebook_access": "borrowable"},
        {"key": "/works/OL3W", "title": "No scan", "ebook_access": "public"},
    ]}
    docs = openlibrary.parse_search(payload)
    assert [d["key"] for d in docs] == ["/works/OL1W"]

    meta = {"metadata": {}, "files": [
        {"name": "studiesintaperea00tape_djvu.txt", "format": "DjVuTXT"},
        {"name": "studiesintaperea00tape.pdf", "format": "Text PDF"},
    ]}
    assert openlibrary.pick_file(meta) == ("studiesintaperea00tape.pdf", "pdf")
    assert openlibrary.pick_file({"metadata": {"access-restricted-item": "true"}, "files": meta["files"]}) is None
    assert openlibrary.pick_file({"metadata": {}, "files": [meta["files"][0]]}) == (
        "studiesintaperea00tape_djvu.txt", "txt")

    rec = openlibrary.to_record(docs[0], "studiesintaperea00tape", ("studiesintaperea00tape.pdf", "pdf"))
    assert rec.file_url == "https://archive.org/download/studiesintaperea00tape/studiesintaperea00tape.pdf"
    assert rec.year == "1910" and rec.source == "openlibrary"


def test_openlibrary_search_flow():
    from tgpt.books.sources import openlibrary

    class J:
        def __init__(self, data):
            self.data, self.status_code = data, 200

        def json(self):
            return self.data

        def raise_for_status(self):
            pass

    class S:
        def __init__(self):
            self.urls = []

        def get(self, url, params=None, timeout=None):
            self.urls.append(url)
            if "search.json" in url:
                assert "ebook_access:public" in params["q"]
                return J({"docs": [{"key": "/works/OL1W", "title": "Speculation", "ia": ["spec00"],
                                    "ebook_access": "public"}]})
            return J({"metadata": {}, "files": [{"name": "spec00.pdf", "format": "Text PDF"}]})

    s = S()
    recs = openlibrary.search(["speculation"], session=s, delay=0, pages_per_term=1)
    assert len(recs) == 1 and recs[0].file_url.endswith("/spec00/spec00.pdf")
    assert any("archive.org/metadata/spec00" in u for u in s.urls)
