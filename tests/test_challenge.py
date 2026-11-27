from zlib_compass import challenge


def test_parse_challenge_from_real_page():
    from pathlib import Path
    html = Path(__file__).resolve().parents[1] / "fixtures" / "challenge.html"
    if html.exists():
        text = html.read_text(encoding="utf-8")
    else:
        text = ("const a0_0x2a54=['B43C0CE3E55CAD5CC5E35D6F5952748B831EF35D',"
                "'c_token=','array'];(function(a,b){}(a0_0x2a54,0x178));")
    params = challenge.parse_challenge(text)
    assert params is not None
    assert params["challenge"] == "B43C0CE3E55CAD5CC5E35D6F5952748B831EF35D"
    assert params["cookie_name"] == "c_token"


def test_solve_pow():
    params = {
        "challenge": "B43C0CE3E55CAD5CC5E35D6F5952748B831EF35D",
        "offset": 11,
        "target": (0xB0, 0x0B),
    }
    token = challenge.solve_pow(params)
    assert token == "B43C0CE3E55CAD5CC5E35D6F5952748B831EF35D58196"
