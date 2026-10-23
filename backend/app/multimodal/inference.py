"""Lazy CPU inference. No model downloads or allocations during API startup."""

from pathlib import Path
from threading import RLock


class LocalInference:
    def __init__(self, settings):
        self.settings = settings
        self._models = {}
        self._lock = RLock()

    def model_id(self, space: str) -> str:
        return (
            self.settings.multimodal_clip_model
            if space == "clip"
            else self.settings.multimodal_text_model
        )

    def _encoder(self, space: str):
        with self._lock:
            if space not in self._models:
                try:
                    import torch
                    from sentence_transformers import SentenceTransformer
                except ImportError as exc:
                    raise RuntimeError(
                        "Install local models: cd backend && uv sync --extra multimodal"
                    ) from exc
                torch.set_num_threads(self.settings.multimodal_cpu_threads)
                self._models[space] = SentenceTransformer(
                    self.model_id(space),
                    device="cpu",
                    cache_folder=self.settings.multimodal_model_dir,
                )
            return self._models[space]

    def text(self, text: str, space: str = "text") -> list[float]:
        with self._lock:
            # CLIP has a small text context; document chunks use the sentence encoder.
            value = text[:200] if space == "clip" else text
            return self._encoder(space).encode(value, normalize_embeddings=True).tolist()

    def image(self, path: Path) -> list[float]:
        from PIL import Image, ImageOps

        with self._lock, Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            return self._encoder("clip").encode(image, normalize_embeddings=True).tolist()

    def transcribe(self, path: Path) -> list[dict]:
        with self._lock:
            if "whisper" not in self._models:
                try:
                    from faster_whisper import WhisperModel
                except ImportError as exc:
                    raise RuntimeError("Install local models: uv sync --extra multimodal") from exc
                self._models["whisper"] = WhisperModel(
                    self.settings.multimodal_whisper_model,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=self.settings.multimodal_cpu_threads,
                    download_root=self.settings.multimodal_model_dir,
                )
            segments, _ = self._models["whisper"].transcribe(str(path), beam_size=1)
            return [
                {"text": segment.text.strip(), "start": segment.start, "end": segment.end}
                for segment in segments
                if segment.text.strip()
            ]

    def ocr(self, path: Path) -> str:
        if not self.settings.multimodal_ocr:
            return ""
        with self._lock:
            if "ocr" not in self._models:
                try:
                    from rapidocr_onnxruntime import RapidOCR
                except ImportError as exc:
                    raise RuntimeError("Install local OCR: uv sync --extra multimodal") from exc
                self._models["ocr"] = RapidOCR(
                    intra_op_num_threads=self.settings.multimodal_cpu_threads
                )
            result, _ = self._models["ocr"](str(path))
            return "\n".join(item[1] for item in (result or []))
