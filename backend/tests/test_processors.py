from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import httpx

from asset_library.domain.types import RuntimeConfig
from asset_library.integrations.bge_m3_client import BgeM3Client, BgeM3Error
from asset_library.integrations.media_tools import frame_timestamps
from asset_library.integrations.milvus_client import MilvusVectorClient, MilvusVectorError
from asset_library.processors.chunking import DocumentBlock, build_child_chunks, build_parent_chunks
from asset_library.processors.text_processor import TextProcessor


class ProcessorTests(unittest.TestCase):
    def test_existing_milvus_collection_rejects_incompatible_schema(self) -> None:
        config = RuntimeConfig(revision_id=0)
        sdk = Mock()
        sdk.has_collection.return_value = True
        sdk.describe_collection.return_value = {
            "fields": [{"name": "dense_vector", "params": {"dim": 768}}]
        }
        with self.assertRaisesRegex(MilvusVectorError, "dimension"):
            MilvusVectorClient(config, client=sdk).ensure_collection()

    def test_existing_milvus_collection_accepts_full_target_lengths(self) -> None:
        config = RuntimeConfig(revision_id=0)
        sdk = Mock()
        sdk.has_collection.return_value = True
        sdk.describe_collection.return_value = {
            "fields": [
                {"name": "dense_vector", "params": {"dim": 1024}},
                {"name": "pk", "params": {"max_length": 512}},
                {"name": "target_id", "params": {"max_length": 255}},
                *[
                    {"name": name}
                    for name in ("tenant_id", "asset_id", "asset_type", "version_id", "target_type")
                ],
            ]
        }
        MilvusVectorClient(config, client=sdk).ensure_collection()
        sdk.create_collection.assert_not_called()

    def test_long_video_sampling_covers_end_with_bounded_count(self) -> None:
        timestamps = frame_timestamps(21_600_000, 5, 48)
        self.assertEqual(len(timestamps), 48)
        self.assertEqual(timestamps[0], 0)
        self.assertGreater(timestamps[-1], 21_590_000)
        self.assertLess(timestamps[-1], 21_600_000)
        self.assertEqual(frame_timestamps(1000, 5, 48), [499])

    def test_child_size_includes_overlap_and_offsets(self) -> None:
        text = "A sentence. " * 200
        parents = build_parent_chunks(
            [DocumentBlock(text)], asset_id="a", version_id="v", max_chars=3600
        )
        children = build_child_chunks(
            parents, asset_id="a", version_id="v", max_chars=120, overlap_chars=20
        )
        self.assertGreater(len(children), 1)
        self.assertTrue(all(len(child.text) <= 120 for child in children))
        self.assertTrue(
            all(child.end_char - child.start_char == len(child.text) for child in children)
        )
        self.assertTrue(all(child.core_start_char >= child.start_char for child in children))

    def test_markdown_processing_preserves_heading_and_targets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "notes.md"
            source.write_text(
                "# Main\n\nFirst paragraph.\n\n## Details\n\nSecond paragraph.", encoding="utf-8"
            )
            result = TextProcessor().process(source, "a", "v", RuntimeConfig(revision_id=0))
            self.assertTrue(result.targets)
            self.assertTrue(
                any("Details" in (target.heading_path or "") for target in result.targets)
            )

    def test_child_offsets_are_relative_to_each_parent(self) -> None:
        parents = build_parent_chunks(
            [
                DocumentBlock("First block " * 30, "First"),
                DocumentBlock("Second block " * 30, "Second"),
            ],
            asset_id="a",
            version_id="v",
            max_chars=500,
        )
        self.assertGreater(parents[1].start_char, 0)
        children = build_child_chunks(
            parents, asset_id="a", version_id="v", max_chars=120, overlap_chars=20
        )
        for parent in parents:
            parent_children = [child for child in children if child.parent_id == parent.parent_id]
            self.assertEqual(parent_children[0].start_char, 0)
            self.assertEqual(parent_children[0].core_start_char, 0)
            for child in parent_children:
                self.assertEqual(parent.text[child.start_char : child.end_char], child.text)
                self.assertLessEqual(child.core_end_char, len(parent.text))

    def test_bge_rejects_bad_count_dimension_and_nonfinite(self) -> None:
        config = replace(RuntimeConfig(revision_id=0), dense_dimension=2)
        for vectors in ([], [[1]], [[float("nan"), 1]], [[float("inf"), 1]], [[True, 1]]):
            transport = httpx.MockTransport(
                lambda request: (
                    httpx.Response(200, json={"dense_vecs": vectors})
                    if all(
                        not isinstance(x, float) or x == x and abs(x) != float("inf")
                        for row in vectors
                        for x in row
                    )
                    else httpx.Response(200, text='{"dense_vecs":[[NaN,1]]}')
                )
            )
            with self.subTest(vectors=vectors), httpx.Client(transport=transport) as http:
                with self.assertRaises(BgeM3Error):
                    BgeM3Client(config, client=http).embed_texts(["hello"])

    def test_bge_request_protocol_and_success(self) -> None:
        config = replace(RuntimeConfig(revision_id=0), dense_dimension=2)
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"dense_vecs": [[0.5, 1.0]]})

        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            self.assertEqual(BgeM3Client(config, client=http).embed_texts(["hello"]), [[0.5, 1.0]])
        self.assertEqual(requests[0].url.path, "/embed")
        self.assertIn(b'"return_dense":true', requests[0].content)

    def test_provider_status_classification_hides_url_credentials(self) -> None:
        config = replace(
            RuntimeConfig(revision_id=0), bge_m3_api_base_url="https://secret:password@example.com"
        )
        for status, retryable in ((401, False), (422, False), (429, True), (503, True)):
            with httpx.Client(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(status, text="secret body")
                )
            ) as http:
                with self.subTest(status=status), self.assertRaises(BgeM3Error) as caught:
                    BgeM3Client(config, client=http).embed_texts(["hello"])
                self.assertEqual(caught.exception.retryable, retryable)
                self.assertEqual(caught.exception.status_code, status)
                self.assertNotIn("password", str(caught.exception))
                self.assertNotIn("secret body", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
