from rest_framework import serializers

from . import storage
from .models import Video

# Extensions we accept. FFmpeg checks the real content again on the worker.
EXTENSIONS = {"mp4", "m4v", "mov", "webm", "mkv", "avi"}


class VideoSerializer(serializers.ModelSerializer):
    """What the browser gets. Read only."""

    id = serializers.CharField(source="public_id")
    owner = serializers.CharField(source="owner.username")
    mine = serializers.SerializerMethodField()
    thumbnail = serializers.SerializerMethodField()
    sprite = serializers.SerializerMethodField()
    has_captions = serializers.SerializerMethodField()
    playable = serializers.BooleanField()

    class Meta:
        model = Video
        fields = [
            "id", "title", "owner", "mine", "visibility", "status", "stage", "progress",
            "duration", "width", "height", "views", "language", "has_captions",
            "thumbnail", "sprite", "playable", "created_at", "expires_at",
        ]

    def get_mine(self, video):
        return video.owner_id == self.context["request"].user.id

    def signed(self, video, name):
        return storage.presign_get(video.prefix + name) if video.playable else None

    def get_thumbnail(self, video):
        return self.signed(video, "thumb.jpg")

    def get_sprite(self, video):
        return self.signed(video, "sprite.jpg")

    def get_has_captions(self, video):
        return bool(video.captions)

    def to_representation(self, video):
        data = super().to_representation(video)
        # Only the owner is told why something failed, or whether it can be retried.
        if data["mine"]:
            data["error"] = video.error
            data["can_retry"] = video.status == Video.Status.FAILED and bool(video.source_key)
        return data


class UploadSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=120)
    filename = serializers.CharField(max_length=255)
    size = serializers.IntegerField(min_value=1)
    visibility = serializers.ChoiceField(Video.Visibility.choices, default=Video.Visibility.UNLISTED)

    def validate_filename(self, value):
        extension = value.rsplit(".", 1)[-1].lower() if "." in value else ""
        if extension not in EXTENSIONS:
            raise serializers.ValidationError("Use an MP4, MOV, WebM, MKV or AVI file.")
        return value


class EditSerializer(serializers.ModelSerializer):
    """The only two things an owner may change."""

    class Meta:
        model = Video
        fields = ["title", "visibility"]
