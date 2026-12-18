"""A translator that never calls the API (tests)."""

from localization.translator import Translator


def cyrillic_echo(item: dict) -> dict:
    return {"ru": f"Перевод: {item['text']}", "uk": f"Переклад: {item['text']}"}


class FakeTranslator(Translator):
    """``answer(item) -> {"ru": ..., "uk": ...}`` per item; every batch is recorded."""

    def __init__(self, answer=cyrillic_echo):
        super().__init__(client=object(), model="fake-model", effort="low")
        self.answer = answer
        self.calls: list[list[dict]] = []

    def _call(self, items):
        self.calls.append(items)
        return {item["id"]: {"id": item["id"], **self.answer(item)} for item in items}
