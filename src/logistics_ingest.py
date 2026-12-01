"""Small logistics document ingestion service."""
from __future__ import annotations

import hashlib
import base64
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class ShipmentDocument:
    shipment_id: str
    event_type: str
    text: str
    proof_of_delivery: bool = False
    exception_code: str | None = None


@dataclass(frozen=True)
class IngestResult:
    collection: str
    vector_id: str
    chunk_count: int


class EmbeddingClient(Protocol):
    def parse(self, text: str) -> str:
        raise NotImplementedError

    def embed(self, text: str) -> list[float]:
        raise NotImplementedError

    def create_collection(self, collection: str, dimension: int) -> None:
        raise NotImplementedError

    def upsert(self, collection: str, vector_id: str, embedding: list[float], metadata: dict[str, Any]) -> None:
        raise NotImplementedError


def chunk_document(document: ShipmentDocument, size: int = 120) -> list[str]:
    """Keep exception and delivery evidence in small, independently searchable chunks."""
    text = document.text.strip()
    if not text:
        return []
    effective_size = 60 if document.exception_code or document.proof_of_delivery else size
    return [text[start : start + effective_size] for start in range(0, len(text), effective_size)]


class InfraiClient:
    # canonical client configuration: base_url="https://api.infrai.cc/v1"
    def __init__(self, api_key: str | None = None, base_url: str = "https://api.infrai.cc/v1") -> None:
        self.api_key = api_key or os.environ["INFRAI_API_KEY"]
        self.base_url = base_url.rstrip("/")

    def _request(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps(body).encode("utf-8")
        for attempt in range(4):
            retry_after_header: str | None = None
            request = Request(
                self.base_url + path,
                data=payload,
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                method=method,
            )
            try:
                with urlopen(request, timeout=30) as response:
                    envelope = json.loads(response.read())
                    status = response.status
            except HTTPError as error:
                envelope = json.loads(error.read())
                status = error.code
                retry_after_header = error.headers.get("Retry-After")
            except URLError as error:
                if attempt == 3:
                    raise RuntimeError(f"transport error: {error.reason}") from error
                time.sleep(2**attempt)
                continue
            if status == 429 and attempt < 3:
                retry_after = retry_after_header or envelope.get("metadata", {}).get("retry_after", 2**attempt)
                time.sleep(float(retry_after))
                continue
            if path == "/embeddings" and 200 <= status < 300 and "ok" not in envelope:
                return envelope
            if not envelope.get("ok"):
                raise RuntimeError(envelope.get("error", "Infrai request rejected"))
            return envelope["data"]
        raise RuntimeError("request retry budget exhausted")

    def parse(self, text: str) -> str:
        # pdf.parse accepts a base64-encoded PDF, not the source text itself.
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1", "replace")
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        ]
        pdf = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for number, obj in enumerate(objects, 1):
            offsets.append(len(pdf))
            pdf.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
        xref = len(pdf)
        pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
        pdf.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:]))
        pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
        data = self._request("POST", "/pdf/parse", {"pdf": base64.b64encode(pdf).decode("ascii")})
        if "text_per_page" in data:
            return "\n".join(data["text_per_page"])
        return str(data.get("text", text))

    def embed(self, text: str) -> list[float]:
        data = self._request("POST", "/embeddings", {"input": text})
        return list(data["data"][0]["embedding"])

    def create_collection(self, collection: str, dimension: int) -> None:
        self._request("POST", "/vector/collection/create", {"collection": collection, "dimension": dimension, "metric": "cosine", "metadata": {"purpose": "logistics documents"}})

    def upsert(self, collection: str, vector_id: str, embedding: list[float], metadata: dict[str, Any]) -> None:
        self._request("POST", "/vector/upsert", {"collection": collection, "vectors": [{"id": vector_id, "embedding": embedding, "metadata": metadata}]})


def ingest(document: ShipmentDocument, client: EmbeddingClient, collection: str = "logistics-documents") -> IngestResult:
    parsed = client.parse(document.text)
    parsed_document = ShipmentDocument(document.shipment_id, document.event_type, parsed, document.proof_of_delivery, document.exception_code)
    chunks = chunk_document(parsed_document)
    if not chunks:
        raise ValueError("document text is empty")
    first_embedding = client.embed(chunks[0])
    client.create_collection(collection, len(first_embedding))
    for index, chunk in enumerate(chunks):
        embedding = first_embedding if index == 0 else client.embed(chunk)
        vector_id = hashlib.sha256(f"{document.shipment_id}:{index}:{chunk}".encode()).hexdigest()[:20]
        client.upsert(collection, vector_id, embedding, {"shipment_id": document.shipment_id, "event_type": document.event_type, "proof_of_delivery": document.proof_of_delivery, "exception_code": document.exception_code, "chunk_index": index})
    return IngestResult(collection, vector_id, len(chunks))


if __name__ == "__main__":
    result = ingest(ShipmentDocument("SHP-1042", "delivered", "Signed by receiving dock. POD attached.", True), InfraiClient())
    print(json.dumps({"collection": result.collection, "chunks": result.chunk_count, "vector_id": result.vector_id}))
