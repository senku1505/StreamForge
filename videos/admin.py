from django.contrib import admin

from .models import Video

admin.site.site_header = admin.site.site_title = "StreamForge admin"


@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "status", "visibility", "views", "megabytes", "created_at")
    list_filter = ("status", "visibility")
    search_fields = ("title", "owner__username", "public_id")
    fields = ("title", "visibility", "owner", "status", "error", "created_at", "expires_at")
    readonly_fields = ("owner", "status", "error", "created_at")

    @admin.display(description="MB stored")
    def megabytes(self, video):
        return round(video.size_bytes / 1024 / 1024, 1)

    def has_add_permission(self, request):
        return False  # videos only arrive through an upload
