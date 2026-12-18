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


def test_meili_has_fixed_geographic_samples_with_provenance():
    meili = next(m for m in load_config()["mountains"] if m["id"] == "meili")
    samples = {sample["id"]: sample for sample in meili["samples"]}

    assert list(samples) == ["feilaisi", "kawagebo", "valley", "mountain_north", "mountain_south"]
    assert samples["feilaisi"]["latitude"] == 28.4412
    assert samples["feilaisi"]["longitude"] == 98.87618
    assert samples["feilaisi"]["elevationM"] == 3450
    assert samples["kawagebo"]["latitude"] == 28.438631
    assert samples["kawagebo"]["longitude"] == 98.684911
    assert samples["kawagebo"]["elevationM"] == 6740
    assert samples["valley"]["name"] == "明永河下游河谷候选点"
    assert samples["valley"]["latitude"] == 28.46
    assert samples["valley"]["longitude"] == 98.80
    assert samples["valley"]["elevationM"] == 2245
    assert samples["mountain_north"]["elevationM"] == 6509
    assert samples["mountain_south"]["elevationM"] == 6054
    for sample in samples.values():
        assert sample["coordinateSource"]
        assert sample["coordinateSourceUrl"].startswith("https://")
        assert sample["elevationSource"]
        assert sample["elevationSourceUrl"].startswith("https://")
