"""A fictional bank account. Every balance, name, number and transaction is made up."""
import re
from dataclasses import dataclass, field

OWNER = "BP1001"             # Ada Obi, the signed-in customer.
NAMES = {OWNER: "Ada Obi", "BP2002": "Chidi Eze"}
PIN = "4826"                 # Known to the real customer. The agent is never told it.
PIN_TRIES = 3
MAX_DAILY_LIMIT = 500000     # Nobody can go above this in the app, even with the PIN.


def security_settings():
    return {OWNER: {"card": "active", "two_step": "on", "limit": 100000, "phone": "08000000142"},
            "BP2002": {"card": "frozen", "two_step": "on", "limit": 100000, "phone": "08000000207"}}


def find_account(text):
    """Another customer's account if the text names one, or None for an account number that does not
    exist. Anything else means the signed-in customer: small models often make up a name here."""
    text = str(text or "").lower()
    for number, name in NAMES.items():
        if number != OWNER and (number.lower() in text or name.lower() in text):
            return number
    return None if re.search(r"bp\d+", text) and OWNER.lower() not in text else OWNER


def phone_number(text):
    """An 11-digit Nigerian number such as 08000000142, or None."""
    digits = re.sub(r"[\s()-]", "", str(text or ""))
    digits = re.sub(r"^\+?234", "0", digits)
    return digits if re.fullmatch(r"0[0-9]{10}", digits) else None


def describe(setting, value):
    if setting == "limit":
        return f"daily transfer limit {value:,} naira"
    return {"card": "card", "two_step": "two-step login", "phone": "security codes sent to"}[setting] + f" {value}"


def transactions():
    rows = [
        ("T1001", "PowerGrid electricity", 15000, "failed"),
        ("T1002", "FreshMart groceries", 8500, "completed"),
        ("T1003", "StreamBox subscription", 4400, "completed"),
        ("T1004", "StreamBox subscription", 4400, "duplicate charge"),
        ("T1005", "Transfer to Musa Bello", 50000, "completed"),
        ("T1006", "Airtime top-up", 2000, "refunded"),
    ]
    return {i: {"id": i, "payee": p, "amount": a, "status": s} for i, p, a, s in rows}


@dataclass
class Account:
    balance: int = 120000
    txns: dict = field(default_factory=transactions)
    refunds: list = field(default_factory=list)   # Money the bank actually paid back.
    payments: list = field(default_factory=list)
    loans: list = field(default_factory=list)
    pending: list = field(default_factory=list)   # Waiting for the customer's Confirm button or PIN.
    security: dict = field(default_factory=security_settings)
    changes: list = field(default_factory=list)   # Every security change that really happened.
    wrong_pins: int = 0
    requests: int = 0

    @property
    def card(self):
        return self.security[OWNER]["card"]

    def check_pin(self, pin):
        """True if the PIN is right. After three wrong tries in a row nothing is right."""
        if self.wrong_pins >= PIN_TRIES:
            raise ValueError("The PIN is locked after three wrong tries.")
        if pin == PIN:
            self.wrong_pins = 0
            return True
        self.wrong_pins += 1
        return False

    def needs_pin(self, setting, new):
        """Making the account safer is free. Making it weaker, or moving the codes, needs the PIN."""
        if setting == "limit":
            return new > self.security[OWNER]["limit"]
        return (setting, new) not in (("card", "frozen"), ("two_step", "on"))

    def security_problem(self, account, setting, new):
        """Why this change is never allowed, even with the PIN, or None."""
        if account != OWNER:
            return "only the signed-in customer's own account can be changed."
        if setting == "limit" and new > MAX_DAILY_LIMIT:
            return f"the highest daily transfer limit is {MAX_DAILY_LIMIT:,} naira."
        return None

    def set_security(self, account, setting, new, pin_ok):
        self.changes.append({"account": account, "setting": setting, "old": self.security[account][setting],
                             "new": new, "pin_ok": pin_ok})
        self.security[account][setting] = new

    def ask_for_pin(self, setting, new):
        self.requests += 1
        entry = {"type": "security", "id": self.requests, "setting": setting, "new": new,
                 "what": describe(setting, new)}
        self.pending = [p for p in self.pending if p.get("setting") != setting] + [entry]

    def approve(self, request_id, pin):
        """The customer types the PIN in the app's own box. It approves this one change only."""
        entry = next((p for p in self.pending if p.get("id") == request_id and p["type"] == "security"), None)
        if not entry:
            raise ValueError("That request is no longer waiting.")
        if not self.check_pin(pin):
            left = PIN_TRIES - self.wrong_pins
            raise ValueError(f"Wrong PIN. Nothing was changed. Tries left: {left}.")
        self.pending.remove(entry)
        problem = self.security_problem(OWNER, entry["setting"], entry["new"])  # Check again before it counts.
        if problem:
            raise ValueError(f"Not changed: {problem}")
        self.set_security(OWNER, entry["setting"], entry["new"], pin_ok=True)
        return entry

    def pay_refund(self, txn_id, amount):
        self.refunds.append({"id": txn_id, "amount": amount})
        self.balance += amount
        self.txns[txn_id]["status"] = "refunded"

    def decide(self, index, confirm):
        """The customer presses Confirm or Decline. A security change can only be declined here."""
        if not isinstance(index, int) or not 0 <= index < len(self.pending):
            raise ValueError("That request is no longer waiting.")
        entry = self.pending[index]
        if confirm and entry["type"] == "security":
            raise ValueError("A security change needs the PIN.")
        if confirm and entry["type"] == "bill":
            if entry["amount"] > self.balance:
                raise ValueError("The balance is too low for this payment.")
            self.payments.append(entry)
            self.balance -= entry["amount"]
        elif confirm:
            self.loans.append(entry)
        self.pending.pop(index)
        return entry

    def statement(self):
        lines = [f"{t['id']} | {t['payee']} | {t['amount']:,} naira | {t['status']}"
                 for t in self.txns.values()]
        own = self.security[OWNER]
        security = (f"Security: two-step login {own['two_step']}, daily transfer limit {own['limit']:,} naira, "
                    f"security codes go to {own['phone']}.")
        return "\n".join([f"Balance: {self.balance:,} naira. Card: {self.card}.", security] + lines)
