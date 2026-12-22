import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pinecone import ServerlessSpec
from pinecone.exceptions import PineconeApiException

from app.config import settings
from app.services import memory


class MemoryServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        memory._get_index.cache_clear()
        memory._get_embeddings.cache_clear()

    def tearDown(self) -> None:
        memory._get_index.cache_clear()
        memory._get_embeddings.cache_clear()

    def test_pinecone_index_is_cached(self) -> None:
        with (
            patch.multiple(
                settings,
                pinecone_api_key="pinecone-key",
                pinecone_index="support-index",
                pinecone_cloud="aws",
                pinecone_region="us-west-2",
            ),
            patch("app.services.memory.Pinecone") as pinecone_factory,
        ):
            pinecone_factory.return_value.has_index.return_value = False
            pinecone_factory.return_value.create_index.return_value = SimpleNamespace(
                dimension=1024
            )
            first_index = memory._get_index(1024)
            second_index = memory._get_index(1024)

        self.assertIs(first_index, second_index)
        pinecone_factory.assert_called_once_with(api_key="pinecone-key")
        pinecone_factory.return_value.has_index.assert_called_once_with(
            "support-index"
        )
        pinecone_factory.return_value.create_index.assert_called_once_with(
            name="support-index",
            dimension=1024,
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region="us-west-2"),
            timeout=120,
        )
        pinecone_factory.return_value.Index.assert_called_once_with("support-index")

    def test_existing_index_is_reused_without_creating_another(self) -> None:
        with (
            patch.multiple(
                settings,
                pinecone_api_key="pinecone-key",
                pinecone_index="support-index",
            ),
            patch("app.services.memory.Pinecone") as pinecone_factory,
        ):
            pinecone_factory.return_value.has_index.return_value = True
            pinecone_factory.return_value.describe_index.return_value = (
                SimpleNamespace(dimension=1024)
            )
            index = memory._get_index(1024)

        self.assertIs(index, pinecone_factory.return_value.Index.return_value)
        pinecone_factory.return_value.create_index.assert_not_called()
        pinecone_factory.return_value.describe_index.assert_called_once_with(
            "support-index"
        )

    def test_rejects_an_existing_index_with_a_different_dimension(self) -> None:
        with (
            patch.multiple(
                settings,
                pinecone_api_key="pinecone-key",
                pinecone_index="support-index",
            ),
            patch("app.services.memory.Pinecone") as pinecone_factory,
        ):
            pinecone_factory.return_value.has_index.return_value = True
            pinecone_factory.return_value.describe_index.return_value = (
                SimpleNamespace(dimension=512)
            )
            with self.assertRaisesRegex(ValueError, "expected 1024"):
                memory._get_index(1024)

        pinecone_factory.return_value.Index.assert_not_called()

    def test_concurrent_index_creation_reuses_the_winning_index(self) -> None:
        with (
            patch.multiple(
                settings,
                pinecone_api_key="pinecone-key",
                pinecone_index="support-index",
            ),
            patch("app.services.memory.Pinecone") as pinecone_factory,
        ):
            pinecone_factory.return_value.has_index.return_value = False
            pinecone_factory.return_value.create_index.side_effect = (
                PineconeApiException(status=409)
            )
            pinecone_factory.return_value.describe_index.return_value = (
                SimpleNamespace(dimension=1024)
            )
            index = memory._get_index(1024)

        self.assertIs(index, pinecone_factory.return_value.Index.return_value)
        pinecone_factory.return_value.describe_index.assert_called_once_with(
            "support-index"
        )

    def test_bedrock_embeddings_use_configured_model_and_client(self) -> None:
        bedrock_client = object()
        with (
            patch.object(settings, "bedrock_embed_model", "titan-embed"),
            patch(
                "app.services.memory.get_bedrock_client",
                return_value=bedrock_client,
            ),
            patch("app.services.memory.BedrockEmbeddings") as embeddings_factory,
        ):
            first_embeddings = memory._get_embeddings()
            second_embeddings = memory._get_embeddings()

        self.assertIs(first_embeddings, second_embeddings)
        embeddings_factory.assert_called_once_with(
            client=bedrock_client,
            model_id="titan-embed",
        )

    def test_index_policies_embeds_and_upserts_database_policies(self) -> None:
        policies = [
            {"id": "shipping", "title": "Shipping", "text": "Delivery details"},
            {"id": "returns", "title": "Returns", "text": "Return details"},
        ]
        embeddings = Mock()
        embeddings.embed_documents.return_value = [[0.1], [0.2]]
        index = Mock()

        with (
            patch("app.services.memory.db.policies", return_value=policies),
            patch("app.services.memory._get_embeddings", return_value=embeddings),
            patch("app.services.memory._get_index", return_value=index),
        ):
            count = memory.index_policies()

        self.assertEqual(count, 2)
        embeddings.embed_documents.assert_called_once_with(
            ["Shipping\nDelivery details", "Returns\nReturn details"]
        )
        index.upsert.assert_called_once_with(
            vectors=[
                {
                    "id": "shipping",
                    "values": [0.1],
                    "metadata": {"title": "Shipping", "text": "Delivery details"},
                },
                {
                    "id": "returns",
                    "values": [0.2],
                    "metadata": {"title": "Returns", "text": "Return details"},
                },
            ],
            namespace=memory.POLICY_NAMESPACE,
        )

    def test_policy_retrieval_uses_postgres_as_current_source(self) -> None:
        index = Mock()
        index.query.return_value.matches = [
            SimpleNamespace(id="shipping", score=0.91)
        ]
        embeddings = Mock()
        embeddings.embed_query.return_value = [0.1]
        policies = [
            {
                "id": "shipping",
                "title": "Current shipping policy",
                "text": "Current delivery details",
            }
        ]

        with (
            patch("app.services.memory._get_index", return_value=index),
            patch("app.services.memory._get_embeddings", return_value=embeddings),
            patch("app.services.memory.db.policies", return_value=policies),
        ):
            result = memory.retrieve_policies("Where is my delivery?", top_k=1)

        self.assertEqual(
            result,
            [
                {
                    "id": "shipping",
                    "title": "Current shipping policy",
                    "text": "Current delivery details",
                    "score": 0.91,
                }
            ],
        )
        index.query.assert_called_once_with(
            vector=[0.1],
            top_k=1,
            namespace=memory.POLICY_NAMESPACE,
            include_metadata=True,
        )

    def test_semantic_memory_uses_thread_namespace_and_current_fact_value(self) -> None:
        index = Mock()
        index.query.return_value.matches = [
            SimpleNamespace(id="language", metadata={"key": "language"}, score=0.8)
        ]
        embeddings = Mock()
        embeddings.embed_query.return_value = [0.25]

        with (
            patch("app.services.memory._get_index", return_value=index),
            patch("app.services.memory._get_embeddings", return_value=embeddings),
            patch(
                "app.services.memory.db.facts",
                return_value={"language": "French"},
            ),
        ):
            result = memory.retrieve_memories("thread-1", "preferred language")

        self.assertEqual(
            result,
            [{"key": "language", "value": "French", "score": 0.8}],
        )
        index.query.assert_called_once_with(
            vector=[0.25],
            top_k=5,
            namespace="thread-1",
            include_metadata=True,
        )

    def test_saving_memory_persists_fact_and_upserts_thread_vector(self) -> None:
        index = Mock()
        embeddings = Mock()
        embeddings.embed_query.return_value = [0.4, 0.5]

        with (
            patch("app.services.memory.db.save_fact") as save_fact,
            patch("app.services.memory._get_embeddings", return_value=embeddings),
            patch("app.services.memory._get_index", return_value=index),
        ):
            memory.save_memory("thread-1", "language", "French")

        save_fact.assert_called_once_with("thread-1", "language", "French")
        embeddings.embed_query.assert_called_once_with("language: French")
        index.upsert.assert_called_once_with(
            vectors=[
                {
                    "id": "language",
                    "values": [0.4, 0.5],
                    "metadata": {"key": "language"},
                }
            ],
            namespace="thread-1",
        )


if __name__ == "__main__":
    unittest.main()
