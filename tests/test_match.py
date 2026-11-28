from agent.match import match_sku


def test_short_names_match_one_sku():
    assert match_sku("Amox-Clav 625")["sku_code"] == "PFL1002"
    assert match_sku("Iron folic")["sku_code"] == "PFL1104"
    assert match_sku("Monte-LC")["sku_code"] == "PFL1301"
    assert match_sku("Atorva 10")["sku_code"] == "PFL1501"


def test_strength_picks_between_strengths():
    assert match_sku("Atorva 10")["sku_code"] != match_sku("Atorvastatin 20 mg")["sku_code"]


def test_unknown_product_is_not_guessed():
    r = match_sku("Xyz 10")
    assert r["status"] == "none" and r["sku_code"] is None


def test_empty_name_is_not_a_match():
    assert match_sku("")["status"] == "none"


def test_ambiguous_name_is_not_guessed():
    r = match_sku("Atorvastatin")
    assert r["status"] == "ambiguous" and len(r["candidates"]) == 2
