"""Additional synthetic intent groups. Never imported by retrieval or the generator."""

from experiments.workbench.orchard_labels import Case

INTENTS = (
    ("synonym", "en", Case("lantern intensity", "Workshop", "720 lumens")),
    ("synonym", "zh", Case("灯笼亮度", "标识", "720流明")),
    ("shared name", "en", Case("Atlas west opening", "Atlas", "dawn")),
    ("shared name", "ja", Case("アトラス東の開場", "地図", "正午")),
    ("missing unit", "en", Case("pipe length in meters", reason="unspecified unit")),
    ("missing unit", "zh", Case("管道长度是多少米", reason="unspecified unit")),
    (
        "pages",
        "en",
        Case("roof material and ramp slope", "Plans", "zinc", 1, additional=(("6%", 2),)),
    ),
    ("attributes", "zh", Case("灯笼亮度和重量", "标识", "720流明", additional=(("85克", None),))),
    ("attributes", "ja", Case("照明の色と価格", "価格表", "白色", additional=(("80円", None),))),
    ("cross language", "mixed", Case("Atlas 西側の営業時間", "Atlas", "dawn")),
    ("unknown", "en", Case("lantern resale value", reason="no valuation")),
    ("unknown", "ja", Case("照明の耐用年数", reason="absent property")),
)
