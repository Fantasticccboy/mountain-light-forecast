from mlf.config import load_config


def test_load_config_reads_jade_dragon_and_meili():
    cfg = load_config()
    assert [m["id"] for m in cfg["mountains"]] == ["jade-dragon", "meili"]

    jade = cfg["mountains"][0]
    assert jade["name"] == "玉龙雪山"
    assert jade["latitude"] == 27.10
    assert jade["longitude"] == 100.18
    assert jade["summitElevationM"] == 5596
    assert jade["timezone"] == "Asia/Shanghai"
    assert jade["ecmwf"]["model"] == "ecmwf_ifs025"
    assert jade["ecmwf"]["elevations"] == [2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500, 5596]
    assert jade["mountainForecast"]["elevations"] == [2000, 3000, 4000, 5000, 5596]
    assert jade["mountainForecast"]["slug"] == "Jade-Dragon-Snow-Mountain"

    meili = cfg["mountains"][1]
    assert meili["name"] == "梅里雪山"
    assert meili["latitude"] == 28.438
    assert meili["longitude"] == 98.683
    assert meili["summitElevationM"] == 6740
    assert meili["timezone"] == "Asia/Shanghai"
    assert meili["ecmwf"]["elevations"] == [2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500, 6000, 6500, 6740]
    assert meili["mountainForecast"]["slug"] == "Kawagebo"
    assert meili["mountainForecast"]["elevations"] == [2000, 3000, 4000, 5000, 6000, 6740]
