"""A Content Security Policy: the browser may only run our own script files.

If user text ever reached the page as HTML, this still stops it running.
"""

from urllib.parse import urlsplit

from django.conf import settings


def content_security_policy(get_response):
    def middleware(request):
        response = get_response(request)
        endpoint = settings.S3_PUBLIC_ENDPOINT_URL or settings.S3_ENDPOINT_URL
        parts = urlsplit(endpoint)
        files = f"{parts.scheme}://{parts.netloc}" if parts.netloc else "https:"
        response["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            f"img-src 'self' data: {files}; media-src 'self' blob: {files}; "
            f"connect-src 'self' {files}; worker-src 'self' blob:; object-src 'none'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    return middleware
