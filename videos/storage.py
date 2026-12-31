"""Every call to object storage (Cloudflare R2 or another S3-compatible service).

The bucket is private. Browsers reach single files through short-lived signed URLs.
"""

from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from django.conf import settings


def _make_client(endpoint):
    return boto3.client(
        "s3",
        endpoint_url=endpoint or None,
        aws_access_key_id=settings.S3_ACCESS_KEY_ID or None,
        aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY or None,
        region_name=settings.S3_REGION,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            # R2 rejects the extra checksums newer boto3 versions add by default.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


@lru_cache
def client():
    return _make_client(settings.S3_ENDPOINT_URL)


@lru_cache
def signer():
    """Signing is local maths; no request is made. It only differs in the host used."""
    return _make_client(settings.S3_PUBLIC_ENDPOINT_URL or settings.S3_ENDPOINT_URL)


def reset():
    client.cache_clear()
    signer.cache_clear()


def presign_upload(key, size, content_type, expires=3600):
    """A URL the browser can PUT one file to. The size is part of the signature."""
    params = {"Bucket": settings.S3_BUCKET, "Key": key, "ContentLength": size, "ContentType": content_type}
    return signer().generate_presigned_url("put_object", Params=params, ExpiresIn=expires)


def presign_get(key, expires=6 * 3600):
    params = {"Bucket": settings.S3_BUCKET, "Key": key}
    return signer().generate_presigned_url("get_object", Params=params, ExpiresIn=expires)


def size(key):
    """Bytes stored under `key`, or None if there is nothing there."""
    try:
        return client().head_object(Bucket=settings.S3_BUCKET, Key=key)["ContentLength"]
    except ClientError as error:
        if error.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def download(key, path):
    client().download_file(settings.S3_BUCKET, key, str(path))


def upload(path, key, content_type):
    client().upload_file(str(path), settings.S3_BUCKET, key, ExtraArgs={"ContentType": content_type})


def delete(key):
    client().delete_object(Bucket=settings.S3_BUCKET, Key=key)


def keys(prefix):
    pages = client().get_paginator("list_objects_v2").paginate(Bucket=settings.S3_BUCKET, Prefix=prefix)
    return [item["Key"] for page in pages for item in page.get("Contents", [])]


def delete_prefix(prefix):
    pages = client().get_paginator("list_objects_v2").paginate(Bucket=settings.S3_BUCKET, Prefix=prefix)
    for page in pages:
        keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
        if keys:  # a page holds at most 1000, the most one delete call accepts
            client().delete_objects(Bucket=settings.S3_BUCKET, Delete={"Objects": keys})
