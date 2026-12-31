"""The JSON API. Login uses Django's session cookie, so every write needs the CSRF token."""

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import transaction
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import limits, queue, storage
from .models import Video
from .serializers import EditSerializer, UploadSerializer, VideoSerializer
from .users import can_view, create_guest, guest_expiry, is_guest
from .wake import wake_worker

PAGE_SIZE = 12
TOO_MANY = "Too many attempts. Please wait a while."


def error(message, status=400):
    return Response({"error": message}, status=status)


def video_json(request, video):
    return VideoSerializer(video, context={"request": request}).data


# --- Accounts ---

class SignupSerializer(serializers.Serializer):
    username = serializers.CharField(
        min_length=3, max_length=30,
        validators=[RegexValidator(r"^[A-Za-z0-9_]+$", "Use letters, numbers and underscores.")],
    )
    password = serializers.CharField(max_length=128, trim_whitespace=False)


# DRF only checks the CSRF token for logged-in users, so ask for it here too.
@method_decorator(csrf_protect, name="dispatch")
class SignupView(APIView):
    def post(self, request):
        data = SignupSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        username, password = data.validated_data["username"], data.validated_data["password"]
        if not limits.allow(f"signup:{limits.visitor(request)}", 5, 3600):
            return error(TOO_MANY, 429)
        if User.objects.filter(username__iexact=username).exists():
            return error("That username is taken.")
        try:
            validate_password(password, User(username=username))
        except ValidationError as problem:
            return error(" ".join(problem.messages))
        login(request, User.objects.create_user(username=username, password=password))
        return Response({"username": username}, status=201)


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    def post(self, request):
        if not limits.allow(f"login:{limits.visitor(request)}", 10, 900):
            return error(TOO_MANY, 429)
        user = authenticate(
            request,
            username=str(request.data.get("username", "")),
            password=str(request.data.get("password", "")),
        )
        if user is None:
            return error("Wrong username or password.", 401)
        login(request, user)
        return Response({"username": user.username})


@method_decorator(csrf_protect, name="dispatch")
class GuestView(APIView):
    def post(self, request):
        if request.user.is_authenticated:
            return Response({"username": request.user.username})
        if not limits.allow(f"guest:{limits.visitor(request)}", 5, 3600):
            return error(TOO_MANY, 429)
        user = create_guest()
        login(request, user)
        return Response({"username": user.username}, status=201)


class LogoutView(APIView):
    def post(self, request):
        logout(request)
        return Response(status=204)


# --- Videos ---

def page_of(request, queryset):
    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except ValueError:
        page = 1
    start = (page - 1) * PAGE_SIZE
    rows = list(queryset.select_related("owner")[start : start + PAGE_SIZE + 1])
    return Response({
        "page": page,
        "more": len(rows) > PAGE_SIZE,
        "videos": [video_json(request, v) for v in rows[:PAGE_SIZE]],
    })


class VideoListView(APIView):
    def get(self, request):
        """The public library, optionally searched by title or by what is said."""
        videos = Video.objects.filter(visibility=Video.Visibility.PUBLIC, status=Video.Status.DONE)
        q = request.query_params.get("q", "").strip()[:80]
        if q:
            videos = videos.filter(Q(title__icontains=q) | Q(transcript__icontains=q))
        return page_of(request, videos)

    def post(self, request):
        """Step 1 of an upload: check the limits and hand out a signed upload URL."""
        if not request.user.is_authenticated:
            return error("Sign in or continue as guest to upload.", 403)
        data = UploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        guest = is_guest(request.user)
        if guest and data["visibility"] == Video.Visibility.PUBLIC:
            return error("Guests can share by link. Create an account to publish.")
        if not limits.allow(f"upload:{request.user.id}", 10, 3600):
            return error(TOO_MANY, 429)

        with transaction.atomic():
            # One upload at a time per user, so two tabs cannot both slip past the quota.
            User.objects.select_for_update().get(pk=request.user.pk)
            problem = limits.upload_problem(request.user, data["size"])
            if problem:
                return error(problem)
            video = Video(
                owner=request.user,
                title=data["title"],
                visibility=data["visibility"],
                size_bytes=data["size"],
                expires_at=guest_expiry() if guest else None,
            )
            extension = data["filename"].rsplit(".", 1)[-1].lower()
            video.source_key = f"sources/{video.public_id}.{extension}"
            video.save()

        url = storage.presign_upload(video.source_key, data["size"], "application/octet-stream")
        wake_worker()  # a sleeping worker can start up while the file is uploading
        return Response({"video": video_json(request, video), "upload_url": url}, status=201)


class MyVideosView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return page_of(request, Video.objects.filter(owner=request.user))


class VideoView(APIView):
    def find(self, request, public_id, owner_only=False):
        video = get_object_or_404(Video.objects.select_related("owner"), public_id=public_id)
        allowed = video.owner_id == request.user.id if owner_only else can_view(request.user, video)
        if not allowed:
            raise Http404  # not 403: do not reveal that a private video exists
        return video

    def get(self, request, public_id):
        video = self.find(request, public_id)
        # A job waiting this long probably means the wake-up was lost.
        if video.status == Video.Status.QUEUED and video.owner_id == request.user.id:
            if limits.allow("wake", 1, 30):
                wake_worker()
        return Response(video_json(request, video))

    def patch(self, request, public_id):
        video = self.find(request, public_id, owner_only=True)
        data = EditSerializer(video, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        if is_guest(request.user) and data.validated_data.get("visibility") == Video.Visibility.PUBLIC:
            return error("Guests can share by link. Create an account to publish.")
        # Save only these columns, so a running job's progress is not overwritten.
        for name, value in data.validated_data.items():
            setattr(video, name, value)
        if data.validated_data:
            video.save(update_fields=list(data.validated_data))
        return Response(video_json(request, video))

    def delete(self, request, public_id):
        self.find(request, public_id, owner_only=True).delete()
        return Response(status=204)


class UploadedView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, public_id):
        """Step 2 of an upload: confirm the file arrived, then queue it."""
        video = get_object_or_404(Video, public_id=public_id, owner=request.user)
        if video.status != Video.Status.UPLOADING:
            return Response(video_json(request, video))
        stored = storage.size(video.source_key)
        if stored is None:
            return error("The file did not arrive. Please upload it again.")
        if stored != video.size_bytes:
            video.delete()
            return error("The uploaded file does not match what was announced.")
        Video.objects.filter(pk=video.pk, status=Video.Status.UPLOADING).update(
            status=Video.Status.QUEUED
        )
        video.status = Video.Status.QUEUED
        wake_worker()
        return Response(video_json(request, video))


class RetryView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, public_id):
        video = get_object_or_404(Video, public_id=public_id, owner=request.user)
        if not queue.retry(video):
            return error("This video cannot be retried. Please upload it again.")
        wake_worker()
        video.refresh_from_db()
        return Response(video_json(request, video))


class ViewCountView(APIView):
    def post(self, request, public_id):
        """Count a play: once per visitor per video per hour, not counting the owner."""
        video = get_object_or_404(Video, public_id=public_id)
        if not (video.playable and can_view(request.user, video)):
            raise Http404
        if video.owner_id != request.user.id:
            if limits.allow(f"view:{video.public_id}:{limits.visitor(request)}", 1, 3600):
                Video.objects.filter(pk=video.pk).update(views=F("views") + 1)
        return Response(status=204)
