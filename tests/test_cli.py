from types import SimpleNamespace

from tgpt.__main__ import _read_symbols


def test_typed_symbols_override_file(tmp_path):
    f = tmp_path / "s.txt"
    f.write_text("# comment\nNSE:A-EQ\nNSE:B-EQ  # inline\n")
    assert _read_symbols(SimpleNamespace(symbols=["NSE:SBIN-EQ"], symbols_file=str(f))) == ["NSE:SBIN-EQ"]
    assert _read_symbols(SimpleNamespace(symbols=None, symbols_file=str(f))) == ["NSE:A-EQ", "NSE:B-EQ"]
