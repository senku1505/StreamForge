"""The transcoding worker: `python manage.py worker`.

It sleeps until the website says there is a job (POST /wake), then works through
the queue. It also looks on its own now and then, in case a wake-up was lost.
Not polling constantly lets the free database sleep.
"""

import hmac
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections, connections

from videos import cleanup, media, queue, storage, transcode

log = logging.getLogger("videos.worker")
wake = threading.Event()


class Handler(BaseHTTPRequestHandler):
    """Hugging Face needs something on the port; it doubles as the doorbell."""

    def reply(self, status, text):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        self.reply(200, "StreamForge worker is running.\n")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        given = self.headers.get("X-Worker-Secret", "")
        if self.path != "/wake":
            self.reply(404, "Not found\n")
        elif not settings.WORKER_SECRET or not hmac.compare_digest(
            given.encode(), settings.WORKER_SECRET.encode()
        ):
            self.reply(403, "Forbidden\n")
        else:
            wake.set()
            self.reply(202, "Waking\n")

    def log_message(self, *args):
        pass


class Heartbeat:
    """Keeps the claim fresh while a slow step runs."""

    def __init__(self, video, every=30):
        self.video, self.every, self.stop = video, every, threading.Event()
        self.thread = threading.Thread(target=self.beat, daemon=True)

    def beat(self):
        try:
            while not self.stop.wait(self.every):
                try:
                    queue.update(self.video)
                except queue.LostClaim:
                    return
                except Exception:
                    log.exception("heartbeat failed")
                    close_old_connections()
        finally:
            connections.close_all()  # this thread's own connection

    def __enter__(self):
        self.thread.start()

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()


def run_one():
    """Claim and finish one job. False when there is nothing to do."""
    video = queue.claim()
    if video is None:
        return False
    log.info("job %s, attempt %s", video.public_id, video.attempts)
    try:
        try:
            with Heartbeat(video):
                transcode.process(video)
            log.info("job %s done", video.public_id)
        except queue.LostClaim:
            raise
        except media.BadVideo as error:
            queue.fail(video, str(error), permanent=True)
            storage.delete(video.source_key)
        except Exception:
            log.exception("job %s failed", video.public_id)
            queue.fail(video, "Something went wrong while processing this video.")
    except queue.LostClaim:
        log.warning("job %s was deleted or taken over", video.public_id)
        cleanup.remove_orphan(video)
    return True


class Command(BaseCommand):
    help = "Process uploaded videos."

    def add_arguments(self, parser):
        parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 7860)))

    def handle(self, *args, port, **options):
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("worker listening on port %s", port)
        while True:
            wake.clear()
            wait = 60  # if the database is unreachable, try again soon
            try:
                close_old_connections()
                cleanup.run_if_due()
                while run_one():
                    pass
                wait = queue.seconds_until_next()
            except Exception:
                log.exception("worker loop")
            finally:
                connections.close_all()  # let the database go to sleep
            wake.wait(wait)
