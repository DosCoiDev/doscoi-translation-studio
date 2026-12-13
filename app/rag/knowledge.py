from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from app.core.config import digest, file_digest, write_json
from app.backends.http import Transport
from app.core import input_policy


def pages(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        if path.stat().st_size>input_policy.MAX_PDF_BYTES:raise ValueError('PDF input size limit exceeded')
        from pypdf import PdfReader
        reader = PdfReader(path)
        if len(reader.pages)>1000:raise ValueError('PDF page limit exceeded')
        return [(i + 1, p.extract_text() or "") for i, p in enumerate(reader.pages)]
    if suffix not in {".txt", ".md", ".markdown", ".csv", ".json"}:
        raise ValueError("Unsupported knowledge document format")
    return [(None, input_policy.read_text(path))]


def local_embedding(text):
    """Offline signed character n-gram hash vectors, not a semantic neural model."""
    text = re.sub(r"\s+", " ", text.casefold())
    vector = [0.0] * 512
    for n in (2, 3, 4):
        for index in range(max(0, len(text) - n + 1)):
            raw = hashlib.blake2b(text[index:index + n].encode("utf-8"), digest_size=8).digest()
            vector[int.from_bytes(raw[:4], "little") % 512] += 1 if raw[4] & 1 else -1
    norm = math.sqrt(sum(x * x for x in vector)) or 1
    return [x / norm for x in vector]


class KnowledgeBase:
    def __init__(self, project):
        self.project = project
        self.settings = project.data["rag"]
        self.path = project.state / "knowledge.json"
        self.index = None

    def signature(self):
        settings = dict(self.settings)
        settings.pop("top_k", None)
        settings.pop("threshold", None)
        settings["documents"] = [{**d, "sha256": file_digest(self.project.resolve(d["path"]))}
                                 for d in settings["documents"] if d.get("enabled", True)]
        return digest(settings)

    def embed(self, texts):
        if self.settings["embedding_model"] == "local-hash-512":
            return [local_embedding(text) for text in texts]
        # Neural embeddings are explicitly local; never upload a knowledge base by accident.
        http = Transport(self.settings["embedding_endpoint"], timeout=180)
        data = http.call("/api/embed", {"model": self.settings["embedding_model"], "input": texts, "truncate": False})
        vectors = data["embeddings"]
        if len(vectors) != len(texts):
            raise ValueError("Embedding count mismatch")
        result = []
        for vector in vectors:
            if not vector or any(not isinstance(x, (float, int)) or not math.isfinite(x) for x in vector):
                raise ValueError("Invalid embedding vector")
            norm = math.sqrt(sum(x*x for x in vector)) or 1
            result.append([x / norm for x in vector])
        return result

    def rebuild(self):
        from app.storage.database import Store
        from app.core.revalidation import claim_state
        from app.vendor.brigand.local_runtime import StateLock
        with StateLock(self.project.state):
            if (self.project.state/'studio.sqlite3').is_file():
                existing=Store(self.project.state,read_only=True)
                try:
                    owner=existing.meta('owner_project_id',None);ident=self.project.data.get('project_id','')
                    if owner is not None and owner!=ident:raise ValueError('State folder belongs to another project')
                    if owner is None and ident and existing.rows():raise ValueError('Legacy state requires an explicit independent import')
                finally:existing.close()
            store=Store(self.project.state)
            try:claim_state(self.project,store)
            finally:store.close()
            return self._rebuild()

    def _rebuild(self):
        chunks = []
        size, overlap = self.settings["chunk_size"], self.settings["chunk_overlap"]
        if not 0 <= overlap < size:
            raise ValueError("Invalid chunk overlap")
        for doc in self.settings["documents"]:
            if not doc.get("enabled", True):
                continue
            from app.core.input_policy import evaluation_only
            if evaluation_only(doc['path']):raise ValueError('Evaluation-only assets cannot enter RAG')
            for page, text in pages(self.project.resolve(doc["path"])):
                for offset in range(0, len(text), size - overlap):
                    chunk = text[offset:offset + size]
                    if chunk.strip():
                        if len(chunks)>=20000:raise ValueError('RAG chunk limit exceeded')
                        chunks.append({"id": digest([doc["path"], page, offset, chunk])[:20],
                                       "document": doc["path"], "page": page, "offset": offset,
                                       "text": chunk, "priority": float(doc.get("priority", 1))})
        if not chunks:
            raise ValueError("No extractable text. Scanned PDFs require OCR (not included).")
        for start in range(0, len(chunks), 16):
            group = chunks[start:start + 16]
            for chunk, vector in zip(group, self.embed([c["text"] for c in group])):
                chunk["vector"] = vector
        self.index = {"signature": self.signature(), "chunks": chunks, "embedding_model": self.settings["embedding_model"]}
        write_json(self.path, self.index)
        return {"chunks": len(chunks), "documents": len({c["document"] for c in chunks}),
                "embedding_model": self.settings["embedding_model"]}

    def search(self, text):
        if not self.settings["enabled"]:
            return []
        if self.index is None:
            if not self.path.exists():
                raise ValueError("Knowledge index missing. Rebuild it first.")
            self.index = json.loads(self.path.read_text(encoding="utf-8"))
        if self.index["signature"] != self.signature():
            raise ValueError("Knowledge documents/settings changed. Rebuild the index.")
        query = self.embed([text])[0]
        hits = []
        for chunk in self.index["chunks"]:
            if len(query) != len(chunk["vector"]):
                raise ValueError("Embedding dimensions changed. Rebuild the index.")
            score = sum(a * b for a, b in zip(query, chunk["vector"]))
            if score >= self.settings["threshold"]:
                hits.append({**{k: v for k, v in chunk.items() if k != "vector"}, "similarity": score,
                             "rank_score": score * max(0.0, chunk["priority"])})
        return sorted(hits, key=lambda c: c["rank_score"], reverse=True)[:self.settings["top_k"]]
