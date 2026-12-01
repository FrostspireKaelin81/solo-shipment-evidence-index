from logistics_ingest import ShipmentDocument, chunk_document, ingest
import json

import pytest

from logistics_ingest import InfraiClient


class FakeClient:
    def __init__(self):
        self.created = []
        self.upserts = []

    def parse(self, text):
        return text

    def embed(self, text):
        return [float(len(text)), 1.0]

    def create_collection(self, collection, dimension):
        self.created.append((collection, dimension))

    def upsert(self, collection, vector_id, embedding, metadata):
        self.upserts.append((collection, vector_id, embedding, metadata))


def test_exception_documents_use_finer_chunks_and_are_ingested():
    document = ShipmentDocument("SHP-7", "exception", "x" * 121, exception_code="DAMAGED")
    assert len(chunk_document(document)) == 3
    client = FakeClient()
    result = ingest(document, client)
    assert result.chunk_count == 3
    assert client.created == [("logistics-documents", 2)]
    assert all(item[3]["exception_code"] == "DAMAGED" for item in client.upserts)


@pytest.mark.parametrize("wrapped", [False, True])
def test_embeddings_accept_openai_and_wrapped_responses(monkeypatch, wrapped):
    payload = {"data": [{"embedding": [0.25, 0.75]}], "object": "list"}
    if wrapped:
        payload = {"ok": True, "data": payload}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return json.dumps(payload).encode()

    monkeypatch.setattr("logistics_ingest.urlopen", lambda *args, **kwargs: Response())
    assert InfraiClient(api_key="test").embed("evidence") == [0.25, 0.75]


def test_parse_uses_returned_pages_instead_of_source_text(monkeypatch):
    client = InfraiClient(api_key="test")
    monkeypatch.setattr(client, "_request", lambda *args: {"text_per_page": ["Page one", "Page two"]})
    assert client.parse("original") == "Page one\nPage two"
