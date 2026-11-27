from zlib_compass import i18n


def test_translate_known_and_unknown():
    assert i18n.translate("Arts") == "艺术"
    assert i18n.translate("Astronomy") == "天文学"
    assert i18n.translate("Some Unknown Category") == ""


def test_full_category_dataset_covers_nested_names():
    assert i18n.translate("Phonetics and Phonology") == "语音学与音系学"
    assert i18n.translate("Water Treatment") == "水处理"
    assert i18n.translate("LGBTQIA+") == "LGBTQIA+"


def test_language_normalization():
    assert i18n.translate_language("English") == "英语"
    assert i18n.translate_language("Traditional Chinese") == "繁体字"
    assert i18n.translate_language("英语") == "英语"
    assert i18n.translate_language("") == ""
