from qqbl.installer import PYPI_INDEXES, _pypi_indexes


def test_default_package_indexes_try_mirror_before_official(monkeypatch):
    monkeypatch.delenv("QQBOTS_LAUNCHER_PYPI_INDEX", raising=False)
    indexes = _pypi_indexes()
    assert indexes[0] == "https://pypi.tuna.tsinghua.edu.cn/simple"
    assert indexes[-1] == "https://pypi.org/simple"
    assert indexes == list(PYPI_INDEXES)


def test_package_index_override_is_first_and_not_duplicated(monkeypatch):
    monkeypatch.setenv("QQBOTS_LAUNCHER_PYPI_INDEX", "https://mirror.example/simple")
    indexes = _pypi_indexes()
    assert indexes[0] == "https://mirror.example/simple"
    assert indexes.count("https://pypi.org/simple") == 1
    monkeypatch.setenv("QQBOTS_LAUNCHER_PYPI_INDEX", "not-a-url")
    assert _pypi_indexes() == list(PYPI_INDEXES)
