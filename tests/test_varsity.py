from tgpt.books.sources import varsity

MODULE_P1 = """<html><body><nav><a href="https://zerodha.com/varsity/modules/">Modules</a></nav>
<a href="https://zerodha.com/varsity/chapter/background/">1. Background</a>
<a href="https://zerodha.com/varsity/chapter/chart-types/">2. Chart types</a>
<a href="https://zerodha.com/varsity/chapter/background/">again</a>
<a href="https://zerodha.com/varsity/module/technical-analysis/page/2/">next</a>
</body></html>"""
MODULE_P2 = "<a href='/varsity/chapter/support-resistance'>3. S&R</a>"

ARTICLE = " ".join(["A bullish marubozu has no upper or lower shadow and signals strong buying."] * 20)


def chapter_html(title: str) -> str:
    return f"""<html><head><title>{title}</title></head><body>
<header><nav>Home | Modules | Videos</nav></header>
<article><h1>{title}</h1><div class="entry-content"><p>{ARTICLE}</p><p>{ARTICLE}</p>
<img src="chart.png"></div></article>
<div id="comments" class="comments-area"><h3>2,345 comments</h3><ol class="comment-list">
<li class="comment"><p>COMMENT-SPAM sir please explain again</p></li></ol></div>
<footer>Copyright Zerodha</footer></body></html>"""


def test_link_parsing():
    assert varsity.chapter_links(MODULE_P1) == [
        "https://zerodha.com/varsity/chapter/background/",
        "https://zerodha.com/varsity/chapter/chart-types/",
    ]
    assert varsity.page_links(MODULE_P1, "technical-analysis") == [
        "https://zerodha.com/varsity/module/technical-analysis/page/2/"]


def test_extract_text_drops_comments_and_menus():
    title, text = varsity.extract_text(chapter_html("Single candlestick patterns"))
    assert "marubozu" in text and "COMMENT-SPAM" not in text and "Home | Modules" not in text


class FakeSession:
    def __init__(self, pages):
        self.pages, self.calls = pages, 0

    def get(self, url, timeout=None):
        self.calls += 1

        class R:
            status_code = 200
            text = self.pages[url]

            def raise_for_status(self):
                pass

        return R()


def test_fetch_module_caches_and_writes(tmp_path):
    base = "https://zerodha.com/varsity"
    pages = {
        f"{base}/module/technical-analysis/": MODULE_P1,
        f"{base}/module/technical-analysis/page/2/": MODULE_P2,
        f"{base}/chapter/background/": chapter_html("Background"),
        f"{base}/chapter/chart-types/": chapter_html("Chart types"),
        f"{base}/chapter/support-resistance/": "<html><body>nothing here</body></html>",
    }
    sess = FakeSession(pages)
    f = varsity.Fetcher(cache_dir=tmp_path / "cache", session=sess, delay=0)
    res = varsity.fetch_module("technical-analysis", f, tmp_path / "out", progress=lambda *_: None)
    assert res.chapters == 2 and res.empty_chapters == [f"{base}/chapter/support-resistance/"]
    body = res.path.read_text(encoding="utf-8")
    assert "## Background" in body and "## Chart types" in body and "COMMENT-SPAM" not in body
    calls = sess.calls
    varsity.fetch_module("technical-analysis", f, tmp_path / "out", progress=lambda *_: None)
    assert sess.calls == calls  # second run served entirely from cache
