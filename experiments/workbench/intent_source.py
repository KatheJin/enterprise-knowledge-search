"""Additional fixed, generated inputs. No judgment access."""

from uuid import UUID

from eks.passages import Document
from experiments.workbench.orchard import Orchard


class IntentSource(Orchard):
    def __init__(self):
        self.docs = []
        for i, (name, text) in enumerate(
            [
                ("Workshop", "Lantern brightness is 720 lumens."),
                ("标识", "灯笼亮度为720流明。灯笼重量为85克。"),
                ("Atlas", "Atlas west opening is at dawn."),
                ("地図", "アトラス東の開場は正午です。"),
                ("Plans", "Roof material is zinc.\n\nRamp slope is 6%."),
                ("価格表", "照明の色は白色です。照明の価格は80円です。"),
                ("Survey", "Pipe length is 60. 管道长度为60。"),
            ],
            1,
        ):
            pages = None
            if "\n\n" in text:
                n = text.index("\n\n")
                pages = [
                    dict(unit="page", number=1, start=0, end=n),
                    dict(unit="page", number=2, start=n + 2, end=len(text)),
                ]
            self.docs.append(Document(UUID(int=i), UUID(int=800 + i), name, text, pages))
