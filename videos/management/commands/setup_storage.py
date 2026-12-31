"""Create the bucket if needed and let the website's pages talk to it (CORS).

    python manage.py setup_storage https://your-app.vercel.app

With Cloudflare R2 this needs an API token that may edit the bucket. Otherwise paste
the same rule into the bucket's CORS settings in the dashboard.
"""

import json

from botocore.exceptions import ClientError
from django.conf import settings
from django.core.management.base import BaseCommand

from videos import storage


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("origins", nargs="+", help="Addresses the website is served from")

    def handle(self, *args, origins, **options):
        s3 = storage.client()
        try:
            s3.head_bucket(Bucket=settings.S3_BUCKET)
        except ClientError:
            s3.create_bucket(Bucket=settings.S3_BUCKET)
            self.stdout.write(f"created bucket {settings.S3_BUCKET}")
        rules = [{
            "AllowedOrigins": [origin.rstrip("/") for origin in origins],
            "AllowedMethods": ["GET", "PUT"],
            "AllowedHeaders": ["content-type"],
            "MaxAgeSeconds": 3600,
        }]
        s3.put_bucket_cors(Bucket=settings.S3_BUCKET, CORSConfiguration={"CORSRules": rules})
        self.stdout.write("CORS rule set:\n" + json.dumps(rules, indent=2))
