"""Provision the private bucket and its dedicated application identity."""

import os
from pathlib import Path

from minio import Minio
from minio.credentials import StaticProvider
from minio.minioadmin import MinioAdmin


def secret(name: str) -> str:
    return (Path("/run/secrets") / name).read_text().strip()


def main() -> None:
    endpoint = os.getenv("PI_MINIO_ENDPOINT", "minio:9000")
    bucket = os.environ["PI_MINIO_BUCKET"]
    root = StaticProvider(secret("root_id"), secret("root_key"))
    s3 = Minio(endpoint, credentials=root, secure=False)
    if not s3.bucket_exists(bucket):
        s3.make_bucket(bucket)
    admin = MinioAdmin(endpoint=endpoint, credentials=root, secure=False)
    account = secret("app_id")
    arn = f"arn:aws:s3:::{bucket}"
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation",
             "s3:ListBucketMultipartUploads"], "Resource": [arn]},
            {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject",
             "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"], "Resource": [f"{arn}/*"]},
        ],
    }
    admin.policy_add("studio-objects", policy=policy)
    admin.user_add(account, secret("app_key"))
    admin.policy_set("studio-objects", user=account)
    if not Minio(endpoint, account, secret("app_key"), secure=False).bucket_exists(bucket):
        raise RuntimeError("Application bucket not available.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Admin diagnostics can include the account ID; never log the payload.
        raise SystemExit(f"Storage initialization failed ({type(error).__name__}).") from None
