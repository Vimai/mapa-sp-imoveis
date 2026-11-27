from itbi import config


def test_paths():
    assert config.RAW_DIR.parent == config.DATA_DIR
    assert config.ITBI_PAGE_URL.startswith("https://")
