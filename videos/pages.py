"""The HTML pages and the streaming playlists."""

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from . import media, storage
from .models import Video
from .users import can_view, is_guest


def site_context(request):
    return {
        "is_guest": is_guest(request.user),
        "max_upload_mb": settings.MAX_UPLOAD_BYTES // 1024 // 1024,
        "max_minutes": settings.MAX_DURATION_SECONDS // 60,
        "guest_hours": settings.GUEST_TTL_HOURS,
    }


def page(template):
    @ensure_csrf_cookie
    def view(request):
        return render(request, f"videos/{template}.html")

    return view


@ensure_csrf_cookie
def studio(request):
    if not request.user.is_authenticated:
        return redirect("/login/?next=/studio/")
    return render(request, "videos/studio.html")


def visible_video(request, public_id):
    video = get_object_or_404(Video.objects.select_related("owner"), public_id=public_id)
    if not can_view(request.user, video):
        raise Http404  # do not reveal that a private video exists
    return video


@ensure_csrf_cookie
def watch(request, public_id):
    video = visible_video(request, public_id)
    done = video.status == Video.Status.DONE
    return render(request, "videos/watch.html", {
        "video": video,
        "poster": storage.presign_get(video.prefix + "thumb.jpg") if done else "",
        "renditions": video.renditions.all(),
        "mine": video.owner_id == request.user.id,
    })


def playlist_response(text, content_type="application/vnd.apple.mpegurl"):
    return HttpResponse(text, content_type=content_type)


def finished(request, public_id):
    video = visible_video(request, public_id)
    if video.status != Video.Status.DONE:
        raise Http404
    return video


@never_cache
def master(request, public_id):
    video = finished(request, public_id)
    return playlist_response(media.master_playlist(video.renditions.all()))


@never_cache
def rendition(request, public_id, name):
    """The playlist the player reads, with a freshly signed URL for every segment."""
    video = finished(request, public_id)
    found = get_object_or_404(video.renditions, name=name)
    return playlist_response(media.signed_playlist(
        found.playlist, lambda file: storage.presign_get(f"{video.prefix}{name}/{file}")
    ))


@never_cache
def captions(request, public_id):
    video = finished(request, public_id)
    if not video.captions:
        raise Http404
    return playlist_response(video.captions, "text/vtt; charset=utf-8")
