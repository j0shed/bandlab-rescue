"""Embedded BandLab sign-in window (PySide6 WebEngine).

Default Windows route. The user signs in on BandLab's own page inside
this window. Navigation to BandLab's OAuth callback is intercepted and
blocked before that page loads, so its /500 forward never happens and
no callback address has to be copied from browser history. Only the
authorization code in that intercepted redirect, or the refreshToken
cookie BandLab sets for its own domain, is captured. No password is
seen or stored by this app. The profile is off the record.
"""
from __future__ import annotations


def capture_sign_in(authorize_url: str) -> tuple[str, str] | None:
    """Return ("callback", url) or ("refresh_token", value), else None."""
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView

    app = QApplication.instance() or QApplication([])
    dialog = QDialog()
    dialog.setWindowTitle("Sign in to BandLab")
    dialog.resize(900, 700)
    layout = QVBoxLayout(dialog)
    captured: dict[str, str] = {}

    def finish(kind: str, value: str):
        if kind not in captured:
            captured[kind] = value
            QTimer.singleShot(0, dialog.accept)

    class InterceptPage(QWebEnginePage):
        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            text = url.toString()
            if is_main_frame and "bandlab.com/auth/bandlab/callback" in text:
                if "code=" in text or "error=" in text:
                    finish("callback", text)
                    return False  # block before BandLab callback /500 page
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    profile = QWebEngineProfile(dialog)  # off the record, nothing persists

    def on_cookie(cookie):
        try:
            name = bytes(cookie.name()).decode("utf-8", "replace")
            domain = cookie.domain().lstrip(".")
            if name == "refreshToken" and domain.endswith("bandlab.com"):
                value = bytes(cookie.value()).decode("utf-8", "replace")
                if value:
                    finish("refresh_token", value)
        except Exception:
            pass

    profile.cookieStore().cookieAdded.connect(on_cookie)
    page = InterceptPage(profile, dialog)
    view = QWebEngineView(dialog)
    view.setPage(page)
    layout.addWidget(view)

    def on_url(url: QUrl):
        text = url.toString()
        if "bandlab.com/auth/bandlab/callback" in text and ("code=" in text or "error=" in text):
            finish("callback", text)

    view.urlChanged.connect(on_url)
    view.load(QUrl(authorize_url))
    dialog.exec()
    if "callback" in captured:
        return ("callback", captured["callback"])
    if "refresh_token" in captured:
        return ("refresh_token", captured["refresh_token"])
    return None


def capture_callback(authorize_url: str) -> str | None:
    result = capture_sign_in(authorize_url)
    return result[1] if result and result[0] == "callback" else None
