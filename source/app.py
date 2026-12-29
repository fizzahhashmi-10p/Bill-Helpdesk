"""Helpdesk screen. Start with: streamlit run app.py"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import streamlit as st

from helpdesk import tickets
from helpdesk.checks import CANT_CHECK, MATCH, MISMATCH, NEEDS_REVIEW, READY, case_status, run_checks
from helpdesk.config import Settings, load_settings
from helpdesk.errors import BillImageError, ConfigError, HelpdeskError, TicketError
from helpdesk.images import open_bill
from helpdesk.models import Extraction
from helpdesk.service import BillService, build
from helpdesk.store import REOPENED, RESOLVED, Case, Store, Ticket

NOT_READ = "Couldn't read"
CHECK_ICONS = {MATCH: "✅", MISMATCH: "⚠️", CANT_CHECK: "➖"}
STATUS_ICONS = {READY: "✅", NEEDS_REVIEW: "⚠️", NOT_READ: "❌"}
LINE_NAMES = {"fpa": "Fuel price adjustment", "gst": "GST"}
BILLS = "My bills"
TICKETS = "My tickets"
PAKISTAN = timezone(timedelta(hours=5))


@st.cache_resource
def get_service(settings: Settings) -> tuple[BillService, Store]:
    return build(settings)


def money(value: float | None) -> str:
    return "Not available" if value is None else f"PKR {value:,.2f}".removesuffix(".00")


def number(value: float | None) -> str:
    return "Not available" if value is None else f"{value:,.2f}".removesuffix(".00")


def line_name(kind: str) -> str:
    return LINE_NAMES.get(kind, kind.replace("_", " ").capitalize())


def status_of(case: Case) -> str:
    return case_status(case.extraction)[0] if case.extraction else NOT_READ


def sign_in() -> str:
    """Ask for an email before anything else. It keeps each person's bills and tickets together."""
    if email := st.session_state.get("email"):
        return email
    st.markdown("### Hi there! 👋")
    st.write("I'm here to help you make sense of your electricity bill. First, what's your email?")
    with st.form("sign-in"):
        entered = st.text_input("Your email", placeholder="you@example.com")
        submitted = st.form_submit_button("Let's get started", type="primary")
    if submitted:
        if tickets.is_email(entered.strip()):
            st.session_state.email = entered.strip().lower()
            st.rerun()
        st.error("Hmm, that doesn't look like an email address. Could you check it?")
    st.stop()


def sidebar(email: str, store: Store) -> str:
    """Who is signed in, and which page to show."""
    with st.sidebar:
        st.write("Signed in as")
        st.text(email)
        if st.button("Use a different email"):
            st.session_state.clear()
            st.rerun()
        view = st.radio("Go to", [BILLS, TICKETS], key="view")
        still_open = sum(not t.resolved for t in store.list_tickets(email))
        st.caption(f"Open tickets: {still_open}")
    return view


def read_bills(
    files: list[tuple[str, bytes]], service: BillService, store: Store, workers: int, email: str
) -> None:
    """Read each bill and save it as a case. A failed bill doesn't stop the others."""
    usable = []
    for name, data in files:
        try:
            open_bill(data)
            usable.append((name, data))
        except BillImageError as e:
            st.error(f"{name}: {e}")

    def read(item: tuple[str, bytes]):
        try:
            return service.extract(item[1]), None
        except HelpdeskError as e:
            return None, e

    if not usable:
        return
    with st.spinner(f"Reading {len(usable)} bill(s) for you. This usually takes about a minute."), ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(read, usable))
    for (name, data), (extraction, error) in zip(usable, results, strict=True):
        if isinstance(error, ConfigError):
            st.error(str(error))
            return
        case_id = store.save_case(name, data, extraction, str(error) if error else None, email)
        st.session_state.selected = case_id
        if error:
            st.error(f"{name}: {error}")


def upload_section(service: BillService, store: Store, workers: int, email: str) -> None:
    with st.form("upload", clear_on_submit=True):
        files = st.file_uploader("Add bill images", type=["png", "jpg", "jpeg"], accept_multiple_files=True)
        submitted = st.form_submit_button("Read bills", type="primary")
    if submitted and files:
        read_bills([(f.name, f.getvalue()) for f in files], service, store, workers, email)
    elif submitted:
        st.info("Please choose one or more bill images first.")


def case_list(cases: list[Case]) -> Case | None:
    status_column, provider_column = st.columns(2)
    status = status_column.selectbox("Status", ["All", READY, NEEDS_REVIEW, NOT_READ])
    provider = provider_column.selectbox("Provider", ["All", "KE", "LESCO", "IESCO"])
    shown = [
        c for c in cases
        if status in ("All", status_of(c))
        and (provider == "All" or (c.extraction and c.extraction.bill.provider == provider))
    ]
    if not shown:
        st.info("No cases match these filters.")
        return None
    st.dataframe([_case_row(c) for c in shown], hide_index=True, width="stretch")
    ids = [c.id for c in shown]
    if st.session_state.get("selected") not in ids:
        st.session_state.selected = ids[0]
    by_id = {c.id: c for c in shown}
    return by_id[st.selectbox("Open case", ids, format_func=lambda i: by_id[i].name, key="selected")]


def _case_row(case: Case) -> dict:
    bill = case.extraction.bill if case.extraction else None
    status = status_of(case)
    return {
        "Case": case.name,
        "Provider": bill.provider if bill else "",
        "Bill month": (bill.bill_month or "Not available") if bill else "",
        "Payable by due date": money(bill.payable_within_due_date) if bill else "",
        "Due date": (bill.due_date or "Not available") if bill else "",
        "Status": f"{STATUS_ICONS[status]} {status}",
    }


def details_tab(e: Extraction) -> None:
    b = e.bill
    columns = st.columns(3)
    columns[0].metric("Payable by due date", money(b.payable_within_due_date))
    columns[1].metric("Payable after due date", money(b.payable_after_due_date))
    columns[2].metric("Current bill", money(b.current_bill))
    fields = {
        "Provider": b.provider,
        "Tariff": b.tariff or "Not available",
        "Sanctioned load (kW)": number(b.sanctioned_load_kw),
        "Bill month": b.bill_month or "Not available",
        "Reading date": b.reading_date or "Not available",
        "Issue date": b.issue_date or "Not available",
        "Due date": b.due_date or "Not available",
        "Previous reading": number(b.previous_reading),
        "Current reading": number(b.current_reading),
        "Units consumed": number(b.units_consumed),
        "Arrears": money(b.arrears),
    }
    st.table([{"Detail": k, "Value": v} for k, v in fields.items()])
    for title, lines, total in (("Charges", b.charges, b.total_charges), ("Taxes", b.taxes, b.total_taxes)):
        st.subheader(title)
        if lines:
            st.table([{"Type": line_name(x.type), "Amount": money(x.amount)} for x in lines])
        else:
            st.write("No breakdown is printed.")
        st.write(f"**Total {title.lower()}:** {money(total)}")
    if e.facts.history:
        st.subheader("Past months")
        st.dataframe(
            [
                {"Month": h.month, "Units": number(h.units), "Bill": money(h.bill_amount), "Payment": money(h.payment)}
                for h in e.facts.history
            ],
            hide_index=True,
            width="stretch",
        )


def checks_tab(e: Extraction) -> None:
    for check in run_checks(e):
        with st.container(border=True):
            st.markdown(f"{CHECK_ICONS[check.result]} **{check.name}: {check.result}**")
            st.text(check.detail)


def _trace_warning(figures: list[str]) -> None:
    if figures:
        st.warning(f"Check these figures against the bill before using them: {', '.join(figures)}")


def questions_tab(case: Case, service: BillService) -> None:
    chat = st.session_state.setdefault("chats", {}).setdefault(case.id, [])
    with st.form(f"ask-{case.id}", clear_on_submit=True):
        question = st.text_input("What would you like to know about your bill?", placeholder="Why is my bill so high?")
        asked = st.form_submit_button("Get answer", type="primary")
    if asked and question.strip():
        try:
            with st.spinner("Good question! Let me look at your bill"):
                chat.insert(0, {"question": question.strip(), "answer": service.answer(case.image, case.extraction, question, friendly=True)})
        except HelpdeskError as e:
            st.error(str(e))
    for index in range(len(chat)):
        # Numbered from the oldest, so widget keys stay the same as answers are added.
        _question_card(case, chat[index], f"{case.id}-{len(chat) - index}", service)


def _question_card(case: Case, item: dict, key: str, service: BillService) -> None:
    with st.container(border=True):
        st.markdown("**Question**")
        st.text(item["question"])
        st.markdown("**Answer**")
        st.text(item["answer"].text)
        _trace_warning(item["answer"].untraced)
        if st.button("Draft a reply", key=f"draft-{key}"):
            try:
                with st.spinner("Writing the reply"):
                    reply = service.draft_reply(item["question"], item["answer"].text)
                item["reply_warning"] = reply.untraced
                st.session_state[f"reply-{key}"] = item["reply"] = reply.text
            except HelpdeskError as e:
                st.error(str(e))
        if "reply" in item:
            # Streamlit forgets a text box that isn't on screen, so the edit is kept in item.
            st.session_state.setdefault(f"reply-{key}", item["reply"])
            item["reply"] = st.text_area("Edit the reply", key=f"reply-{key}", height=200)
            _trace_warning(item["reply_warning"])
            st.caption("Copy the reply with the button at the top right of this box:")
            st.code(item["reply"], language=None, wrap_lines=True)


def ticket_section(case: Case, store: Store, settings: Settings, email: str) -> None:
    """Offer a review ticket for a bill whose numbers don't add up."""
    with st.container(border=True):
        st.markdown("**Want the billing authority to look at this?**")
        ticket = next((t for t in store.list_tickets(email) if t.case_id == case.id), None)
        if ticket is None:
            title, description = tickets.draft(case.extraction, email)
            with st.form(f"ticket-{case.id}"):
                title = st.text_input("Title", title)
                description = st.text_area("Description", description, height=300)
                st.caption(f"Your bill image is attached. The ticket goes to {settings.ticket_to}")
                submitted = st.form_submit_button("Create ticket", type="primary")
            if not submitted:
                return
            if not title.strip() or not description.strip():
                st.error("Please keep a title and a description.")
                return
            ticket = store.create_ticket(case.id, email, title.strip(), description.strip(), case.image)
            if settings.can_send_email:
                _send(ticket, store, settings)
            st.rerun()
        _ticket_status(ticket, store, settings)


def _send(ticket: Ticket, store: Store, settings: Settings) -> None:
    try:
        with st.spinner("Sending your ticket"):
            tickets.send(ticket, settings)
        store.mark_sent(ticket.number)
    except TicketError as e:
        st.session_state.ticket_error = str(e)


def _ticket_status(ticket: Ticket, store: Store, settings: Settings) -> None:
    if ticket.sent:
        st.success(f"All done! {ticket.reference} was emailed to {settings.ticket_to}.")
    else:
        st.info(f"{ticket.reference} is saved but hasn't been emailed. You can download it below.")
        if error := st.session_state.pop("ticket_error", None):
            st.error(error)
        if settings.can_send_email and st.button("Send ticket", key=f"send-{ticket.number}"):
            _send(ticket, store, settings)
            st.rerun()
    st.download_button(
        "Download ticket email", tickets.message(ticket, settings).as_bytes(), f"{ticket.reference}.eml",
        "message/rfc822", key=f"download-{ticket.number}",
    )


def when(at: str) -> str:
    return datetime.fromisoformat(at).astimezone(PAKISTAN).strftime("%d %b %Y, %I:%M %p PKT")


def _state(ticket: Ticket) -> str:
    return "Resolved" if ticket.resolved else "Open"


def tickets_page(store: Store, settings: Settings, email: str) -> None:
    """Ticket history, with one ticket open at a time."""
    st.header("My tickets")
    mine = store.list_tickets(email)
    if not mine:
        st.info("No tickets yet. When a bill needs review, you can raise one from that bill.")
        return
    state = st.radio("Show", ["All", "Open", "Resolved"], horizontal=True)
    shown = [t for t in mine if state in ("All", _state(t))]
    if not shown:
        st.info(f"You have no {state.lower()} tickets.")
        return
    st.dataframe(
        [
            {
                "Ticket": t.reference, "Title": t.title, "Status": _state(t),
                "Emailed": "Yes" if t.sent else "No", "Created": when(t.history[0][1]),
                "Last update": when(t.history[-1][1]),
            }
            for t in shown
        ],
        hide_index=True,
        width="stretch",
    )
    by_number = {t.number: t for t in shown}
    if st.session_state.get("ticket") not in by_number:
        st.session_state.ticket = shown[0].number
    number = st.selectbox(
        "Open ticket", list(by_number), format_func=lambda n: f"{by_number[n].reference}: {by_number[n].title}",
        key="ticket",
    )
    _ticket_view(by_number[number], store, settings)


def _ticket_view(ticket: Ticket, store: Store, settings: Settings) -> None:
    st.subheader(f"{ticket.reference} · {_state(ticket)}")
    picture, content = st.columns([2, 3], gap="large")
    picture.image(ticket.image, width="stretch")
    with content:
        st.text(ticket.title)
        with st.container(border=True):
            st.text(ticket.description)
        st.markdown("**History**")
        for event, at in ticket.history:
            st.text(f"{when(at)}  {event}")
        _ticket_status(ticket, store, settings)
        label, event = ("Reopen ticket", REOPENED) if ticket.resolved else ("Mark as resolved", RESOLVED)
        if st.button(label, key=f"state-{ticket.number}"):
            store.add_event(ticket.number, event)
            st.rerun()


def case_view(case: Case, service: BillService, store: Store, settings: Settings, email: str) -> None:
    st.header(case.name)
    picture, content = st.columns([2, 3], gap="large")
    picture.image(case.image, width="stretch")
    with content:
        if case.extraction is None:
            st.error(case.error)
            if st.button("Try again"):
                read_bills([(case.name, case.image)], service, store, settings.max_workers, email)
                st.rerun()
        else:
            status, reasons = case_status(case.extraction)
            if status == READY:
                st.success(f"{READY}: good news, I didn't find any problems with this bill.")
            else:
                st.warning(f"{NEEDS_REVIEW}: {'; '.join(reasons)}.")
                ticket_section(case, store, settings, email)
            details, checks, questions = st.tabs(["Details", "Bill check", "Questions"])
            with details:
                details_tab(case.extraction)
            with checks:
                checks_tab(case.extraction)
            with questions:
                questions_tab(case, service)
        if st.button("Remove this case"):
            store.delete_case(case.id)
            st.session_state.get("chats", {}).pop(case.id, None)
            st.rerun()


def main() -> None:
    st.set_page_config(page_title="Bill Helpdesk", page_icon="⚡", layout="wide")
    st.title("Bill Helpdesk")
    try:
        settings = load_settings()
        service, store = get_service(settings)
    except HelpdeskError as e:
        st.error(str(e))
        st.stop()
    email = sign_in()
    if sidebar(email, store) == TICKETS:
        tickets_page(store, settings, email)
        return
    st.write("Welcome! Share your bill and I'll walk you through it. 😊")
    try:
        settings.require_api_key()
    except ConfigError as e:
        st.warning(str(e))
    upload_section(service, store, settings.max_workers, email)
    cases = store.list_cases(email)
    if not cases:
        st.info("No cases yet. Add a picture of your bill and I'll take a look.")
        return
    if case := case_list(cases):
        case_view(case, service, store, settings, email)


main()
