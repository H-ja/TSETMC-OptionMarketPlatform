"""Username + password authentication and trader profile endpoints."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes
from rest_framework.request import Request
from rest_framework.response import Response

from market.serializers import LoginSerializer, ProfileUpdateSerializer, RegisterSerializer

User = get_user_model()


def _compute_initials(first_name: str, last_name: str, username: str) -> str:
    fn = (first_name or "").strip()
    ln = (last_name or "").strip()
    if fn and ln:
        return f"{fn[0]}{ln[0]}".upper()
    if fn:
        return fn[:2].upper()
    fallback = (username or "TR").strip()
    return fallback[:2].upper()


def serialize_user(user: Any) -> dict[str, Any]:
    full_name = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip()
    return {
        "id": user.id,
        "username": user.username,
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
        "full_name": full_name or user.username,
        "initials": _compute_initials(user.first_name, user.last_name, user.username),
        "is_staff": bool(user.is_staff),
        "is_superuser": bool(user.is_superuser),
        "date_joined": user.date_joined.isoformat() if user.date_joined else None,
        "last_login": user.last_login.isoformat() if user.last_login else None,
    }


@ensure_csrf_cookie
@api_view(["GET"])
def auth_csrf(request: Request) -> Response:
    """Establish CSRF cookie for browser SPA sessions."""
    return Response({"csrf_cookie_set": True})


@ensure_csrf_cookie
@api_view(["GET", "PATCH"])
@authentication_classes([SessionAuthentication])
def auth_me(request: Request) -> Response:
    """Return authenticated user profile or update profile name fields."""
    if request.method == "GET":
        if not request.user or not request.user.is_authenticated:
            return Response({"authenticated": False, "user": None})
        return Response({"authenticated": True, "user": serialize_user(request.user)})

    if not request.user or not request.user.is_authenticated:
        return Response(
            {"detail": "برای ویرایش پروفایل ابتدا وارد حساب کاربری خود شوید."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = ProfileUpdateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    request.user.first_name = ser.validated_data["first_name"]
    request.user.last_name = ser.validated_data["last_name"]
    request.user.save(update_fields=["first_name", "last_name"])
    return Response({"authenticated": True, "user": serialize_user(request.user)})


@api_view(["POST"])
def auth_register(request: Request) -> Response:
    """Create an active user account with username + password and sign them in immediately."""
    ser = RegisterSerializer(data=request.data)
    ser.is_valid(raise_exception=True)

    first_name = ser.validated_data["first_name"]
    last_name = ser.validated_data["last_name"]
    username = ser.validated_data["username"].strip()
    password = ser.validated_data["password"]

    if User.objects.filter(username__iexact=username).exists():
        return Response(
            {"detail": "این نام کاربری قبلاً ثبت شده است. لطفاً نام کاربری دیگری انتخاب کنید یا وارد شوید."},
            status=status.HTTP_409_CONFLICT,
        )

    candidate_user = User(username=username, first_name=first_name, last_name=last_name)
    try:
        validate_password(password, user=candidate_user)
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.create_user(
        username=username,
        first_name=first_name,
        last_name=last_name,
        password=password,
        is_active=True,
    )

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return Response(
        {
            "detail": "حساب کاربری با موفقیت ساخته شد و وارد سیستم شدید.",
            "authenticated": True,
            "user": serialize_user(user),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
def auth_login(request: Request) -> Response:
    """Authenticate an active user via username and password."""
    ser = LoginSerializer(data=request.data)
    ser.is_valid(raise_exception=True)

    username = ser.validated_data["username"]
    password = ser.validated_data["password"]

    user = User.objects.filter(username__iexact=username).order_by("-is_active", "id").first()
    if user is None or not user.check_password(password):
        return Response(
            {"detail": "نام کاربری یا رمز عبور نادرست است."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if not user.is_active:
        return Response(
            {"detail": "حساب کاربری غیرفعال است."},
            status=status.HTTP_403_FORBIDDEN,
        )

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return Response(
        {
            "detail": "ورود با موفقیت انجام شد.",
            "authenticated": True,
            "user": serialize_user(user),
        }
    )


@api_view(["POST"])
@authentication_classes([SessionAuthentication])
def auth_logout(request: Request) -> Response:
    """Sign out the current session user idempotently."""
    logout(request)
    return Response({"detail": "خروج از حساب انجام شد.", "authenticated": False, "user": None})
