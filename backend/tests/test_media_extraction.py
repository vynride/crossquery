import subprocess
from pathlib import Path

from PIL import Image

from app.config import Settings
from app.multimodal.extraction import Extractor


class Inference:
    def ocr(self, path):
        return "Claim number CL-1"

    def transcribe(self, path):
        return [{"text": "The vehicle was damaged", "start": 0.0, "end": 1.0}]


def test_image_and_documents(tmp_path):
    extractor = Extractor(Inference(), Settings())
    image = tmp_path / "photo.png"
    Image.new("RGB", (20, 20), "red").save(image)
    assert extractor.extract(image, "image", tmp_path)[0].text == "Claim number CL-1"
    document = tmp_path / "statement.txt"
    document.write_text("The accident happened yesterday.")
    assert extractor.extract(document, "document", tmp_path)[0].text.startswith("The accident")


def test_real_video_frames_and_audio_decode(tmp_path):
    extractor = Extractor(Inference(), Settings(multimodal_frame_interval=0.5))
    video = tmp_path / "dashcam.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=64x64:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-shortest",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
    )
    parts = extractor.extract(video, "video", tmp_path)
    assert len([part for part in parts if part.image_path]) == 2
    assert parts[-1].text == "The vehicle was damaged"
    assert parts[-1].start == 0
    assert Path(parts[0].image_path).is_file()
