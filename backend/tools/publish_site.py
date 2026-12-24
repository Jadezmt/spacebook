"""
Build the frontend and put it in the bucket the stack's distribution serves.

    python tools/publish_site.py                 # from backend/, after `npx cdk deploy`
    python tools/publish_site.py --no-build      # upload frontend/dist as it is

The bucket and the web app's address come from the stack's outputs, so nothing about the
deployment is written down here. The build calls the API under /api of its own address, whatever
a local .env file says.

Files under assets/ have a hash of their content in their name: they are stored to be kept for
a year, because a changed file gets a new name. Everything else (index.html, which names the
current assets) must be asked for again every time, so a new version is live as soon as it is
uploaded and nothing has to be invalidated. Files of an earlier build that the new one no
longer has are deleted last, after the page that referred to them has been replaced.
"""
import argparse
import mimetypes
import os
import subprocess
from pathlib import Path

import boto3

FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend"
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".json": "application/json"}
KEEP_FOR_A_YEAR = "public, max-age=31536000, immutable"
ASK_EVERY_TIME = "no-cache"


def content_type(path: Path) -> str:
    known = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"{known}; charset=utf-8" if known.startswith("text/") or known == "application/json" else known


def cache_control(key: str) -> str:
    return KEEP_FOR_A_YEAR if key.startswith("assets/") else ASK_EVERY_TIME


def plan(dist: Path) -> list:
    """[(key, file)] for every file of the build, the pages last: a page goes live after the files it names."""
    files = sorted((path.relative_to(dist).as_posix(), path) for path in dist.rglob("*") if path.is_file())
    if not any(key == "index.html" for key, _ in files):
        raise SystemExit(f"{dist} has no index.html: build the frontend first")
    return sorted(files, key=lambda entry: (not entry[0].startswith("assets/"), entry[0]))


def publish(bucket: str, dist: Path, s3) -> tuple:
    """Upload the build and remove what it no longer contains. Returns (uploaded, deleted)."""
    files = plan(dist)
    for key, path in files:
        s3.upload_file(str(path), bucket, key, ExtraArgs={
            "ContentType": content_type(path), "CacheControl": cache_control(key),
        })
    current = {key for key, _ in files}
    stale = [
        {"Key": item["Key"]}
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket)
        for item in page.get("Contents", []) if item["Key"] not in current
    ]
    for start in range(0, len(stale), 1000):
        s3.delete_objects(Bucket=bucket, Delete={"Objects": stale[start:start + 1000]})
    return len(files), len(stale)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--stack", default="SpacebookStack")
    parser.add_argument("--no-build", action="store_true", help="upload frontend/dist as it is")
    arguments = parser.parse_args()

    stacks = boto3.client("cloudformation").describe_stacks(StackName=arguments.stack)["Stacks"]
    outputs = {output["OutputKey"]: output["OutputValue"] for output in stacks[0].get("Outputs", [])}
    if "SiteBucketName" not in outputs:
        raise SystemExit(f"{arguments.stack} has no SiteBucketName output: deploy the current stack first")

    if not arguments.no_build:
        subprocess.run(["npm", "run", "build"], cwd=FRONTEND, check=True, env={**os.environ, "VITE_API_URL": "/api"})
    uploaded, deleted = publish(outputs["SiteBucketName"], FRONTEND / "dist", boto3.client("s3"))
    print(f"{uploaded} files uploaded, {deleted} old ones removed")
    print(f"the web app is at {outputs['SiteUrl']}")


if __name__ == "__main__":
    main()
