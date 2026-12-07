from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from apps.accounts import views


app_name = "accounts"

urlpatterns = [
    path("", views.home, name="home"),
    path(
        "login/",
        LoginView.as_view(
            template_name="accounts/login.html",
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("users/", views.user_list, name="users"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path(
        "users/<int:pk>/activate/",
        views.user_set_active,
        {"is_active": True},
        name="user_activate",
    ),
    path(
        "users/<int:pk>/deactivate/",
        views.user_set_active,
        {"is_active": False},
        name="user_deactivate",
    ),
]
