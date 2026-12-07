from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.dashboard import dashboard_overview
from apps.accounts.forms import AccountCreationForm, AccountEditForm
from apps.accounts.models import User
from apps.accounts.services import admin_account_write, validate_account_access_change
from apps.core.permissions import role_required


def home(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    return redirect("accounts:login")


@login_required
def dashboard(request):
    return render(
        request,
        "accounts/dashboard.html",
        {"section": "dashboard", "overview": dashboard_overview(request.user)},
    )


@role_required(User.Role.ADMIN)
@require_GET
def user_list(request):
    accounts = User.objects.only("username", "role", "is_active").order_by(
        "username", "pk"
    )
    return render(
        request, "accounts/user_list.html", {"accounts": accounts, "section": "users"}
    )


@role_required(User.Role.ADMIN)
@require_http_methods(["GET", "POST"])
def user_create(request):
    title = _("New user account")
    form = AccountCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        try:
            with admin_account_write(request.user):
                if form.is_valid():
                    form.save()
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if not form.errors:
                messages.success(request, _("User account created."))
                return redirect("accounts:users")
    return _render_user_form(request, form, title)


@role_required(User.Role.ADMIN)
@require_http_methods(["GET", "POST"])
def user_edit(request, pk):
    title = _("Edit user account")
    if request.method == "POST":
        try:
            with admin_account_write(request.user):
                account = get_object_or_404(User.objects.select_for_update(), pk=pk)
                form = AccountEditForm(request.POST, instance=account, actor=request.user)
                if form.is_valid():
                    account = form.save(commit=False)
                    fields = ["username", "role"]
                    if "role" in form.changed_data:
                        account.session_version += 1
                        fields.append("session_version")
                    account.save(update_fields=fields)
        except ValidationError as error:
            messages.error(request, error.message)
            return redirect("accounts:user_edit", pk=pk)
        if not form.errors:
            messages.success(request, _("User account updated."))
            return redirect("accounts:users")
        return _render_user_form(request, form, title)

    account = get_object_or_404(User, pk=pk)
    form = AccountEditForm(instance=account, actor=request.user)
    return _render_user_form(request, form, title)


@role_required(User.Role.ADMIN)
@require_POST
def user_set_active(request, pk, *, is_active):
    try:
        with admin_account_write(request.user):
            account = get_object_or_404(User.objects.select_for_update(), pk=pk)
            validate_account_access_change(
                account, actor=request.user, role=account.role, is_active=is_active
            )
            if account.is_active != is_active:
                account.is_active = is_active
                account.session_version += 1
                account.save(update_fields=["is_active", "session_version"])
    except ValidationError as error:
        messages.error(request, error.message)
    else:
        message = (
            _("User account activated.") if is_active else _("User account deactivated.")
        )
        messages.success(request, message)
    return redirect("accounts:users")


def _render_user_form(request, form, title):
    return render(
        request, "accounts/user_form.html", {"form": form, "title": title, "section": "users"}
    )
