from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage
from vte.models import DocType


class FakeProvider:
    def __init__(self, truth_index: dict[str, Extraction]):
        self._truth = truth_index

    async def extract(self, doc: DocumentInput) -> Extraction:
        found = self._truth.get(doc.sha256)
        if found is not None:
            return found.model_copy(deep=True)
        return Extraction(doc_type=DocType.UNKNOWN, fields={})

    async def write_message(self, prompt: str) -> WrittenMessage:
        # The offline "rewrite": hand back the draft part of the message prompt unchanged.
        _, marker, draft = prompt.partition("--- DRAFT ---\n")
        return WrittenMessage(subject="Action needed on your vendor onboarding",
                              body=draft if marker else prompt)
