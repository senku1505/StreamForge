from django.urls import path

from . import api, pages

urlpatterns = [
    path("", pages.page("library"), name="library"),
    path("upload/", pages.page("upload"), name="upload"),
    path("login/", pages.page("login"), name="login"),
    path("about/", pages.page("about"), name="about"),
    path("studio/", pages.studio, name="studio"),
    path("w/<str:public_id>/", pages.watch, name="watch"),
    path("v/<str:public_id>/master.m3u8", pages.master),
    path("v/<str:public_id>/captions.vtt", pages.captions),
    path("v/<str:public_id>/<slug:name>.m3u8", pages.rendition),

    path("api/signup/", api.SignupView.as_view()),
    path("api/login/", api.LoginView.as_view()),
    path("api/guest/", api.GuestView.as_view()),
    path("api/logout/", api.LogoutView.as_view()),
    path("api/videos/", api.VideoListView.as_view()),
    path("api/videos/mine/", api.MyVideosView.as_view()),
    path("api/videos/<str:public_id>/", api.VideoView.as_view()),
    path("api/videos/<str:public_id>/uploaded/", api.UploadedView.as_view()),
    path("api/videos/<str:public_id>/retry/", api.RetryView.as_view()),
    path("api/videos/<str:public_id>/view/", api.ViewCountView.as_view()),
]
