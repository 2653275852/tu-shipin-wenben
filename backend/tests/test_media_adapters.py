from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx

from asset_library.domain.types import RuntimeConfig
from asset_library.integrations.asr_api import AsrApiClient
from asset_library.integrations.audio_analysis_api import AudioAnalysisApiClient
from asset_library.integrations.vision_api import VisionApiClient
from asset_library.processors.audio_processor import AudioProcessor


class MediaAdapterTests(unittest.TestCase):
    def test_vision_image_payload_and_structured_response(self) -> None:
        config = replace(
            RuntimeConfig(revision_id=0),
            vision_api_base_url="https://vision.example/v1",
            vision_api_key="test-key",
            vision_model="vision-model",
        )
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"description": "A tree", "visible_text": "Park"}
                                )
                            }
                        }
                    ]
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            result = VisionApiClient(config, client=http).describe_image(
                b"image-bytes", content_type="image/png"
            )
        request = requests[0]
        self.assertEqual(request.url.path, "/v1/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")
        payload = json.loads(request.content)
        self.assertEqual(payload["model"], "vision-model")
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        content = payload["messages"][0]["content"]
        self.assertEqual(content[1]["image_url"]["url"], "data:image/png;base64,aW1hZ2UtYnl0ZXM=")
        self.assertEqual(result["description"], "A tree")

    def test_vision_video_payload_preserves_millisecond_timestamps(self) -> None:
        config = replace(
            RuntimeConfig(revision_id=0),
            vision_api_base_url="https://vision.example/v1",
            vision_model="vision-model",
        )
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(
                200, json={"choices": [{"message": {"content": '{"summary":"A clip"}'}}]}
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            VisionApiClient(config, client=http).describe_video_frames(
                [(0, b"first"), (12500, b"last")]
            )
        content = json.loads(requests[0].content)["messages"][0]["content"]
        self.assertIn("0 ms", content[1]["text"])
        self.assertIn("12500 ms", content[3]["text"])
        self.assertEqual(len([item for item in content if item["type"] == "image_url"]), 2)

    def test_asr_payload_and_seconds_milliseconds_are_explicit(self) -> None:
        config = replace(
            RuntimeConfig(revision_id=0),
            asr_api_base_url="https://asr.example/v1",
            asr_api_key="test-key",
            asr_model="asr-model",
        )
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={
                    "text": "First second",
                    "segments": [
                        {"id": "first", "start": 1.25, "end": 2.5, "text": " First "},
                        {
                            "segment_id": "second",
                            "start_ms": 3000,
                            "end_ms": 4500,
                            "text": "second",
                        },
                    ],
                },
            )

        with (
            tempfile.TemporaryDirectory() as directory,
            httpx.Client(transport=httpx.MockTransport(handler)) as http,
        ):
            path = Path(directory) / "audio.wav"
            path.write_bytes(b"audio-data")
            result = AsrApiClient(config, client=http).transcribe(path)
        self.assertEqual(requests[0].url.path, "/v1/audio/transcriptions")
        self.assertEqual(requests[0].headers["Authorization"], "Bearer test-key")
        self.assertIn(b'name="model"\r\n\r\nasr-model', requests[0].content)
        self.assertIn(b'name="timestamp_granularities[]"\r\n\r\nsegment', requests[0].content)
        self.assertEqual(
            [(item["start_ms"], item["end_ms"]) for item in result["segments"]],
            [(1250, 2500), (3000, 4500)],
        )
        self.assertEqual([item["segment_id"] for item in result["segments"]], ["first", "second"])

    def test_audio_analysis_preserves_ids_and_posts_segment_json(self) -> None:
        config = replace(
            RuntimeConfig(revision_id=0),
            audio_analysis_api_base_url="https://audio.example/v1",
            audio_analysis_model="audio-model",
        )
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={
                    "speakers": [{"speaker_id": "s1", "display_name": "Provider name"}],
                    "segments": [
                        {
                            "segment_id": "transcript-2",
                            "start_ms": 500,
                            "end_ms": 1500,
                            "pitch_hz": 180,
                        }
                    ],
                },
            )

        segments = [
            {"segment_id": "transcript-2", "start_ms": 500, "end_ms": 1500, "text": "hello"}
        ]
        with (
            tempfile.TemporaryDirectory() as directory,
            httpx.Client(transport=httpx.MockTransport(handler)) as http,
        ):
            path = Path(directory) / "audio.wav"
            path.write_bytes(b"audio-data")
            result = AudioAnalysisApiClient(config, client=http).analyze_audio(path, segments)
        self.assertEqual(requests[0].url.path, "/v1/audio/analysis")
        self.assertIn(json.dumps(segments).encode(), requests[0].content)
        self.assertEqual(result["segments"][0]["segment_id"], "transcript-2")
        self.assertIsNone(result["speakers"][0]["display_name"])

    def test_audio_features_match_time_overlap_and_retain_transcript(self) -> None:
        asr, analysis = Mock(), Mock()
        asr.transcribe.return_value = {
            "text": "First second",
            "segments": [
                {"segment_id": "first", "start_ms": 0, "end_ms": 2000, "text": "First"},
                {"segment_id": "second", "start_ms": 2000, "end_ms": 4000, "text": "second"},
                {"segment_id": "last", "start_ms": 4500, "end_ms": 5000, "text": "last"},
            ],
        }
        analysis.analyze_audio.return_value = {
            "speakers": [],
            "segments": [
                {
                    "start_ms": 3000,
                    "end_ms": 4000,
                    "pitch_hz": 300,
                    "speaker_id": "s2",
                    "text": "wrong",
                },
                {
                    "start_ms": 0,
                    "end_ms": 1000,
                    "pitch_hz": 100,
                    "speaker_id": "s1",
                    "timbre_tags": ["clear"],
                },
                {
                    "start_ms": 1000,
                    "end_ms": 3000,
                    "pitch_hz": 200,
                    "speaker_id": "s1",
                    "pause_intervals": [{"start_ms": 1500, "end_ms": 2500}],
                },
            ],
        }
        with patch(
            "asset_library.processors.audio_processor.probe_media",
            return_value=SimpleNamespace(duration_ms=5000, has_audio=True),
        ):
            result = AudioProcessor(asr, analysis).process(
                "fake.wav", "asset", "version", RuntimeConfig(revision_id=0)
            )
        first, second, last = result.metadata["transcript_segments"]
        self.assertEqual((first["start_ms"], first["end_ms"], first["text"]), (0, 2000, "First"))
        self.assertEqual(first["pitch_hz"], 150)
        self.assertEqual(second["pitch_hz"], 250)
        self.assertEqual(first["pause_intervals"], [{"start_ms": 1500, "end_ms": 2000}])
        self.assertEqual(second["pause_intervals"], [{"start_ms": 2000, "end_ms": 2500}])
        self.assertIsNone(last["pitch_hz"])
        self.assertEqual(
            [(target.start_ms, target.end_ms, target.text) for target in result.targets],
            [(0, 2000, "First"), (2000, 4000, "second"), (4500, 5000, "last")],
        )

    def test_audio_features_prefer_segment_id_without_overwriting_asr_fields(self) -> None:
        asr, analysis = Mock(), Mock()
        asr.transcribe.return_value = {
            "text": "First",
            "segments": [{"segment_id": "first", "start_ms": 500, "end_ms": 1000, "text": "First"}],
        }
        analysis.analyze_audio.return_value = {
            "segments": [
                {"segment_id": "different", "start_ms": 500, "end_ms": 1000, "pitch_hz": 100},
                {"segment_id": "first", "pitch_hz": 220, "text": "wrong", "speaker_id": "s1"},
            ]
        }
        with patch(
            "asset_library.processors.audio_processor.probe_media",
            return_value=SimpleNamespace(duration_ms=2000, has_audio=True),
        ):
            result = AudioProcessor(asr, analysis).process(
                "fake.wav", "asset", "version", RuntimeConfig(revision_id=0)
            )
        segment = result.metadata["transcript_segments"][0]
        self.assertEqual(
            (segment["segment_id"], segment["start_ms"], segment["end_ms"], segment["text"]),
            ("first", 500, 1000, "First"),
        )
        self.assertEqual(segment["pitch_hz"], 220)
        self.assertEqual(segment["speaker_id"], "s1")


if __name__ == "__main__":
    unittest.main()
