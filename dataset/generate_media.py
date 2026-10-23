"""Seed an existing local MinIO datastore with demo evidence, outside the application API."""

import argparse
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import wrap
from urllib.request import urlretrieve

from app.config import get_settings
from minio import Minio
from minio.credentials import StaticProvider
from minio.minioadmin import MinioAdmin
from PIL import Image, ImageDraw, ImageFont

READER = "crossquery-demo-reader"
READER_SECRET = "crossquery-demo-readonly-local"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", default="crossquery-media")
    parser.add_argument("--prefix", default="crossquery-demo/")
    parser.add_argument("--include-audio", action="store_true")
    parser.add_argument(
        "--connect",
        action="store_true",
        help="Connect the already-seeded bucket to the local API",
    )
    args = parser.parse_args()
    settings = get_settings()
    if not settings.minio_endpoint.startswith(("localhost:", "127.0.0.1:")):
        raise SystemExit("Demo seeding is restricted to the local MinIO instance")
    client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )
    if not client.bucket_exists(args.bucket):
        client.make_bucket(args.bucket)
    prefix = args.prefix.rstrip("/") + "/"
    claim = "CL-2024-00001"
    base = prefix + f"claims/{claim}/"
    metadata = {"claim-no": claim}
    count = 0

    def put(key, data, mime, meta=metadata):
        nonlocal count
        client.put_object(
            args.bucket, key, BytesIO(data), len(data), content_type=mime, metadata=meta
        )
        count += 1

    report = f"Synthetic insurance evidence for claim {claim}. A rear-end collision damaged the rear bumper of a blue car. The driver reported a low-speed impact at an intersection. This is generated demonstration data."
    put(base + "accident-report.txt", report.encode(), "text/plain")
    scene = Image.new("RGB", (960, 500), "#fffaeb")
    draw = ImageDraw.Draw(scene)
    font = ImageFont.load_default(size=28)
    draw.text(
        (25, 25),
        f"Synthetic collision illustration / {claim}",
        fill="#1f1f1f",
        font=font,
    )
    draw.rectangle((0, 310, 960, 500), fill="#6a6a6a")
    draw.rounded_rectangle((250, 230, 700, 350), radius=25, fill="#1869bd")
    draw.polygon([(330, 230), (380, 160), (560, 160), (630, 230)], fill="#1869bd")
    draw.polygon([(355, 220), (390, 175), (550, 175), (600, 220)], fill="#d6edff")
    for x in (350, 610):
        draw.ellipse((x - 40, 310, x + 40, 390), fill="#1f1f1f")
    draw.line((250, 280, 285, 315, 250, 335, 280, 350), fill="#fa520f", width=12)
    image = BytesIO()
    scene.save(image, format="PNG")
    put(base + "collision-illustration.png", image.getvalue(), "image/png")
    page = Image.new("RGB", (1240, 800), "white")
    document = ImageDraw.Draw(page)
    document.text(
        (60, 50),
        "Synthetic insurance statement",
        fill="black",
        font=ImageFont.load_default(size=44),
    )
    for line, text in enumerate(wrap(report, 58)):
        document.text(
            (60, 150 + line * 60),
            text,
            fill="black",
            font=ImageFont.load_default(size=30),
        )
    pdf = BytesIO()
    page.save(pdf, format="PDF")
    put(base + "scanned-statement.pdf", pdf.getvalue(), "application/pdf")
    with TemporaryDirectory(prefix="crossquery-seed-") as temporary:
        image_path, video_path = (
            Path(temporary) / "scene.png",
            Path(temporary) / "blue-car-scene.webm",
        )
        scene.save(image_path)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-loop",
                "1",
                "-i",
                str(image_path),
                "-t",
                "3",
                "-r",
                "5",
                "-c:v",
                "libvpx-vp9",
                "-pix_fmt",
                "yuv420p",
                str(video_path),
            ],
            check=True,
        )
        put(base + "blue-car-scene.webm", video_path.read_bytes(), "video/webm")
    if args.include_audio:
        audio = Path(__file__).resolve().parents[1] / "data/multimodal/smoke/jfk.wav"
        if not audio.exists():
            audio.parent.mkdir(parents=True, exist_ok=True)
            urlretrieve(
                "https://raw.githubusercontent.com/ggerganov/whisper.cpp/master/samples/jfk.wav",
                audio,
            )
        put(
            prefix + "reference/jfk-public-speech.wav",
            audio.read_bytes(),
            "audio/wav",
            {"entity-type": "reference", "entity-id": "JFK-1961"},
        )
    admin = MinioAdmin(
        endpoint=settings.minio_endpoint,
        secure=settings.minio_secure,
        credentials=StaticProvider(
            settings.minio_access_key, settings.minio_secret_key
        ),
    )
    policy = "crossquery-demo-reader"
    admin.user_add(READER, READER_SECRET)
    admin.policy_add(
        policy,
        policy={
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
                    "Resource": [f"arn:aws:s3:::{args.bucket}"],
                },
                {
                    "Effect": "Allow",
                    "Action": ["s3:GetObject"],
                    "Resource": [f"arn:aws:s3:::{args.bucket}/{prefix}*"],
                },
            ],
        },
    )
    admin.attach_policy([policy], user=READER)
    print(
        f"Seeded {count} datastore objects in {args.bucket}/{prefix}; read-only demo account is ready."
    )
    if args.connect:
        import httpx

        response = httpx.post(
            "http://localhost:8000/multimodal/sources",
            json={
                "name": "minio:insurance-evidence",
                "endpoint": settings.minio_endpoint,
                "access_key": READER,
                "secret_key": READER_SECRET,
                "bucket": args.bucket,
                "prefix": prefix,
                "secure": settings.minio_secure,
            },
            timeout=30,
        )
        response.raise_for_status()
        print(
            f"Connected source {response.json()['id']}; the app will discover and index its existing objects."
        )


if __name__ == "__main__":
    main()
