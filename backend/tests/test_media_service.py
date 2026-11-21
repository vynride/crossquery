from io import BytesIO

import pytest
from PIL import Image

from app.config import Settings
from app.multimodal.models import SearchRequest
from app.multimodal.service import MediaService


class FakeInference:
    def model_id(self, space):
        return f"fake-{space}"

    def text(self, value, space="text"):
        return (
            [1.0, 0.0]
            if any(word in value.lower() for word in ("crash", "collision"))
            else [0.0, 1.0]
        )

    def image(self, path):
        return [1.0, 0.0]

    def ocr(self, path):
        return "collision photograph"


@pytest.fixture
def media(tmp_path):
    settings = Settings(multimodal_data_dir=str(tmp_path), multimodal_ocr=False)
    value = MediaService(settings, inference=FakeInference())
    yield value
    value.close()


def test_ingest_index_search_restart_and_reindex(media):
    doc = media.ingest(
        "statement.txt", BytesIO(b"The collision damaged the vehicle"), "claim", "CL-1"
    )
    other = media.ingest("recipe.txt", BytesIO(b"Bake cookies for ten minutes"), "claim", "CL-2")
    for asset in (doc, other):
        media.process(asset["id"])
    result = media.search(SearchRequest(query="crash", top_k=1))
    assert result["hits"][0]["asset"]["id"] == doc["id"]
    assert result["hits"][0]["asset"]["source"].startswith("local://")
    assert media.search(SearchRequest(query="crash", entity_id="missing"))["hits"] == []
    restarted = MediaService(media.settings, inference=FakeInference())
    assert restarted.repository.get(doc["id"])["status"] == "ready"
    restarted.retry(doc["id"])
    restarted.process(doc["id"])
    assert restarted.repository.get(doc["id"])["part_count"] == 1
    restarted.delete(doc["id"])
    assert restarted.repository.get(doc["id"]) is None
    restarted.close()


def test_image_text_spaces_dedup_and_failed_jobs(media):
    image = BytesIO()
    Image.new("RGB", (20, 20), "red").save(image, format="PNG")
    image.seek(0)
    asset = media.ingest("photo.png", image)
    media.process(asset["id"])
    result = media.search(SearchRequest(query="crash"))
    assert len(result["hits"]) == 1
    assert len(result["hits"][0]["evidence"]) == 2
    broken = media.ingest("bad.png", BytesIO(b"not an image"))
    media.process(broken["id"])
    assert media.repository.get(broken["id"])["status"] == "failed"
    assert media.repository.get(broken["id"])["error"]


def test_upload_limits_and_formats(media):
    with pytest.raises(ValueError, match="Unsupported"):
        media.ingest("file.exe", BytesIO(b"x"))
    with pytest.raises(ValueError, match="empty"):
        media.ingest("file.txt", BytesIO())
    media.settings.multimodal_max_upload_mb = 0
    with pytest.raises(OverflowError):
        media.ingest("file.txt", BytesIO(b"x"))


def test_background_worker_recovers_interrupted_job(media):
    asset = media.ingest("report.txt", BytesIO(b"collision evidence"))
    assert media.repository.claim(asset["id"])
    media.start()
    media._executor.shutdown(wait=True)
    assert media.repository.get(asset["id"])["status"] == "ready"


def test_weak_text_matches_do_not_outrank_strong_image_matches(media):
    def is_red(path):
        return Image.open(path).convert("RGB").getpixel((0, 0)) == (255, 0, 0)

    class Scored(FakeInference):
        # The query matches the red photo in CLIP space. Only the blue photo has OCR text,
        # and that text is barely related to the query, like incidental words in real photos.
        def text(self, value, space="text"):
            if space == "clip":
                return [1.0, 0.0]
            return [0.9987, 0.05] if value == "query" else [0.0, 1.0]

        def image(self, path):
            return [1.0, 0.0] if is_red(path) else [0.0, 1.0]

        def ocr(self, path):
            return "" if is_red(path) else "sign"

    media.inference = Scored()
    media.settings.multimodal_ocr = True
    assets = []
    for name, color in (("crash.png", "red"), ("other.png", "blue")):
        buffer = BytesIO()
        Image.new("RGB", (20, 20), color).save(buffer, format="PNG")
        buffer.seek(0)
        assets.append(media.ingest(name, buffer))
    for asset in assets:
        media.process(asset["id"])
    hits = media.search(SearchRequest(query="query", modalities=["image"]))["hits"]
    assert hits[0]["asset"]["name"] == "crash.png"
