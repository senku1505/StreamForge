"""Shared setup: a fake S3 (moto) so tests touch no real storage."""

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from moto import mock_aws

from videos import storage
from videos.models import Video

FAKE_S3 = {
    "S3_ENDPOINT_URL": "", "S3_PUBLIC_ENDPOINT_URL": "", "S3_REGION": "us-east-1",
    "S3_BUCKET": "test", "S3_ACCESS_KEY_ID": "test", "S3_SECRET_ACCESS_KEY": "test",
    "WORKER_URL": "", "DEBUG": False, "SECURE_PROXY_SSL_HEADER": None,
}


class StorageMixin:
    def setUp(self):
        super().setUp()
        self.aws = mock_aws()
        self.aws.start()
        self.addCleanup(self.aws.stop)
        storage.reset()
        self.addCleanup(storage.reset)
        storage.client().create_bucket(Bucket=settings.S3_BUCKET)

    def put(self, key, body=b"x"):
        storage.client().put_object(Bucket=settings.S3_BUCKET, Key=key, Body=body)


@override_settings(**FAKE_S3)
class Base(StorageMixin, TestCase):
    def user(self, name="alice"):
        return User.objects.create_user(name, password="correct-horse-9")

    def video(self, owner, **fields):
        fields.setdefault("title", "A video")
        fields.setdefault("status", Video.Status.DONE)
        return Video.objects.create(owner=owner, **fields)
