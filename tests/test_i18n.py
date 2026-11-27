from zlib_compass import i18n


def test_translate_known_and_unknown():
    assert i18n.translate("Arts") == "艺术"
    assert i18n.translate("Astronomy") == "天文学"
    assert i18n.translate("Some Unknown Category") == ""
