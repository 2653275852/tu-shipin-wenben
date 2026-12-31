from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from asset_library.db.models import Asset, AssetVersion
from asset_library.domain.types import RuntimeConfig
from asset_library.processors.image_processor import ImageProcessor
from asset_library.processors.video_processor import VideoProcessor
from asset_library.schemas.assets import AssetMetadataPatch
from asset_library.services.asset_service import patch_metadata


def test_image_auto_ratio_matches_actual(tmp_path):
    path = tmp_path / "image.png"
    Image.new("RGB", (160, 90)).save(path)
    vision = Mock()
    vision.describe_image.return_value = {"description": "A picture"}
    result = ImageProcessor(vision).process(path, "a", "v", RuntimeConfig(revision_id=0))
    assert result.metadata["ratio_mode"] == "auto"
    assert result.metadata["actual_ratio_class"] == "16:9"
    assert result.metadata["ratio_class"] == "16:9"


def test_image_manual_ratio_preserves_business_selection(tmp_path):
    path = tmp_path / "image.png"
    Image.new("RGB", (160, 90)).save(path)
    vision = Mock()
    vision.describe_image.return_value = {"description": "A picture"}
    result = ImageProcessor(vision).process(
        path,
        "a",
        "v",
        RuntimeConfig(revision_id=0),
        fields={"ratio_mode": "manual", "ratio_class": "1:1"},
    )
    assert result.metadata["actual_ratio_class"] == "16:9"
    assert result.metadata["ratio_class"] == "1:1"


def test_manual_to_auto_metadata_patch_restores_actual(db, context):
    asset = Asset(
        id="ratio-asset",
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        asset_type="image",
        status="ready",
        original_name="image.png",
        storage_key="image.png",
        size_bytes=10,
    )
    db.add(asset)
    db.flush()
    version = AssetVersion(
        id="ratio-version",
        asset_id=asset.id,
        version_no=1,
        status="ready",
        content_json={},
        metadata_json={"ratio_mode": "manual", "ratio_class": "1:1", "actual_ratio_class": "16:9"},
    )
    db.add(version)
    db.flush()
    asset.active_version_id = version.id
    db.commit()
    result = patch_metadata(db, context, asset.id, AssetMetadataPatch(ratio_mode="auto"))
    assert result.metadata["ratio_class"] == "16:9"
    assert result.metadata["ratio_mode"] == "auto"


def test_video_manual_ratio_and_segment_names_aggregate():
    vision = Mock()
    vision.describe_video_frames.return_value = {
        "summary": "A clip",
        "people": ["Person A"],
        "segments": [
            {
                "start_ms": 0,
                "end_ms": 1000,
                "description": "A scene",
                "people": ["Person A", "Person B"],
                "places": ["Place A"],
            },
            {
                "start_ms": 1000,
                "end_ms": 2000,
                "description": "Next scene",
                "people": ["Person B"],
                "places": ["Place A", "Place B"],
            },
        ],
    }
    media = SimpleNamespace(
        duration_ms=2000,
        has_audio=False,
        display_width=160,
        display_height=90,
        actual_ratio="16:9",
        ratio_class="16:9",
        rotation=0,
    )
    with (
        patch("asset_library.processors.video_processor.probe_media", return_value=media),
        patch(
            "asset_library.processors.video_processor.extract_frames", return_value=[(0, b"frame")]
        ),
    ):
        result = VideoProcessor(vision).process(
            "video.mp4",
            "a",
            "v",
            RuntimeConfig(revision_id=0),
            fields={"ratio_mode": "manual", "ratio_class": "9:16"},
        )
    assert result.metadata["actual_ratio_class"] == "16:9"
    assert result.metadata["ratio_class"] == "9:16"
    assert result.metadata["people"] == ["Person A", "Person B"]
    assert result.metadata["places"] == ["Place A", "Place B"]
