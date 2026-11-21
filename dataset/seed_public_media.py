"""Seed local MinIO with openly licensed claim evidence from Wikimedia Commons.

Photos and a crash-test video are matched to real claims of the right policy type in the
seeded insurance database. Only public-domain and Creative Commons files are used; the
source page, author and license are stored as object metadata and in
dataset/generated/public-media-attribution.json. Two synthetic claimant voicemails are
added with macOS `say` when it is available.

Run after `dataset/generate_media.py --connect`, which creates the read-only demo account
and connects the `crossquery-demo/` prefix; the app indexes new objects on its next sync.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import unicodedata
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from minio import Minio
from sqlalchemy import create_engine, text

from app.config import get_settings

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "public-media-cache"
ATTRIBUTION = ROOT / "dataset" / "generated" / "public-media-attribution.json"
API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "crossquery-demo-seeder/0.1 (local demo data)"}
LICENSES = re.compile(r"^(public domain|pd|cc0|cc by(-sa)? [0-9.]+)", re.IGNORECASE)

# (policy type, search query or exact Commons titles, files to take, caption for the claim note)
IMAGE_SETS = [
    ("auto", "rear-end collision", 2, "rear-end collision damage to the vehicle"),
    ("auto", "car accident damage", 3, "vehicle damaged in a road accident"),
    ("home", "flooded house interior", 2, "flood water damage inside the home"),
    ("home", "FEMA hail damaged roof", 2, "hail damage to the roof"),
    (
        "home",
        [
            "File:Burned house in Hamina, interior.JPG",
            "File:Burnt-out houses, Bedford Street - geograph.org.uk - 917168.jpg",
        ],
        2,
        "fire damage to the house",
    ),
    ("health", "hospital emergency room", 2, "emergency room treatment"),
    ("travel", "damaged suitcase luggage", 2, "damaged luggage during travel"),
]
VIDEO = ("auto", "NHTSA crash test", "crash test footage of a frontal collision")
VOICEMAILS = [
    (
        "auto",
        (
            "Hi, this is a message about my car insurance claim. Someone rear-ended my car at a red "
            "light this morning. The rear bumper is crushed and the trunk will not close. I have "
            "photos of the damage and the other driver's details."
        ),
    ),
    (
        "home",
        (
            "Hello, I am calling about my home insurance claim. A pipe burst in the kitchen overnight "
            "and the floor and lower cabinets are flooded. I have shut off the water and taken "
            "pictures of the water damage."
        ),
    ),
]


def ascii_meta(value: str, limit: int = 200) -> str:
    """S3 user metadata must be ASCII; strip HTML and accents."""
    value = html.unescape(re.sub(r"<[^>]+>", "", value or ""))
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return " ".join(value.split())[:limit]


def slug(title: str) -> str:
    stem = Path(title.removeprefix("File:")).stem
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")[:60]


def commons_search(
    client: httpx.Client, query: str | list[str], filetype: str, limit: int
) -> list[dict]:
    if isinstance(query, list):
        lookup: dict = {"titles": "|".join(query)}
    else:
        lookup = {
            "generator": "search",
            "gsrnamespace": 6,
            "gsrsearch": f"{query} filetype:{filetype}",
            "gsrlimit": 20,
        }
    params = {
        "action": "query",
        "format": "json",
        **lookup,
        "prop": "imageinfo|videoinfo",
        "iiprop": "url|mime|extmetadata",
        "iiurlwidth": 1280,
        "iiextmetadatafilter": "LicenseShortName|Artist|ImageDescription",
        "viprop": "derivatives",
    }
    pages = client.get(API, params=params).json().get("query", {}).get("pages", {})
    results = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        license_name = meta.get("LicenseShortName", {}).get("value", "")
        if not LICENSES.match(license_name.strip()):
            continue
        results.append(
            {
                "title": page["title"],
                "page": info.get("descriptionurl", ""),
                "thumb": info.get("thumburl") or info.get("url"),
                "license": license_name,
                "artist": ascii_meta(meta.get("Artist", {}).get("value", "")),
                "description": ascii_meta(meta.get("ImageDescription", {}).get("value", ""), 400),
                "derivatives": (page.get("videoinfo") or [{}])[0].get("derivatives", []),
            }
        )
        if len(results) == limit:
            break
    return results


def download(client: httpx.Client, url: str, name: str) -> bytes:
    path = CACHE / name
    if not path.exists():
        response = client.get(url, follow_redirects=True, timeout=300)
        response.raise_for_status()
        path.write_bytes(response.content)
    return path.read_bytes()


def claims_by_type(url: str) -> dict[str, list[str]]:
    engine = create_engine(url)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT p.policy_type, c.claim_no FROM claims c "
                "JOIN policies p USING (policy_id) ORDER BY c.claim_no"
            )
        )
        grouped: dict[str, list[str]] = {}
        for policy_type, claim_no in rows:
            grouped.setdefault(policy_type, []).append(claim_no)
    engine.dispose()
    return grouped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", default="crossquery-media")
    parser.add_argument("--prefix", default="crossquery-demo/")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.minio_endpoint.startswith(("localhost:", "127.0.0.1:")):
        raise SystemExit("Demo seeding is restricted to the local MinIO instance")
    minio = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )
    if not minio.bucket_exists(args.bucket):
        minio.make_bucket(args.bucket)
    prefix = args.prefix.rstrip("/") + "/"
    CACHE.mkdir(parents=True, exist_ok=True)
    claims = claims_by_type(settings.src_pg_url)
    # Skip the first claims so this media does not mix with generate_media.py's fixture claim.
    cursor = {kind: 5 for kind in claims}
    attribution: list[dict] = []

    def next_claim(kind: str) -> str:
        claim = claims[kind][cursor[kind]]
        cursor[kind] += 1
        return claim

    def put(key: str, data: bytes, mime: str, meta: dict[str, str]) -> None:
        minio.put_object(
            args.bucket, key, BytesIO(data), len(data), content_type=mime, metadata=meta
        )
        print(f"  {key} ({len(data) // 1024} KB)")

    with httpx.Client(headers=HEADERS, timeout=60) as client:
        for kind, query, count, caption in IMAGE_SETS:
            for item in commons_search(client, query, "bitmap", count):
                claim = next_claim(kind)
                name = slug(item["title"]) + ".jpg"
                data = download(client, item["thumb"], name)
                base = f"{prefix}claims/{claim}/"
                meta = {
                    "claim-no": claim,
                    "source-url": item["page"],
                    "license": ascii_meta(item["license"]),
                    "author": item["artist"] or "unknown",
                }
                put(base + name, data, "image/jpeg", meta)
                note = (
                    f"Claim {claim} ({kind} policy). Photo evidence submitted: {caption}. "
                    f"Image: {item['description'] or item['title']}. "
                    f"Source: Wikimedia Commons, {item['license']}."
                )
                put(base + "photo-note.txt", note.encode(), "text/plain", {"claim-no": claim})
                attribution.append({"claim_no": claim, "object": base + name, **meta})

        kind, query, caption = VIDEO
        videos = commons_search(client, query, "video", 5)
        for item in videos:
            webm = sorted(
                (d for d in item["derivatives"] if d.get("type", "").startswith("video/webm")),
                key=lambda d: int(d.get("height") or d.get("width") or 9999),
            )
            webm = [d for d in webm if int(d.get("height") or 0) >= 240] or webm
            if not webm:
                continue
            claim = next_claim(kind)
            name = slug(item["title"]) + ".webm"
            data = download(client, webm[0]["src"], name)
            base = f"{prefix}claims/{claim}/"
            meta = {
                "claim-no": claim,
                "source-url": item["page"],
                "license": ascii_meta(item["license"]),
                "author": item["artist"] or "unknown",
            }
            put(base + name, data, "video/webm", meta)
            note = f"Claim {claim} ({kind} policy). Video evidence: {caption}. {item['title']}."
            put(base + "video-note.txt", note.encode(), "text/plain", {"claim-no": claim})
            attribution.append({"claim_no": claim, "object": base + name, **meta})
            break

    if shutil.which("say") and shutil.which("ffmpeg"):
        with TemporaryDirectory(prefix="crossquery-voice-") as temporary:
            for kind, script in VOICEMAILS:
                claim = next_claim(kind)
                aiff, wav = Path(temporary) / "voice.aiff", Path(temporary) / "voice.wav"
                subprocess.run(["say", "-o", str(aiff), script], check=True)
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-y",
                        "-i",
                        str(aiff),
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        str(wav),
                    ],
                    check=True,
                )
                key = f"{prefix}claims/{claim}/claimant-voicemail.wav"
                meta = {"claim-no": claim, "source": "synthetic text-to-speech"}
                put(key, wav.read_bytes(), "audio/wav", meta)
                attribution.append({"claim_no": claim, "object": key, **meta})
    else:
        print("Skipping voicemails: macOS `say` or ffmpeg is not available")

    ATTRIBUTION.parent.mkdir(parents=True, exist_ok=True)
    ATTRIBUTION.write_text(json.dumps(attribution, indent=2))
    print(f"Seeded {len(attribution)} media items; attribution in {ATTRIBUTION.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
