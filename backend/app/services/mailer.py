"""Email delivery via configurable SMTP with a development-only file outbox fallback."""
from datetime import datetime
from email.message import EmailMessage
import json
import logging
import smtplib

from ..config import data_dir, is_production, smtp_config

logger = logging.getLogger(__name__)


class MailConfigurationError(RuntimeError):
    """Raised in production when email delivery is required but SMTP is not configured."""


class MailDeliveryError(RuntimeError):
    """Raised in production when configured SMTP fails to deliver an email."""


def send_email(to_addr: str, subject: str, body_text: str) -> str:
    """Send an email via SMTP, or record to a dev-only outbox file in development.

    When SMTP_HOST is set in development and delivery fails (e.g. blocked port or
    unverified credentials), logs the failure and falls back to dev_outbox.json.
    In production, delivery errors raise MailDeliveryError and never write dev_outbox.json.
    """
    cfg = smtp_config()
    if cfg["host"]:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = cfg["from_addr"]
        msg["To"] = to_addr
        msg.set_content(body_text)
        try:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as client:
                if cfg["use_tls"]:
                    client.starttls()
                if cfg["user"] and cfg["password"]:
                    client.login(cfg["user"], cfg["password"])
                client.send_message(msg)
            return "smtp"
        except (smtplib.SMTPException, OSError) as exc:
            logger.exception("SMTP email delivery failed (host=%s, port=%s).", cfg["host"], cfg["port"])
            if is_production():
                raise MailDeliveryError("Email delivery via SMTP failed.") from exc

    if is_production():
        raise MailConfigurationError("SMTP_HOST must be configured in production to send security emails.")

    out_dir = data_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    outbox_file = out_dir / "dev_outbox.json"
    entries = []
    if outbox_file.exists():
        try:
            entries = json.loads(outbox_file.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    entries.append({
        "sent_at": datetime.now().isoformat(timespec="seconds"),
        "to": to_addr,
        "subject": subject,
        "body": body_text,
    })
    outbox_file.write_text(json.dumps(entries[-25:], indent=2), encoding="utf-8")
    return "dev_outbox"
