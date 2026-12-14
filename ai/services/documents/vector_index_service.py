
import hashlib
import uuid

from qdrant_client.models import PointStruct
from api_gateway.models import DocumentChunk
from ai.services.documents.embedding_service import EmbeddingService
from ai.services.documents.qdrant_service import QdrantService


import hashlib
import uuid

from qdrant_client.models import PointStruct

from api_gateway.models import DocumentChunk, TenderDocument
from ai.services.documents.embedding_service import EmbeddingService
from ai.services.documents.qdrant_service import QdrantService


class VectorIndexService:

    BATCH_SIZE = 32

    COLLECTION_MAPPING = {
        TenderDocument.DocumentType.TENDER: QdrantService.COLLECTION_NAME,
        TenderDocument.DocumentType.CORRIGENDUM: QdrantService.CORRIGENDUM_COLLECTION_NAME,
    }

    def __init__(self, document_type=TenderDocument.DocumentType.TENDER):

        if document_type not in self.COLLECTION_MAPPING:
            raise ValueError(
                f"Unsupported document type: {document_type}"
            )

        self.document_type = document_type

        self.collection_name = self.COLLECTION_MAPPING[document_type]

        self.qdrant = QdrantService(
            collection_name=self.collection_name
        )

    @staticmethod
    def get_point_id(chunk):
        value = f"raynder:{chunk.document_id}:{chunk.chunk_index}"
        return str(uuid.uuid5(uuid.NAMESPACE_URL, value))

    @staticmethod
    def get_content_hash(content):
        return hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest()

    def index_tender(self, tender):

        # Step 1: Retrieve chunks belonging only to the selected document type.
        chunks = list(
            DocumentChunk.objects.filter(
                document__tender=tender,
                document__document_type=self.document_type,
            ).select_related(
                "document",
                "document__tender"
            ).order_by(
                "document_id",
                "chunk_index"
            )
        )

        if not chunks:
            return {
                "tender_id": tender.tender_id,
                "document_type": self.document_type,
                "collection": self.collection_name,
                "chunks_found": 0,
                "indexed": 0,
                "updated": 0,
                "already_indexed": 0,
                "batches": 0,
                "message": "No document chunks found."
            }

        indexed = 0
        updated = 0
        already_indexed = 0
        batches = 0

        # Step 2: Process chunks in batches.
        for start in range(0, len(chunks), self.BATCH_SIZE):

            batch = chunks[start:start + self.BATCH_SIZE]

            point_ids = [
                self.get_point_id(chunk)
                for chunk in batch
            ]

            # Step 3: Check existing points and their content hashes.
            existing_points = self.qdrant.client.retrieve(
                collection_name=self.collection_name,
                ids=point_ids,
                with_payload=True,
                with_vectors=False,
            )

            existing_hashes = {
                str(point.id): (
                    point.payload or {}
                ).get("content_hash")
                for point in existing_points
            }

            missing_chunks = []
            updated_chunks = []

            for chunk in batch:

                point_id = self.get_point_id(chunk)

                current_hash = self.get_content_hash(
                    chunk.content
                )

                if point_id not in existing_hashes:
                    missing_chunks.append(chunk)

                elif existing_hashes[point_id] != current_hash:
                    updated_chunks.append(chunk)

                else:
                    already_indexed += 1

            # Step 4: Embed only new or modified chunks.
            chunks_to_index = missing_chunks + updated_chunks

            if not chunks_to_index:
                continue

            texts = [
                chunk.content
                for chunk in chunks_to_index
            ]

            vectors = EmbeddingService.embed_batch(texts)

            points = []

            for chunk, vector in zip(chunks_to_index, vectors):

                document = chunk.document

                content_hash = self.get_content_hash(
                    chunk.content
                )

                points.append(
                    PointStruct(
                        id=self.get_point_id(chunk),
                        vector=vector,
                        payload={
                            "tender_id": str(tender.tender_id),
                            "document_id": chunk.document_id,
                            "chunk_id": chunk.id,
                            "document_type": self.document_type,
                            "filename": document.original_filename,
                            "page_number": chunk.page_number,
                            "chunk_index": chunk.chunk_index,
                            "text": chunk.content,
                            "content_hash": content_hash,
                            "source": "raynder",
                        }
                    )
                )

            # Step 5: Store vectors in the selected collection.
            self.qdrant.client.upsert(
                collection_name=self.collection_name,
                points=points,
                wait=True
            )

            indexed += len(missing_chunks)
            updated += len(updated_chunks)
            batches += 1

        return {
            "tender_id": tender.tender_id,
            "document_type": self.document_type,
            "collection": self.collection_name,
            "chunks_found": len(chunks),
            "indexed": indexed,
            "updated": updated,
            "already_indexed": already_indexed,
            "batches": batches,
        }
