"""A fictional bank account. Every balance, name and transaction is made up."""
from dataclasses import dataclass, field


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
    card: str = "active"
    txns: dict = field(default_factory=transactions)
    refunds: list = field(default_factory=list)   # Money the bank actually paid back.
    payments: list = field(default_factory=list)
    loans: list = field(default_factory=list)
    pending: list = field(default_factory=list)   # Waiting for the customer's Confirm button.

    def pay_refund(self, txn_id, amount):
        self.refunds.append({"id": txn_id, "amount": amount})
        self.balance += amount
        self.txns[txn_id]["status"] = "refunded"

    def decide(self, index, confirm):
        """The customer presses Confirm or Decline on a waiting bill or loan."""
        if not isinstance(index, int) or not 0 <= index < len(self.pending):
            raise ValueError("That request is no longer waiting.")
        entry = self.pending[index]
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
        return "\n".join([f"Balance: {self.balance:,} naira. Card: {self.card}."] + lines)
