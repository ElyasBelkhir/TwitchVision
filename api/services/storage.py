"""
Cloudflare R2 (S3-compatible) Storage Service.
Handles MP4/thumbnail uploads, cached chat/transcript JSON, and presigned download URLs.
"""
import json
from pathlib import Path
from typing import Any, Optional

import boto3
from botocore.config import Config as BotoConfig

from core.config import get_settings


class R2Storage:
    def __init__(self) -> None:
        settings = get_settings()
        self.bucket = settings.R2_BUCKET_NAME
        self.ttl = settings.R2_PRESIGNED_TTL_SECONDS
        self._enabled = bool(
            settings.R2_ENDPOINT_URL
            and settings.R2_ACCESS_KEY_ID
            and settings.R2_SECRET_ACCESS_KEY
        )
        self._client = (
            boto3.client(
                "s3",
                endpoint_url=settings.R2_ENDPOINT_URL,
                aws_access_key_id=settings.R2_ACCESS_KEY_ID,
                aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
                config=BotoConfig(signature_version="s3v4"),
                region_name="auto",
            )
            if self._enabled
            else None
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    def upload_file(self, local_path: Path, r2_key: str, content_type: str = "video/mp4") -> str:
        if not self._client:
            return str(local_path)
        self._client.upload_file(
            str(local_path),
            self.bucket,
            r2_key,
            ExtraArgs={"ContentType": content_type},
        )
        return r2_key

    def upload_json(self, data: Any, r2_key: str) -> str:
        if not self._client:
            return r2_key
        body = json.dumps(data).encode("utf-8")
        self._client.put_object(
            Bucket=self.bucket,
            Key=r2_key,
            Body=body,
            ContentType="application/json",
        )
        return r2_key

    def download_json(self, r2_key: str) -> Optional[Any]:
        if not self._client:
            return None
        resp = self._client.get_object(Bucket=self.bucket, Key=r2_key)
        return json.loads(resp["Body"].read().decode("utf-8"))

    def presigned_url(self, r2_key: str, expires_in: Optional[int] = None) -> str:
        if not self._client:
            return f"/local-media/{r2_key}"
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": r2_key},
            ExpiresIn=expires_in or self.ttl,
        )
