"""Helpdesk screen. Start with: streamlit run app.py"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import streamlit as st

from helpdesk import charts, tickets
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
TABLE_AND_CHART = (2, 3)  # 40% table, 60% chart
VIEW_LABELS = {BILLS: "🧾 My bills", TICKETS: "🎫 My tickets"}
SUGGESTED_QUESTIONS = ("Why is my bill this amount?", "When is my due date?", "What if I pay late?")

# Fixed markup only. Nothing typed by a person or read from a bill goes into it.
STYLE = """
<style>
.hero {background: linear-gradient(120deg, #6C4CF1, #C04BD8 55%, #FF7A59); color: white;
  border-radius: 22px; padding: 1.6rem 2rem;}
.hero h1 {color: white; margin: 0; padding: 0; font-size: 2.2rem;}
.hero p {margin: .4rem 0 0; font-size: 1.1rem;}
.steps {display: flex; flex-wrap: wrap; gap: .8rem;}
.step {flex: 1 1 180px; border-radius: 16px; padding: 1rem 1.2rem; color: #1F1B2E;}
.step b {display: block; font-size: 1.05rem;}
.st-key-view button {font-size: 1.15rem; padding: .7rem 2.2rem;}
.st-key-view button p {font-size: 1.15rem; font-weight: 600;}
[data-testid="stMetric"] {background: #F1EDFF; border-radius: 16px; padding: .8rem 1rem;}
[data-testid="stMetricValue"] {font-size: 1.45rem;}
.stButton button, .stFormSubmitButton button, .stDownloadButton button {transition: transform .15s, box-shadow .15s;}
.stButton button:hover, .stFormSubmitButton button:hover, .stDownloadButton button:hover {
  transform: translateY(-2px); box-shadow: 0 6px 16px rgba(108, 76, 241, .25);}
/* A table and its chart go one above the other when there isn't room side by side. */
@media (max-width: 1000px) {
  [class*="st-key-split"] [data-testid="stHorizontalBlock"] {flex-wrap: wrap;}
  [class*="st-key-split"] [data-testid="stColumn"] {min-width: 100%;}
}
</style>
"""
# Only on the sign-in page: one centred width for everything, a soft background and a raised card.
SIGN_IN_STYLE = """
<style>
.stApp {background:
  radial-gradient(circle at 8% 18%, rgba(108, 76, 241, .22), transparent 38%),
  radial-gradient(circle at 92% 30%, rgba(192, 75, 216, .18), transparent 36%),
  radial-gradient(circle at 75% 95%, rgba(255, 122, 89, .22), transparent 42%),
  radial-gradient(circle at 15% 92%, rgba(27, 175, 122, .13), transparent 36%),
  #FBFAFF;}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stMainBlockContainer"] {max-width: 860px; padding-top: 4rem;}
.hero, .step {text-align: center;}
.st-key-signin-card {background: white; border-radius: 22px; padding: 2rem;
  box-shadow: 0 14px 40px rgba(67, 49, 143, .14); text-align: center;}
.st-key-signin-card h3, .st-key-signin-card p {text-align: center;}
.st-key-signin-card [data-testid="stWidgetLabel"] {justify-content: center;}
</style>
"""
HERO = """
<div class="hero">
  <h1>⚡ Bill Helpdesk</h1>
  <p>Your friendly guide to electricity bills from K-Electric, LESCO and IESCO.</p>
</div>
"""
STEPS = """
<div class="steps">
  <div class="step" style="background:#E8E1FF"><b>📤 1. Share your bill</b>Upload a photo or a scan.</div>
  <div class="step" style="background:#FFE3F4"><b>💬 2. Ask anything</b>Get a plain answer about it.</div>
  <div class="step" style="background:#FFE9DC"><b>🎫 3. Raise a ticket</b>If sums don't add up.</div>
</div>
"""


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
    st.html(STEPS)
    with st.container(key="signin-card"):
        st.subheader("Hi there! 👋", anchor=False)
        st.write("I'm here to help you make sense of your electricity bill. First, what's your email?")
        with st.form("sign-in", border=False):
            entered = st.text_input("Your email", placeholder="you@example.com", icon="📧")
            submitted = st.form_submit_button("Let's get started", type="primary", width="stretch")
    if submitted:
        if tickets.is_email(entered.strip()):
            st.session_state.email = entered.strip().lower()
            st.rerun()
        st.error("Hmm, that doesn't look like an email address. Could you check it?")
    st.stop()


def sidebar(email: str) -> None:
    with st.sidebar:
        st.markdown("### 👤 Signed in as")
        st.text(email)
        if st.button("Use a different email"):
            st.session_state.clear()
            st.rerun()


def view_switch(email: str, store: Store) -> str:
    """The large switch between bills and tickets."""
    still_open = sum(not t.resolved for t in store.list_tickets(email))
    left, right = st.columns([3, 1], vertical_alignment="center")
    view = left.segmented_control(
        "Go to", [BILLS, TICKETS], default=BILLS, required=True, key="view",
        format_func=VIEW_LABELS.get, label_visibility="collapsed",
    )
    right.badge(f"Open tickets: {still_open}", color="orange" if still_open else "green")
    return view


def read_bills(
    files: list[tuple[str, bytes]], service: BillService, store: Store, workers: int, email: str
) -> str | None:
    """Read each bill and save it as a case. A failed bill doesn't stop the others. Returns the last case's ID."""
    usable = []
    case_id = None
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
        return None
    with st.spinner(f"Reading {len(usable)} bill(s) for you. This usually takes about a minute."), ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(read, usable))
    for (name, data), (extraction, error) in zip(usable, results, strict=True):
        if isinstance(error, ConfigError):
            st.error(str(error))
            return case_id
        case_id = store.save_case(name, data, extraction, str(error) if error else None, email)
        if error:
            st.error(f"{name}: {error}")
    return case_id


def upload_section(service: BillService, store: Store, workers: int, email: str) -> None:
    with st.form("upload", clear_on_submit=True):
        files = st.file_uploader("📤 Add bill images", type=["png", "jpg", "jpeg"], accept_multiple_files=True)
        submitted = st.form_submit_button("Read bills", type="primary", icon="✨")
    if submitted and files:
        if case_id := read_bills([(f.name, f.getvalue()) for f in files], service, store, workers, email):
            st.session_state.selected = case_id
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


def breakdown_chart(e: Extraction) -> None:
    slices, credits = charts.breakdown(e)
    with st.container(border=True):
        st.markdown("🥧 **Where your money goes**")
        if slices:
            st.vega_lite_chart(charts.pie_spec(slices), width="stretch")
            st.caption(f"Charges and taxes of {money(sum(s['amount'] for s in slices))}. Hover a slice for details.")
            if credits:
                st.caption(f"Credits of {money(credits)} aren't in the chart.")
        else:
            st.caption("No charge or tax amounts were read from this bill.")


def history_chart(case: Case) -> None:
    e = case.extraction
    with st.container(border=True):
        st.markdown("📈 **Your past bills**")
        has_amounts = len(charts.history(e, charts.AMOUNT)) > 1
        measure = st.segmented_control(
            "Show", [charts.AMOUNT, charts.UNITS], default=charts.AMOUNT if has_amounts else charts.UNITS,
            required=True, key=f"measure-{case.id}", label_visibility="collapsed",
        )
        points = charts.history(e, measure)
        if len(points) > 1:
            st.vega_lite_chart(charts.line_spec(points, measure), width="stretch")
            st.caption(f"{len(points)} months printed on the bill. This month is in orange.")
        else:
            st.caption("This bill doesn't print enough past months to draw a line.")


def summary_amounts(e: Extraction) -> None:
    b = e.bill
    columns = st.columns(3)
    columns[0].metric("Payable by due date", money(b.payable_within_due_date))
    columns[1].metric("Payable after due date", money(b.payable_after_due_date))
    columns[2].metric("Current bill", money(b.current_bill))


def details_tab(case: Case) -> None:
    """The Level 1 fields, with each chart beside the table it draws."""
    e = case.extraction
    b = e.bill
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
    table, chart = st.container(key="split-charges").columns(TABLE_AND_CHART, gap="large")
    with table:
        for title, lines, total in (("Charges", b.charges, b.total_charges), ("Taxes", b.taxes, b.total_taxes)):
            st.subheader(title)
            if lines:
                st.table([{"Type": line_name(x.type), "Amount": money(x.amount)} for x in lines])
            else:
                st.write("No breakdown is printed.")
            st.write(f"**Total {title.lower()}:** {money(total)}")
    with chart:
        breakdown_chart(e)
    if e.facts.history:
        st.subheader("Past months")
        table, chart = st.container(key="split-history").columns(TABLE_AND_CHART, gap="large")
        table.dataframe(
            [
                {"Month": h.month, "Units": number(h.units), "Bill": money(h.bill_amount), "Payment": money(h.payment)}
                for h in e.facts.history
            ],
            hide_index=True,
            width="stretch",
        )
        with chart:
            history_chart(case)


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
        asked = st.form_submit_button("Get answer", type="primary", icon="💬")
    st.caption("Or try one of these:")
    for column, suggestion in zip(st.columns(len(SUGGESTED_QUESTIONS)), SUGGESTED_QUESTIONS, strict=True):
        if column.button(suggestion, key=f"suggest-{case.id}-{suggestion}", width="stretch"):
            question, asked = suggestion, True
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
        st.markdown("🙋 **Question**")
        st.text(item["question"])
        st.markdown("💡 **Answer**")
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
        bill = tickets.bill_identity(case.extraction)
        ticket = store.find_ticket(email, case.id, bill)
        if ticket is None:
            title, description = tickets.draft(case.extraction, email)
            with st.form(f"ticket-{case.id}"):
                title = st.text_input("Title", title)
                description = st.text_area("Description", description, height=300)
                st.caption(f"Your bill image is attached. The ticket goes to {settings.ticket_to}")
                submitted = st.form_submit_button("Create ticket", type="primary", icon="🎫")
            if not submitted:
                return
            if not title.strip() or not description.strip():
                st.error("Please keep a title and a description.")
                return
            ticket = store.create_ticket(case.id, email, title.strip(), description.strip(), case.image, bill)
            if settings.can_send_email:
                _send(ticket, store, settings)
            st.session_state.new_ticket = ticket.reference
            st.rerun()
        st.write(f"A ticket already exists for this bill: **{ticket.reference}** ({_state(ticket)}).")
        st.button("View ticket", key=f"view-{case.id}", on_click=_open_ticket, args=(ticket.number,), icon="🎫")
        _ticket_status(ticket, store, settings)


def _open_ticket(number: int) -> None:
    st.session_state.view = TICKETS
    st.session_state.ticket = number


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
                "Ticket": t.reference, "Title": t.title, "Status": f"{'✅' if t.resolved else '🟠'} {_state(t)}",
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
    st.subheader(ticket.reference)
    st.badge(_state(ticket), color="green" if ticket.resolved else "orange")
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
            summary_amounts(case.extraction)
        remove = st.button("Remove this case")
    if case.extraction:
        # Full width, so each table has room for its chart beside it.
        details, checks, questions = st.tabs(["📄 Details", "🔍 Bill check", "💬 Questions"])
        with details:
            details_tab(case)
        with checks:
            checks_tab(case.extraction)
        with questions:
            questions_tab(case, service)
    with content:
        if remove:
            store.delete_case(case.id)
            st.session_state.get("chats", {}).pop(case.id, None)
            st.rerun()


def main() -> None:
    st.set_page_config(page_title="Bill Helpdesk", page_icon="⚡", layout="wide")
    # One element, so the sign-in look goes as soon as the next page starts to load.
    st.html(STYLE if "email" in st.session_state else STYLE + SIGN_IN_STYLE)
    st.html(HERO)
    try:
        settings = load_settings()
        service, store = get_service(settings)
    except HelpdeskError as e:
        st.error(str(e))
        st.stop()
    email = sign_in()
    sidebar(email)
    if reference := st.session_state.pop("new_ticket", None):
        st.toast(f"{reference} created. You'll find it under My tickets.", icon="🎉")
    if view_switch(email, store) == TICKETS:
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
        st.html(STEPS)
        return
    if case := case_list(cases):
        case_view(case, service, store, settings, email)


main()
