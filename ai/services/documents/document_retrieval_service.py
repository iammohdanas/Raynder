
from ai.services.documents.embedding_service import EmbeddingService
from ai.services.documents.qdrant_service import QdrantService
from ai.services.documents.reranker_service import RerankerService
from api_gateway.models import TenderDocument
from qdrant_client.models import (Filter,FieldCondition,MatchValue,)


class DocumentRetrievalService:

    COLLECTION_MAPPING = {
        TenderDocument.DocumentType.TENDER:
            QdrantService.COLLECTION_NAME,

        TenderDocument.DocumentType.CORRIGENDUM:
            QdrantService.CORRIGENDUM_COLLECTION_NAME,
    }

    def __init__(self, document_type=TenderDocument.DocumentType.TENDER):

        if document_type not in self.COLLECTION_MAPPING:
            raise ValueError(
                f"Unsupported document type: {document_type}"
            )
        self.document_type = document_type
        self.collection_name = self.COLLECTION_MAPPING[
            document_type
]
        self.qdrant = QdrantService(
            collection_name=self.collection_name
        )

    def search(self, tender_id, query, limit=5, document_type=None):

        vector = EmbeddingService.embed(query)

        must_conditions = [
            FieldCondition(
                key="tender_id",
                match=MatchValue(value=str(tender_id))
            )
        ]

        if document_type:
            must_conditions.append(
                FieldCondition(
                    key="document_type",
                    match=MatchValue(value=document_type)
                )
            )

        collection_name = (
            self.qdrant.CORRIGENDUM_COLLECTION_NAME
            if document_type == "CORRIGENDUM"
            else self.qdrant.COLLECTION_NAME
        )

        results = self.qdrant.hybrid_search(
            vector=vector,
            query_text=query,
            limit=30,
            prefetch_limit=50,
            query_filter=Filter(must=must_conditions),
            collection_name=collection_name,
        )

        candidates = []

        for result in results:
            payload = result.payload or {}

            candidates.append({
                "score": round(result.score, 4),
                "tender_id": payload.get("tender_id"),
                "document": payload.get("filename"),
                "page": payload.get("page_number"),
                "chunk_id": payload.get("chunk_id"),
                "document_type": payload.get("document_type"),
                "text": payload.get("text", ""),
            })

        return RerankerService.rerank(
            query=query,
            results=candidates,
            limit=limit,
        )
