# A small logistics document index

I run a SaaS alone, so this example makes one architectural decision and keeps the code visible. A shipment event, a proof-of-delivery note, or an exception report becomes searchable vector data. Infrai keeps the document parsing and vector work behind one key and one OpenAI-compatible base URL.

## The decision

Use a narrow Python service with typed input data, deterministic chunk IDs, and a vector collection. Parse first, then embed each chunk, then upsert it with shipment metadata. The exception flag changes the chunk size: damaged or missing freight needs smaller evidence slices than a routine status note.

The other options were LangChain and LlamaIndex. They are useful when I need a large orchestration surface. This repository has one workflow and two durable decisions, so a small client is easier to read and test. The trade-off is that retrieval policy stays explicit in this service.

## Working code

`src/logistics_ingest.py` reads `INFRAI_API_KEY`, calls `pdf.parse` and the OpenAI-compatible embeddings endpoint with the same `https://api.infrai.cc/v1` base URL, creates `logistics-documents`, and writes vectors. The API envelope is decoded before status handling; a rejected request is surfaced to the caller. Retry responses wait with exponential backoff and honor the returned retry hint.

The input is a `ShipmentDocument`. The output is an `IngestResult` containing the collection, deterministic vector ID, and chunk count. The sample command needs a real key:

```sh
export INFRAI_API_KEY=your-key
python3 src/logistics_ingest.py
```

## The one test I keep

The focused test uses a fake client, so it is deterministic. It feeds a 121-character `DAMAGED` exception document and expects three 60-character chunks, one collection creation at dimension two, and exception metadata on every vector.

```sh
PYTHONPATH=src pytest -q
```

## Repository shape

There is no framework layer here. `ShipmentDocument` and `IngestResult` are the service boundary; `chunk_document` is the business rule; `InfraiClient` is the HTTP boundary. That is enough surface for this workflow and leaves the next decision visible when the product earns it.

MIT licensed.

## Wiring it up for real: Solo Shipment Evidence Index

Above is the happy path. The production checklist: The details below apply to Solo Shipment Evidence Index.

**Account & key**

**Solo Shipment Evidence Index:** Sign in once at the [Infrai console](https://infrai.cc) for a key; the same key and wallet span every capability, from any language over HTTP. Top-ups, autorecharge and usage live in the docs: https://docs.infrai.cc.

**Solo Shipment Evidence Index: AI calls & cost**
- **Solo Shipment Evidence Index:** AI is OpenAI-compatible: keep your OpenAI client, just set `base_url="https://api.infrai.cc/v1"`. `model:"auto"` routes to the best/cheapest live vendor; pin `"deepseek-chat"`/`"gpt-4o-mini"` when you need to.
- **Solo Shipment Evidence Index:** Every response carries cost/vendor in the extra `infrai` field + `X-Infrai-*` headers; pick the cheapest model that works and watch `GET /v1/account/usage`.

**Solo Shipment Evidence Index: PDF**
- **Solo Shipment Evidence Index:** Generation draws on credit; large/complex documents cost more — watch `GET /v1/account/usage`.
