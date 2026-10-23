"""Browser-test fixture writer: data goes to MinIO directly, never through the app."""

import json
import sys
from io import BytesIO
from pathlib import Path

from minio import Minio

client = Minio(
    "localhost:59000",
    access_key="crossquery",
    secret_key="crossquery-local-dev",
    secure=False,
)
action, bucket = sys.argv[1:3]
if not bucket.startswith("browser-test-"):
    raise SystemExit("Only browser-test buckets are allowed")
if action == "create":
    client.make_bucket(bucket)
    suffix = bucket.removeprefix("browser-test-")
    key = f"claims/CL-2024-90001/statement-{suffix}.txt"
    image_key = f"claims/CL-2024-90001/visual-{suffix}.png"
    data = b"A rear-end vehicle collision damaged the policyholder's car. Existing bucket evidence."
    client.put_object(bucket, key, BytesIO(data), len(data), content_type="text/plain")
    image = Path(__file__).with_name("red.png").read_bytes()
    client.put_object(
        bucket, image_key, BytesIO(image), len(image), content_type="image/png"
    )
    print(
        json.dumps(
            {
                "bucket": bucket,
                "prefix": "claims/",
                "claim": "CL-2024-90001",
                "document_key": key,
                "document_name": key.rsplit("/", 1)[1],
                "image_name": image_key.rsplit("/", 1)[1],
            }
        )
    )
elif action == "add":
    key, content = sys.argv[3:5]
    data = content.encode()
    client.put_object(bucket, key, BytesIO(data), len(data), content_type="text/plain")
elif action == "delete":
    for item in client.list_objects(bucket, recursive=True):
        client.remove_object(bucket, item.object_name)
    client.remove_bucket(bucket)
