from qdrant_client import QdrantClient, models
from qdrant_client.models import Distance, VectorParams


class QdrantService:

    COLLECTION_NAME = "tender_documents"
    CORRIGENDUM_COLLECTION_NAME = "tender_corrigendums"

    def __init__(self, collection_name=None):
        self.client = QdrantClient(
            host="localhost",
            port=6333
        )

        self.collection_name = (
            collection_name or self.COLLECTION_NAME
        )

    
    def create_collection(self, collection_name=None):

        collection_name = collection_name or self.collection_name
        collections = self.client.get_collections().collections

        if collection_name in [c.name for c in collections]:
            return "Collection already exists"

        self.client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(
                size=1024,
                distance=Distance.COSINE
            ),
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(
                    index=models.SparseIndexParams(),
                    modifier=models.Modifier.IDF
                )
            }
        )

        return "Collection created"


    def search(self,vector,limit=5,query_filter=None,collection_name=None):
        return self.client.query_points(
            collection_name=collection_name or self.collection_name,
            query=vector,
            query_filter=query_filter,
            limit=limit
        ).points

    def hybrid_search(self, vector, query_text, limit=5, query_filter=None, prefetch_limit=30, collection_name=None):

        return self.client.query_points(
            collection_name=collection_name or self.collection_name,
            prefetch=[
                models.Prefetch(
                    query=vector,
                    limit=prefetch_limit
                ),
                models.Prefetch(
                    query=models.Document(
                        text=query_text,
                        model="Qdrant/bm25"
                    ),
                    using="sparse",
                    limit=prefetch_limit
                )
            ],
            query=models.FusionQuery(
                fusion=models.Fusion.RRF
            ),
            query_filter=query_filter,
            limit=limit,
            with_payload=True
        ).points
