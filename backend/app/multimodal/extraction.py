"""Bounded extraction with page numbers and timestamps retained as evidence."""

import json
import math
import subprocess
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from app.multimodal.models import ExtractedPart

FORMATS = {
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".bmp": ("image", "image/bmp"),
    ".wav": ("audio", "audio/wav"),
    ".mp3": ("audio", "audio/mpeg"),
    ".m4a": ("audio", "audio/mp4"),
    ".ogg": ("audio", "audio/ogg"),
    ".flac": ("audio", "audio/flac"),
    ".mp4": ("video", "video/mp4"),
    ".webm": ("video", "video/webm"),
    ".mov": ("video", "video/quicktime"),
    ".mkv": ("video", "video/x-matroska"),
    ".txt": ("document", "text/plain"),
    ".md": ("document", "text/plain"),
    ".csv": ("document", "text/csv"),
    ".json": ("document", "application/json"),
    ".pdf": ("document", "application/pdf"),
    ".docx": (
        "document",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
}


def chunks(text: str, size=800, overlap=100) -> list[str]:
    text = text.strip()
    if len(text) > 500_000:
        raise ValueError("Document exceeds 500,000 extracted characters")
    return [text[start : start + size] for start in range(0, len(text), size - overlap)]


def run_media(arguments: list[str]) -> str:
    try:
        return subprocess.run(
            arguments, check=True, capture_output=True, text=True, timeout=120
        ).stdout
    except FileNotFoundError as exc:
        raise RuntimeError("FFmpeg and ffprobe must be installed for audio/video indexing") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Media decoding failed: {exc.stderr[-400:]}") from exc


class Extractor:
    def __init__(self, inference, settings):
        self.inference, self.settings = inference, settings

    def extract(self, path: Path, modality: str, workspace: Path) -> list[ExtractedPart]:
        if modality == "document":
            return self._document(path, workspace)
        if modality == "image":
            from PIL import Image

            with Image.open(path) as image:
                if image.width * image.height > 20_000_000:
                    raise ValueError("Image exceeds 20 million pixels")
                image.verify()
            return [ExtractedPart(image_path=str(path), text=self.inference.ocr(path))]
        probe = json.loads(
            run_media(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_format",
                    "-show_streams",
                    "-of",
                    "json",
                    str(path),
                ]
            )
        )
        duration = float(probe.get("format", {}).get("duration", 0))
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Media duration is unavailable or invalid")
        if duration > self.settings.multimodal_max_duration:
            raise ValueError(f"Media exceeds {self.settings.multimodal_max_duration} seconds")
        parts = []
        streams = {stream["codec_type"] for stream in probe["streams"]}
        if modality == "video":
            if "video" not in streams:
                raise ValueError("File has no video stream")
            interval = max(
                self.settings.multimodal_frame_interval,
                duration / self.settings.multimodal_max_frames,
            )
            for index in range(
                min(math.ceil(duration / interval), self.settings.multimodal_max_frames)
            ):
                timestamp = index * interval
                frame = workspace / f"frame-{index}.jpg"
                run_media(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-ss",
                        str(timestamp),
                        "-i",
                        str(path),
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=640:-2",
                        str(frame),
                    ]
                )
                if frame.exists():
                    parts.append(
                        ExtractedPart(
                            image_path=str(frame),
                            start=timestamp,
                            end=min(duration, timestamp + interval),
                        )
                    )
        if "audio" in streams:
            audio = workspace / "audio.wav"
            run_media(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-vn",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    str(audio),
                ]
            )
            parts.extend(ExtractedPart(**segment) for segment in self.inference.transcribe(audio))
        elif modality == "audio":
            raise ValueError("File has no audio stream")
        return parts

    def _document(self, path: Path, workspace: Path) -> list[ExtractedPart]:
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(path)
            if len(reader.pages) > 100:
                raise ValueError("PDF exceeds 100 pages")
            parts = []
            for index, page in enumerate(reader.pages):
                text = page.extract_text() or ""
                if text.strip():
                    parts.extend(
                        ExtractedPart(text=chunk, page=index + 1) for chunk in chunks(text)
                    )
                else:
                    import pypdfium2 as pdfium

                    with pdfium.PdfDocument(path) as document:
                        raster = document[index]
                        bitmap = raster.render(scale=min(1.5, 1600 / max(raster.get_size())))
                        image = workspace / f"page-{index}.png"
                        bitmap.to_pil().save(image)
                        bitmap.close()
                        raster.close()
                    parts.append(
                        ExtractedPart(
                            text=self.inference.ocr(image), image_path=str(image), page=index + 1
                        )
                    )
            return parts
        if path.suffix.lower() == ".docx":
            with ZipFile(path) as archive:
                member = archive.getinfo("word/document.xml")
                if member.file_size > 20_000_000:
                    raise ValueError("DOCX content exceeds 20 MB")
                root = ElementTree.fromstring(archive.read(member))
                text = "\n".join(node.text or "" for node in root.iter() if node.tag.endswith("}t"))
        else:
            text = path.read_text(encoding="utf-8-sig")
        return [ExtractedPart(text=chunk) for chunk in chunks(text)]
