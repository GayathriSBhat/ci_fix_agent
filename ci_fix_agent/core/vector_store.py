"""
vector_store.py — ChromaDB-backed vector store for CI error embeddings
"""

import json
import chromadb
from chromadb.utils import embedding_functions
from dataclasses import asdict
from typing import Optional
from rich.console import Console

from ci_fix_agent.core.error_extractor import ParsedLog

console = Console()

COLLECTION_NAME = "ci_errors"
EMBED_MODEL = "all-MiniLM-L6-v2"  # fast, good quality, runs locally


class CIVectorStore:
    def __init__(self, persist_dir: str = "./chroma_db"):
        self.client = chromadb.PersistentClient(path=persist_dir)
        self.embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=EMBED_MODEL
        )
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME,
            embedding_function=self.embed_fn,
            metadata={"hnsw:space": "cosine"},
        )
        console.log(f"[green]ChromaDB ready — collection '{COLLECTION_NAME}' "
                    f"({self.collection.count()} docs)")

    def upsert(self, parsed: ParsedLog, embed_text: str, extractor) -> str:
        """
        Store a parsed log in the vector DB.
        Returns the document ID.
        """
        doc_id = f"{parsed.repo.replace('/', '_')}__{parsed.run_id}__{parsed.job_name.replace(' ', '_')}"

        # Build metadata (ChromaDB metadata values must be str/int/float/bool)
        metadata = {
            "repo": parsed.repo,
            "run_id": str(parsed.run_id),
            "job_name": parsed.job_name,
            "summary": parsed.summary[:500],
            "error_count": len(parsed.errors),
            "categories": json.dumps(list({e.category for e in parsed.errors})),
        }

        self.collection.upsert(
            ids=[doc_id],
            documents=[embed_text],
            metadatas=[metadata],
        )
        console.log(f"[green]  Stored: {doc_id}")
        return doc_id

    def query(
        self,
        query_text: str,
        n_results: int = 5,
        repo_filter: Optional[str] = None,
    ) -> list[dict]:
        """
        Find similar past errors by semantic similarity.
        Returns list of {id, document, metadata, distance}.
        """
        where = {"repo": repo_filter} if repo_filter else None
        results = self.collection.query(
            query_texts=[query_text],
            n_results=min(n_results, max(1, self.collection.count())),
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        hits = []
        ids = results["ids"][0]
        docs = results["documents"][0]
        metas = results["metadatas"][0]
        dists = results["distances"][0]

        for i, doc_id in enumerate(ids):
            hits.append({
                "id": doc_id,
                "document": docs[i],
                "metadata": metas[i],
                "similarity": round(1 - dists[i], 4),  # cosine → similarity
            })
        return hits

    def count(self) -> int:
        return self.collection.count()

    def clear(self):
        self.client.delete_collection(COLLECTION_NAME)
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME,
            embedding_function=self.embed_fn,
        )
        console.log("[red]Collection cleared.")