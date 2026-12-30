"""Review tickets for the billing authority: their wording, and sending them by email."""

import io
import re
import smtplib
from email.message import EmailMessage

from PIL import Image

from .checks import MISMATCH, case_status, run_checks
from .config import Settings
from .errors import TicketError
from .models import Extraction
from .store import Ticket

_EMAIL = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")
TIMEOUT_SECONDS = 20


def is_email(text: str) -> bool:
    return bool(_EMAIL.fullmatch(text))


def bill_identity(e: Extraction) -> str:
    """Recognises the same bill in another photo. Empty if too little was read to be sure.

    Account numbers are never read, so this uses the provider, month, meter reading and amount.
    """
    b = e.bill
    values = (b.current_reading, b.payable_within_due_date)
    if b.bill_month is None or None in values:
        return ""
    return "|".join([b.provider, b.bill_month, *(f"{v:.2f}" for v in values)])


def draft(e: Extraction, email: str) -> tuple[str, str]:
    """A title and description saying what was found wrong. No model is involved."""
    bill = e.bill
    month = bill.bill_month or "unknown month"
    _, reasons = case_status(e)
    details = {c.name: c.detail for c in run_checks(e) if c.result == MISMATCH}
    problems = []
    for reason in reasons:
        detail = next((d for name, d in details.items() if reason.startswith(f"{name} check")), "")
        problems.append(f"- {reason}. {detail}".rstrip())
    title = f"Bill review request: {bill.provider} bill for {month}"
    description = "\n".join([
        "Hello,",
        "",
        f"Please review the attached {bill.provider} electricity bill for {month}.",
        "",
        "What looks wrong:",
        *problems,
        "",
        "These results come from an automated reading of the bill image, so please confirm them "
        "against your records.",
        "",
        f"Customer contact: {email}",
        "Thank you.",
    ])
    return title, description


def message(ticket: Ticket, settings: Settings) -> EmailMessage:
    """The ticket as an email with the bill attached."""
    mail = EmailMessage()
    mail["Subject"] = " ".join(f"[{ticket.reference}] {ticket.title}".split())
    mail["From"] = settings.smtp_user or "helpdesk@helpdesk.example"
    mail["To"] = settings.ticket_to
    mail["Reply-To"] = ticket.owner
    mail.set_content(ticket.description)
    kind = Image.open(io.BytesIO(ticket.image)).format.lower()
    # Some phones save JPEGs with extra frames. Mail apps only know them as JPEG.
    kind = "jpeg" if kind == "mpo" else kind
    mail.add_attachment(ticket.image, maintype="image", subtype=kind, filename=f"{ticket.reference}-bill.{kind}")
    return mail


def send(ticket: Ticket, settings: Settings) -> None:
    mail = message(ticket, settings)
    secure = settings.smtp_port == 465
    try:
        connect = smtplib.SMTP_SSL if secure else smtplib.SMTP
        with connect(settings.smtp_host, settings.smtp_port, timeout=TIMEOUT_SECONDS) as server:
            if not secure:
                server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(mail)
    except (smtplib.SMTPException, OSError) as e:
        raise TicketError("The email couldn't be sent. Check the SMTP settings and your connection.") from e
