"""Provision the private bucket and its dedicated application identity."""

import json
import os
import re
import time
from pathlib import Path

from minio import Minio
from minio.credentials import StaticProvider
from minio.error import MinioAdminException, S3Error
from minio.minioadmin import MinioAdmin


def secret(name: str) -> str:
    return (Path("/run/secrets") / name).read_text().strip()


def admin_document(read, name: str) -> dict:
    """Treat only a missing named record as absent."""
    try:
        return json.loads(read(name))
    except MinioAdminException as error:
        if error._code == "404":
            return {}
        raise


def canonical(value):
    """Compare unordered IAM statements, action sets and resource sets."""
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in sorted(value.items())
                if key not in {"Sid", "Id"} or item}
    if isinstance(value, list):
        return sorted(map(canonical, value), key=json.dumps)
    return value


def error_code(error: Exception) -> str:
    """Expose a service error identifier but never response bodies or keys."""
    code = getattr(error, "code", "")
    if isinstance(error, MinioAdminException):
        try:
            code = json.loads(error._body).get("Code", "")
        except (ValueError, AttributeError):
            pass
        code = code or f"HTTP{error._code}"
    return code if isinstance(code, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", code) else type(error).__name__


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
    name = "studio-objects"
    if canonical(admin_document(admin.policy_info, name)) != canonical(policy):
        admin.policy_add(name, policy=policy)
    user = admin_document(admin.user_info, account)
    if user.get("memberOf"):
        raise RuntimeError("The application identity has unexpected group memberships.")
    client = Minio(endpoint, account, secret("app_key"), secure=False)
    if user.get("status") == "enabled" and user.get("policyName") == name:
        try:
            if client.bucket_exists(bucket):
                return
        except S3Error as error:
            if error.code not in {"InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied"}:
                raise
    admin.user_add(account, secret("app_key"))
    admin.policy_set(name, user=account)
    if not client.bucket_exists(bucket):
        raise RuntimeError("Application bucket not available.")


if __name__ == "__main__":
    for attempt in range(3):
        try:
            main()
            break
        except Exception as error:
            code = error_code(error)
            transient = code in {"XMinioWriteQuorum", "XMinioReadQuorum", "ServiceUnavailable",
                                 "XMinioServerNotInitialized", "HTTP502", "HTTP503", "HTTP504", "SlowDown"}
            transient |= isinstance(error, MinioAdminException) and error._code in {"502", "503", "504"}
            if not transient or attempt == 2:
                raise SystemExit(f"Storage initialization failed ({code}).") from None
            print(f"Storage temporarily unavailable ({code}); retrying initialization.", flush=True)
            time.sleep(5 * (attempt + 1))
