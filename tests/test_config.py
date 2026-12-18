from mlf.config import load_config


def test_load_config_reads_jade_dragon():
    cfg = load_config()
    assert len(cfg["mountains"]) == 1
    m = cfg["mountains"][0]
    assert m["id"] == "jade-dragon"
    assert m["name"] == "玉龙雪山"
    assert m["latitude"] == 27.10
    assert m["longitude"] == 100.18
    assert m["summitElevationM"] == 5596
    assert m["timezone"] == "Asia/Shanghai"
    assert m["ecmwf"]["model"] == "ecmwf_ifs025"
    assert m["ecmwf"]["elevations"] == [2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500, 5596]
    assert m["mountainForecast"]["elevations"] == [2000, 3000, 4000, 5000, 5596]
    assert m["mountainForecast"]["slug"] == "Jade-Dragon-Snow-Mountain"
    assert m["astronomy"] == {
        "moonMinAltitudeDeg": 10,
        "sunMaxAltitudeDeg": -6,
        "moonMinIlluminationPct": 60,
    }
