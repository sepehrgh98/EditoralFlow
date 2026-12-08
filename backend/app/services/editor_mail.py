"""Send editor invitation and password reset links through configured SMTP."""

import smtplib
from email.message import EmailMessage

from app.core.config import Settings


def send_password_link(settings: Settings, email: str, token: str, *, invite: bool) -> None:
    assert settings.editor_smtp_host and settings.editor_email_from and settings.editor_app_url
    link = f"{settings.editor_app_url.rstrip('/')}/editor/password#{token}"
    message = EmailMessage()
    message["From"] = settings.editor_email_from
    message["To"] = email
    message["Subject"] = "EditoralFlow invitation" if invite else "Reset your EditoralFlow password"
    message.set_content(f"Set your EditoralFlow password using this one-time link:\n\n{link}\n")
    with smtplib.SMTP(settings.editor_smtp_host, settings.editor_smtp_port, timeout=10) as smtp:
        if settings.editor_smtp_starttls:
            import ssl

            smtp.starttls(context=ssl.create_default_context())
        if settings.editor_smtp_username and settings.editor_smtp_password:
            smtp.login(
                settings.editor_smtp_username, settings.editor_smtp_password.get_secret_value()
            )
        smtp.send_message(message)
