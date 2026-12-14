
from ai.services.documents.document_processor import (
    DocumentProcessingService,
)
from ai.services.documents.vector_index_service import VectorIndexService

from api_gateway.models import TenderDocument


class DocumentPipelineService:

    @classmethod
    def run(cls, tender, document_ids=None, document_type=TenderDocument.DocumentType.TENDER,):

        if document_type not in TenderDocument.DocumentType.values:
            raise ValueError(
                f"Unsupported document type: {document_type}"
            )

        results = []

        documents = tender.documents.filter(
            document_type=document_type
        ).order_by("id")

        if document_ids is not None:
            documents = documents.filter(id__in=document_ids)

        documents = list(documents)

        for document in documents:

            if document.chunks.exists():
                results.append({
                    "document_id": document.id,
                    "document_type": document.document_type,
                    "status": "skipped",
                    "reason": "Chunks already exist",
                })
                continue

            try:
                result = DocumentProcessingService.process(document)

                results.append({
                    "document_id": document.id,
                    "document_type": document.document_type,
                    "status": "processed",
                    **result,
                })

            except Exception as exc:
                results.append({
                    "document_id": document.id,
                    "document_type": document.document_type,
                    "status": "failed",
                    "error": str(exc),
                })

        indexing_result = None

        # Index only when there are documents in this execution.
        if documents:
            indexing_result = VectorIndexService(
                document_type=document_type
            ).index_tender(tender)

        return {
            "tender_id": tender.tender_id,
            "document_type": document_type,
            "documents": results,
            "indexing": indexing_result,
        }
