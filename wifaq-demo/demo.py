"""Run the fictional Wifaq payment demo on the local machine."""

import argparse
from dataclasses import dataclass, field
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from secrets import token_hex, token_urlsafe
from urllib.parse import parse_qs, urlsplit

import cih_mock as cih


UNIT_PRICE = 6_000  # centimes
ORDERED = 10
ORDER_TOTAL = UNIT_PRICE * ORDERED
TOP_UP_LIMIT = 10_000  # dirhams per simulated request
ROLES = {"receiver": "Shop receiver", "supplier": "Supplier", "owner": "Shop owner"}
FUNDING_METHODS = {"cash_in": "CIH cash-in", "fatourati": "Fatourati code", "card": "Card payment"}


@dataclass(frozen=True)
class Scenario:
    title: str
    order: str
    invoice: str
    invoice_quantity: int
    carrier_quantity: int | None = None


SCENARIOS = {
    "delivery": Scenario("Partial delivery", "WF-104", "INV-104-R", 8),
    "conflict": Scenario("Matching claims, conflicting evidence", "WF-105", "INV-105", 10, 8),
}


@dataclass
class Order:
    received: int | None = None
    version: int = 0
    confirmed: bool = False
    reserved: int = 0
    paid: int = 0
    transfer_reference: str = ""
    events: list[str] = field(default_factory=list)


@dataclass
class TopUp:
    method: str
    amount: int
    confirmed: bool = False
    cash_in_token: str = ""
    provider_reference: str = ""


@dataclass
class DemoSession:
    role: str = "receiver"
    orders: dict[str, Order] = field(
        default_factory=lambda: {key: Order() for key in SCENARIOS}
    )
    top_ups: dict[str, TopUp] = field(default_factory=dict)
    bank: cih.CihMock = field(default_factory=cih.CihMock)
    verification: str = "unverified"

    @property
    def reserved(self):
        return sum(order.reserved for order in self.orders.values())

    @property
    def supplier_balance(self):
        return self.bank.supplier_balance

    @property
    def available(self):
        return self.bank.shop_balance - self.reserved


def money(centimes):
    return f"{centimes // 100:,} DH"


def cartons(quantity):
    if quantity is None:
        return "Awaiting count"
    return f"{quantity} carton{'s' if quantity != 1 else ''}"


def review_reasons(scenario, order):
    if not order.confirmed:
        return []
    reasons = []
    if scenario.carrier_quantity is not None and order.received != scenario.carrier_quantity:
        reasons.append(
            f"The carrier recorded {cartons(scenario.carrier_quantity)}. "
            f"The shop and supplier agreed to {cartons(order.received)}."
        )
    if order.received != scenario.invoice_quantity:
        reasons.append(
            f"The invoice covers {cartons(scenario.invoice_quantity)}. "
            f"The agreed receipt covers {cartons(order.received)}."
        )
    return reasons


def verify_owner(session, mandate_review):
    if session.role != "owner":
        return "Switch to Shop owner to run the verification fixture."
    if session.verification != "unverified":
        return ""
    bank = session.bank
    business = bank.post(cih.KYB, {
        "legalName": "Ifrane Corner Shop (fictional)", "legalForm": "ENTREPRISE_INDIVIDUELLE",
        "ice": "000000000000000", "taxId": "DEMO-IF", "creationDate": "2025-01-01",
        "activity": {"code": "COMMERCE_DETAIL"},
        "address": {"line1": "Demo shop", "city": "Ifrane"},
    })["result"]
    applicant = bank.post(cih.KYC, {
        "onboardingId": business["onboardingId"],
        "persons": [{
            "role": "MANDATAIRE" if mandate_review else "DIRIGEANT",
            "firstName": "Fictional", "lastName": "Applicant", "birthDate": "1990-01-01",
            "nationality": "MA", "idDocument": {"type": "CIN", "number": "DEMO", "expiryDate": "2030-01-01"},
            "phoneNumber": cih.SHOP_PHONE, "email": "shop@example.test",
        }],
    })["result"]["persons"][0]
    identity = bank.post(cih.IDENTITY, {
        "personId": applicant["personId"], "selfieImage": "demo-selfie",
        "documentFrontImage": "demo-id", "livenessSessionId": "demo-liveness",
    })["result"]
    if mandate_review or identity["status"] != "VERIFIED":
        session.verification = "review"
        return ""
    agreement = bank.post(cih.ESIGN, {
        "onboardingId": business["onboardingId"], "signerId": applicant["personId"],
        "documents": ["CGU", "CONVENTION_COMPTE"], "otp": cih.DEMO_OTP,
    })["result"]
    if agreement["status"] == "COMPLETED":
        session.verification = "approved"
    return ""


def update_top_up(session, action, fields):
    if session.role != "owner":
        return "Only the shop owner can add balance."
    if action == "top_up":
        method = fields.get("method")
        if method not in FUNDING_METHODS:
            return "Choose a demo funding method."
        if any(not top_up.confirmed for top_up in session.top_ups.values()):
            return "Complete the pending top-up before starting another."
        try:
            amount = int(fields.get("amount", ""))
        except ValueError:
            return "Enter a whole amount in dirhams."
        if not 1 <= amount <= TOP_UP_LIMIT:
            return f"Enter an amount between 1 DH and {TOP_UP_LIMIT:,} DH."
        reference = f"SIM-{token_hex(4).upper()}"
        top_up = TopUp(method, amount * 100)
        if method == "cash_in":
            top_up.cash_in_token = session.bank.post(cih.CASH_IN_START, {
                "Amount": cih.decimal_amount(top_up.amount), "ContractId": cih.SHOP_CONTRACT,
            })["result"]["token"]
        session.top_ups[reference] = top_up
        return ""

    top_up = session.top_ups.get(fields.get("reference"))
    if top_up is None:
        return "That top-up is no longer available. Open your wallet to start one."
    if top_up.confirmed:
        return ""
    if top_up.method == "cash_in":
        confirmed = session.bank.post(cih.CASH_IN_CONFIRM, {
            "Token": top_up.cash_in_token, "Amount": cih.decimal_amount(top_up.amount),
        })["result"]
        top_up.provider_reference = confirmed["transactionReference"]
    else:
        # Card and Fatourati remain separate demo collection fixtures.
        session.bank.shop_balance += top_up.amount
    top_up.confirmed = True
    return ""


def update(session, key, action, fields):
    order = session.orders[key]
    scenario = SCENARIOS[key]
    if action == "role":
        role = fields.get("role")
        if role in ROLES:
            session.role = role
            return ""
        return "Choose a demo role."
    if action == "reset":
        session.orders = {name: Order() for name in SCENARIOS}
        session.top_ups.clear()
        session.bank = cih.CihMock()
        session.verification = "unverified"
        session.role = "receiver"
        return ""
    if action in {"verify_owner", "review_mandate"}:
        return verify_owner(session, mandate_review=action == "review_mandate")
    if action in {"top_up", "confirm_top_up", "reserve", "approve"} and session.verification != "approved":
        return "Complete demo shop verification before moving funds."
    if action in {"top_up", "confirm_top_up"}:
        return update_top_up(session, action, fields)

    if fields.get("version") != str(order.version):
        return "This order changed. Review the current version and try again."

    if action == "reserve" and session.role == "owner":
        if order.paid or order.reserved:
            return ""
        if review_reasons(scenario, order):
            return "Resolve the discrepancy before reserving funds for this order."
        if session.available < ORDER_TOTAL:
            return f"Add balance before reserving {money(ORDER_TOTAL)} for this order."
        order.reserved = ORDER_TOTAL
        order.events.append(f"Owner reserved {money(ORDER_TOTAL)} from shop balance.")
        return ""

    if action == "receive" and session.role == "receiver" and not order.paid:
        try:
            quantity = int(fields.get("quantity", ""))
        except ValueError:
            return "Enter a whole number of cartons."
        if not 0 <= quantity <= ORDERED:
            return f"Enter a count from 0 to {ORDERED}."
        order.received = quantity
        order.version += 1
        order.confirmed = False
        order.events.append(f"Shop receiver recorded {cartons(quantity)} on version {order.version}.")
        return ""

    if action == "confirm" and session.role == "supplier" and order.received is not None and not order.paid:
        if not order.confirmed:
            order.confirmed = True
            order.events.append(f"Supplier confirmed version {order.version}.")
            if review_reasons(scenario, order):
                order.events.append("Wifaq paused settlement for review.")
        return ""

    if action == "approve" and session.role == "owner":
        if order.paid:
            return ""
        if not order.confirmed or review_reasons(scenario, order):
            return "Payment is unavailable. Check the confirmed count and review status."
        amount = order.received * UNIT_PRICE
        if not order.reserved or amount > order.reserved:
            return "Reserve funds for this order before releasing payment."
        remainder = order.reserved - amount
        if amount:
            bank = session.bank
            started = bank.post(cih.TRANSFER_START, {
                "ClientNote": scenario.order, "ContractId": cih.SHOP_CONTRACT,
                "Amount": cih.decimal_amount(amount), "DestinationPhone": cih.SUPPLIER_PHONE,
                "MobileNumber": cih.SHOP_PHONE,
            })["result"][0]
            otp = bank.post(cih.TRANSFER_OTP, {"phoneNumber": cih.SHOP_PHONE})["result"][0]["codeOtp"]
            bank.post(cih.TRANSFER_CONFIRM, {
                "MobileNumber": cih.SHOP_PHONE, "ContractId": cih.SHOP_CONTRACT,
                "Otp": otp, "ReferenceId": started["referenceId"],
            })
            order.transfer_reference = started["referenceId"]
        order.paid = amount
        order.reserved = 0
        if amount:
            order.events.append(f"Owner paid {money(amount)} into the supplier's demo wallet.")
        if remainder:
            order.events.append(f"Wifaq released {money(remainder)} back to the shop's available balance.")
        return ""

    return "This action is unavailable in the current role or order state."


def form(key, action, body, version=None, extra_class=""):
    version_field = (
        f'<input type="hidden" name="version" value="{version}">' if version is not None else ""
    )
    return (
        f'<form action="/?case={key}" method="post" class="{extra_class}">'
        f'<input type="hidden" name="action" value="{action}">{version_field}{body}</form>'
    )


def button(label, primary=True):
    css_class = "primary" if primary else "secondary"
    return f'<button type="submit" class="{css_class}">{escape(label)}</button>'


def order_status(order, reasons):
    if order.paid:
        return "Paid in simulation", "paid"
    if reasons:
        return "Review required", "review"
    if order.confirmed:
        if not order.received:
            return "No payment due", "neutral"
        return ("Ready for approval" if order.reserved else "Awaiting reservation"), "neutral"
    return ("Awaiting supplier" if order.received is not None else "Awaiting shop count"), "neutral"


def next_action(key, scenario, order, session, reasons):
    role = session.role
    if order.paid:
        amount = money(order.paid)
        shared_receipt = (
            f'<p>Wallet receipt <strong>SIM-{scenario.order}</strong></p>'
            f'<p>CIH mock transfer <strong>{escape(order.transfer_reference)}</strong></p>'
        )
        if role == "owner":
            shared_receipt += f'''
                <div class="expense">
                  <h3>Supplier expense recorded</h3>
                  <p><strong>{amount}</strong> for {cartons(order.received)} of milk</p>
                  <p>{money(ORDER_TOTAL - order.paid)} released back to shop balance</p>
                  <p>Stock purchases · Order {scenario.order}</p>
                </div>'''
        return shared_receipt
    if role == "receiver":
        quantity = order.received if order.received is not None else ""
        label = "Record count" if order.received is None else "Revise count"
        return form(key, "receive", f'''
            <label for="quantity">Cartons accepted</label>
            <div class="count-control">
              <input type="number" id="quantity" name="quantity" min="0" max="{ORDERED}"
                     step="1" value="{quantity}" required>
              {button(label)}
            </div>''', order.version)
    if role == "supplier":
        if order.received is None:
            return "<p>The shop receiver records the count first.</p>"
        if order.confirmed:
            return "<p>You confirmed this version of the delivery.</p>"
        return form(key, "confirm", button(f"Confirm {cartons(order.received)}"), order.version)
    if reasons:
        return "<p>Payment is paused while the shop checks the discrepancy.</p>"
    if session.verification != "approved":
        return "<p>Run the shop verification fixture to unlock payment.</p>"
    if order.confirmed and order.received == 0:
        if order.reserved:
            return form(key, "approve", button("Release funds to shop balance"), order.version)
        return "<p>Both sides agreed that zero cartons arrived.</p>"
    if not order.reserved:
        if session.available < ORDER_TOTAL:
            return f"<p>Add balance to reserve {money(ORDER_TOTAL)} for this delivery.</p>"
        return form(key, "reserve", button(f"Reserve {money(ORDER_TOTAL)}"), order.version)
    if not order.confirmed:
        return "<p>Release opens after the supplier confirms the shop's count.</p>"
    return form(key, "approve", button(f"Pay supplier {money(order.received * UNIT_PRICE)}"), order.version)


def wallet_panel(session, key):
    if session.role == "supplier":
        return f'''
            <section class="wallet supplier-wallet" aria-labelledby="wallet-heading">
              <h2 id="wallet-heading">Supplier wallet <span class="wallet-label">Simulated</span></h2>
              <strong>{money(session.supplier_balance)} received</strong>
            </section>'''
    if session.role != "owner":
        return ""

    if session.verification != "approved":
        if session.verification == "review":
            controls = "<p>Business and identity matched. The applicant’s mandate is under review.</p>"
        else:
            controls = (
                form(key, "verify_owner", button("Simulate verified owner"))
                + form(key, "review_mandate", button("Simulate missing mandate", primary=False))
            )
        return f'''
            <section class="wallet" aria-labelledby="wallet-heading">
              <div>
                <h2 id="wallet-heading">Shop wallet <span class="wallet-label">Simulation</span></h2>
                <p>Payments locked while shop verification is pending.</p>
              </div>
              <div class="wallet-controls">{controls}</div>
            </section>'''

    pending = next(
        ((reference, top_up) for reference, top_up in session.top_ups.items() if not top_up.confirmed),
        None,
    )
    if pending:
        reference, top_up = pending
        reference_label, confirm_label = {
            "cash_in": ("Demo cash-in reference", "Confirm CIH cash-in"),
            "fatourati": ("Demo Fatourati code", "Simulate Fatourati payment"),
            "card": ("Demo card reference", "Simulate card approval"),
        }[top_up.method]
        controls = f'''
            <p class="wallet-pending">Awaiting confirmation · {money(top_up.amount)}</p>
            <p>{reference_label} <strong>{reference}</strong></p>
            {form(key, "confirm_top_up", f'<input type="hidden" name="reference" value="{reference}">' + button(confirm_label))}
        '''
    else:
        funding_buttons = "".join(
            f'<button type="submit" name="method" value="{method}">{label}</button>'
            for method, label in FUNDING_METHODS.items()
        )
        controls = form(key, "top_up", f'''
            <label for="top-up-amount">Add balance</label>
            <div class="wallet-controls">
              <input type="number" id="top-up-amount" name="amount" min="1" max="{TOP_UP_LIMIT}"
                     step="1" value="600" aria-label="Top-up amount in dirhams" required>
              {funding_buttons}
            </div>''')
        if session.top_ups:
            last = next(reversed(session.top_ups.values()))
            controls += f'<p class="wallet-label">Last top-up: {money(last.amount)} · {FUNDING_METHODS[last.method]}</p>'
            if last.provider_reference:
                controls += f'<p class="wallet-label">CIH mock reference {escape(last.provider_reference)}</p>'

    return f'''
        <section class="wallet" aria-labelledby="wallet-heading">
          <div>
            <h2 id="wallet-heading">Shop wallet <span class="wallet-label">Simulated</span></h2>
            <p>Shop verified in CIH mock · Payments enabled</p>
            <dl class="wallet-totals">
              <div><dt>Available</dt><dd>{money(session.available)}</dd></div>
              <div><dt>Reserved</dt><dd>{money(session.reserved)}</dd></div>
            </dl>
          </div>
          <div class="wallet-funding">{controls}</div>
        </section>'''


def bank_trace(session):
    if session.role != "owner" or not session.bank.trace:
        return ""
    calls = "".join(
        f'<li><code>POST {escape(path)}</code> · {status} · {escape(outcome)}</li>'
        for path, status, outcome in session.bank.trace
    )
    return f'<details class="journal"><summary>CIH mock API calls</summary><ol>{calls}</ol></details>'


def render(session, key, error=""):
    scenario = SCENARIOS[key]
    order = session.orders[key]
    reasons = review_reasons(scenario, order)
    status, tone = order_status(order, reasons)
    cases = "".join(
        f'<a href="/?case={name}"{" aria-current=page" if name == key else ""}>{item.title}</a>'
        for name, item in SCENARIOS.items()
    )
    role_buttons = "".join(
        f'<button name="role" value="{name}" aria-pressed="{str(session.role == name).lower()}">'
        f'{label}</button>'
        for name, label in ROLES.items()
    )
    rows = [
        ("Purchase order", f"{cartons(ORDERED)} at {money(UNIT_PRICE)} each"),
        ("Shop count", cartons(order.received)),
        ("Supplier confirmation", cartons(order.received) if order.confirmed else "Awaiting confirmation"),
        (f"Supplier invoice {scenario.invoice}", money(scenario.invoice_quantity * UNIT_PRICE)),
    ]
    if scenario.carrier_quantity is not None:
        rows.append(("Independent carrier record (simulated)", cartons(scenario.carrier_quantity)))
    records = "".join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in rows)
    review = ""
    if reasons:
        details = "".join(f"<li>{reason}</li>" for reason in reasons)
        review = f'<div class="review-note"><strong>Evidence mismatch</strong><ul>{details}</ul></div>'
    amount = "Awaiting agreement" if not order.confirmed else money(order.received * UNIT_PRICE)
    if reasons:
        amount += " requested"
    reservation = "" if order.paid else (
        f'<p class="reservation">{money(order.reserved)} reserved for this order</p>'
        if order.reserved else '<p class="reservation">Funds not yet reserved</p>'
    )
    outstanding = (
        f"<p>{cartons(ORDERED - order.received)} outstanding</p>"
        if order.confirmed and not reasons else ""
    )
    steps = (
        "<ol>" + "".join(f"<li>{escape(event)}</li>" for event in order.events) + "</ol>"
        if order.events else "<p>The order journal starts when the receiver records a count.</p>"
    )
    error_notice = f'<p role="alert" class="error">{escape(error)}</p>' if error else ""
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Pay for What Arrived | Team Wifaq</title>
  <link href="/style.css" rel="stylesheet">
</head>
<body>
  <header class="site-header">
    <div class="frame header-inner">
      <p class="identity"><span lang="ar" dir="rtl">وفاق</span> Team Wifaq</p>
      <p class="environment">Hackathon simulation</p>
    </div>
  </header>
  <main class="frame">
    <h1>Pay for What Arrived</h1>
    <nav class="cases" aria-label="Demo cases">{cases}</nav>
    <div class="toolbar">
      {form(key, "role", role_buttons, extra_class="roles")}
      {form(key, "reset", button("Reset demo", primary=False))}
    </div>
    {error_notice}
    {wallet_panel(session, key)}
    <div class="ledger">
      <section class="evidence" aria-labelledby="evidence-heading">
        <div class="section-heading">
          <h2 id="evidence-heading">Delivery records</h2><span>{scenario.order}</span>
        </div>
        <p class="supplier">Ifrane Corner Shop / Atlas Dairy Supply</p>
        <dl>{records}</dl>
        {review}
      </section>
      <section class="settlement {tone}" aria-labelledby="payment-heading">
        <p class="status">{status}</p>
        <h2 id="payment-heading">{amount}</h2>
        {outstanding}
        <p>Supplier wallet <strong>Atlas Dairy Supply</strong></p>
        {reservation}
        <div class="settlement-action">{next_action(key, scenario, order, session, reasons)}</div>
      </section>
    </div>
    <section class="journal" aria-labelledby="journal-heading">
      <h2 id="journal-heading">Order journal</h2>
      {steps}
    </section>
    {bank_trace(session)}
  </main>
</body>
</html>'''


class DemoHandler(BaseHTTPRequestHandler):
    sessions = {}
    css = Path(__file__).with_name("style.css")

    def respond(self, status, body, content_type, session_id=None):
        content = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("Cache-Control", "no-store")
        if session_id:
            self.send_header(
                "Set-Cookie", f"wifaq_demo={session_id}; Path=/; HttpOnly; SameSite=Strict"
            )
        self.end_headers()
        self.wfile.write(content)

    def session(self):
        cookies = SimpleCookie(self.headers.get("Cookie", ""))
        existing = cookies.get("wifaq_demo")
        if existing and existing.value in self.sessions:
            return self.sessions[existing.value], None
        session_id = token_urlsafe(24)
        session = self.sessions[session_id] = DemoSession()
        return session, session_id

    def dispatch(self, is_post=False):
        url = urlsplit(self.path)
        if not is_post and url.path == "/style.css":
            self.respond(200, self.css.read_text(), "text/css; charset=utf-8")
            return
        if url.path != "/":
            self.send_error(404)
            return
        key = parse_qs(url.query).get("case", ["delivery"])[0]
        if key not in SCENARIOS:
            self.send_error(404)
            return
        session, session_id = self.session()
        error = ""
        if is_post:
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 1024:
                    raise ValueError
                body = self.rfile.read(length).decode("utf-8")
                fields = {name: values[0] for name, values in parse_qs(body).items()}
            except ValueError:
                self.send_error(400)
                return
            error = update(session, key, fields.get("action"), fields)
            if not error:
                self.send_response(303)
                self.send_header("Location", f"/?case={key}")
                if session_id:
                    self.send_header(
                        "Set-Cookie", f"wifaq_demo={session_id}; Path=/; HttpOnly; SameSite=Strict"
                    )
                self.end_headers()
                return
        self.respond(409 if error else 200, render(session, key, error), "text/html; charset=utf-8", session_id)

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch(is_post=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=8765)
    args = cli.parse_args()
    with HTTPServer(("127.0.0.1", args.port), DemoHandler) as server:
        print(f"Team Wifaq demo at http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
