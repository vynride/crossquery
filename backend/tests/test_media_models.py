"""Opt-in smoke tests for the actual CPU models; downloads are cached locally."""

import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.config import Settings
from app.multimodal.inference import LocalInference

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MEDIA_MODELS") != "1", reason="Set RUN_MEDIA_MODELS=1 to load real CPU models"
)


def test_real_text_clip_ocr_and_whisper(tmp_path):
    model = LocalInference(Settings())
    document = model.text("A vehicle collision caused damage to the car.")
    query = model.text("automobile accident")
    unrelated = model.text("A recipe for baking chocolate cookies.")
    dot = lambda a, b: sum(x * y for x, y in zip(a, b, strict=True))
    assert dot(document, query) > dot(unrelated, query)
    red, blue = tmp_path / "red.png", tmp_path / "blue.png"
    Image.new("RGB", (224, 224), "red").save(red)
    Image.new("RGB", (224, 224), "blue").save(blue)
    red_vector, blue_vector = model.image(red), model.image(blue)
    color_query = model.text("a red square", "clip")
    assert dot(red_vector, color_query) > dot(blue_vector, color_query)
    scanned = tmp_path / "scan.png"
    page = Image.new("RGB", (1000, 200), "white")
    font = ImageFont.load_default(size=40)
    ImageDraw.Draw(page).text(
        (30, 60), "Claim CL-2024-00001 accident report", fill="black", font=font
    )
    page.save(scanned)
    assert "accident" in model.ocr(scanned).lower()
    audio = Path(__file__).resolve().parents[2] / "data/multimodal/smoke/jfk.wav"
    if not audio.exists():
        from urllib.request import urlretrieve

        audio.parent.mkdir(parents=True, exist_ok=True)
        urlretrieve(
            "https://raw.githubusercontent.com/ggerganov/whisper.cpp/master/samples/jfk.wav", audio
        )
    transcript = " ".join(item["text"] for item in model.transcribe(audio))
    assert "country" in transcript.lower()

    # Exercise the actual indexing/retrieval service, not only individual model calls.
    from io import BytesIO

    from app.multimodal.models import SearchRequest
    from app.multimodal.service import MediaService

    settings = Settings(multimodal_data_dir=str(tmp_path / "library"))
    media = MediaService(settings, inference=model)
    pdf = tmp_path / "report.pdf"
    page.save(pdf)
    with pdf.open("rb") as source:
        scanned_asset = media.ingest("report.pdf", source, "claim", "CL-2024-00001")
    media.process(scanned_asset["id"])
    assert media.repository.get(scanned_asset["id"])["status"] == "ready"
    result = media.search(SearchRequest(query="accident report", modalities=["document"]))
    assert result["hits"][0]["asset"]["id"] == scanned_asset["id"]
    assert result["hits"][0]["page"] == 1
    document_asset = media.ingest("statement.txt", BytesIO(b"A car collision damaged the vehicle"))
    media.process(document_asset["id"])
    assert media.search(SearchRequest(query="automobile crash", modalities=["document"]))["hits"]
    media.close()
