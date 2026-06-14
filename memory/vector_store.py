"""
ChromaDB Vector Store

Used by agents for:
1. Prospect memory — avoid re-contacting the same person
2. RAG knowledge base — answer product questions in outreach replies
3. Similarity search — find leads similar to best existing customers

Phase 2: Set up and test standalone.
Phase 5: Outreach agent queries this before writing each email.
"""

import chromadb
from chromadb.config import Settings
import os


def get_chroma_client() -> chromadb.ClientAPI:
    """
    Returns a ChromaDB client.
    In Docker: connects to the chromadb service container.
    Local dev: uses an in-memory instance.
    """
    host = os.getenv("CHROMA_HOST", "localhost")
    port = int(os.getenv("CHROMA_PORT", "8001"))

    if os.getenv("APP_ENV") == "development" and host == "localhost":
        # Fast local dev — no container needed
        return chromadb.EphemeralClient()

    return chromadb.HttpClient(
        host=host,
        port=port,
        settings=Settings(anonymized_telemetry=False),
    )


class ProspectMemory:
    """
    Remembers every prospect the system has ever contacted.
    Agents query this before outreach to avoid duplicates.
    """

    COLLECTION = "prospects"

    def __init__(self):
        self.client = get_chroma_client()
        self.collection = self.client.get_or_create_collection(
            name=self.COLLECTION,
            metadata={"hnsw:space": "cosine"},
        )

    def has_been_contacted(self, email: str) -> bool:
        """Check if we've already reached out to this email address."""
        results = self.collection.get(where={"email": email})
        return len(results["ids"]) > 0

    def record_contact(self, lead_id: str, email: str, company: str, outreach_copy: str):
        """Store a contacted prospect so we don't reach out twice."""
        self.collection.upsert(
            ids=[lead_id],
            documents=[outreach_copy],
            metadatas=[{"email": email, "company": company}],
        )

    def find_similar_prospects(self, description: str, n: int = 5) -> list[dict]:
        """
        Find past prospects similar to a description.
        Useful for 'find leads like our best customers'.
        """
        results = self.collection.query(
            query_texts=[description],
            n_results=n,
        )
        return results["metadatas"][0] if results["metadatas"] else []


class KnowledgeBase:
    """
    RAG knowledge base — product docs, case studies, FAQs.
    Outreach agent pulls relevant snippets to personalise emails.
    """

    COLLECTION = "knowledge_base"

    def __init__(self):
        self.client = get_chroma_client()
        self.collection = self.client.get_or_create_collection(
            name=self.COLLECTION,
            metadata={"hnsw:space": "cosine"},
        )

    def add_document(self, doc_id: str, content: str, metadata: dict):
        """Index a document into the knowledge base."""
        self.collection.upsert(
            ids=[doc_id],
            documents=[content],
            metadatas=[metadata],
        )

    def search(self, query: str, n: int = 3) -> list[str]:
        """Retrieve top-n relevant chunks for a query."""
        results = self.collection.query(query_texts=[query], n_results=n)
        return results["documents"][0] if results["documents"] else []
