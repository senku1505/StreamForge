"""Tell the worker there is something to do."""

import logging
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)


def wake_worker():
    """Best effort. The job is already saved, and the worker also checks by itself."""
    if not settings.WORKER_URL:
        return
    request = urllib.request.Request(
        settings.WORKER_URL.rstrip("/") + "/wake",
        method="POST",
        headers={"X-Worker-Secret": settings.WORKER_SECRET},
    )
    try:
        urllib.request.urlopen(request, timeout=4).close()
    except OSError as error:
        log.warning("could not wake the worker: %s", error)
