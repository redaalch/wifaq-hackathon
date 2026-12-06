"""In-process CIH contract fixtures for the hackathon. No network or credentials."""

from dataclasses import dataclass, field
from decimal import Decimal
from secrets import token_hex


BAAS = "/gateway/external/baas-pro/1.0"
WALLET = "/gateway/external/wallets/2.0"
KYB = BAAS + "/onboarding/kyb"
KYC = BAAS + "/onboarding/kyc"
IDENTITY = BAAS + "/identity/proof"
ESIGN = BAAS + "/onboarding/esign"
CASH_IN_START = WALLET + "/merchant/cash/in/simulation"
CASH_IN_CONFIRM = WALLET + "/merchant/cash/in/confirmation"
TRANSFER_START = WALLET + "/merchant/transaction/simulation"
TRANSFER_OTP = WALLET + "/merchant/transaction/otp"
TRANSFER_CONFIRM = WALLET + "/merchant/transaction/confirmation"

SHOP_CONTRACT = "LAN-WIFAQ-DEMO-SHOP"
SHOP_PHONE = "212600000001"
SUPPLIER_PHONE = "212600000002"
DEMO_OTP = "123456"


def decimal_amount(centimes):
    return f"{Decimal(centimes).scaleb(-2):.2f}"


@dataclass
class CihMock:
    shop_balance: int = 0
    supplier_balance: int = 0
    trace: list[tuple[str, int, str]] = field(default_factory=list)
    cash_ins: dict[str, dict] = field(default_factory=dict)
    transfers: dict[str, dict] = field(default_factory=dict)

    def response(self, path, status, result, outcome):
        self.trace.append((path, status, outcome))
        return {"result": result}

    def post(self, path, body):
        """Run only the documented subset exercised by the sample journey."""
        handlers = {
            KYB: self.kyb,
            KYC: self.kyc,
            IDENTITY: self.identity,
            ESIGN: self.esign,
            CASH_IN_START: self.start_cash_in,
            CASH_IN_CONFIRM: self.confirm_cash_in,
            TRANSFER_START: self.start_transfer,
            TRANSFER_OTP: self.transfer_otp,
            TRANSFER_CONFIRM: self.confirm_transfer,
        }
        return handlers[path](body)

    def kyb(self, body):
        if len(body["ice"]) != 15 or not body["ice"].isdigit():
            raise ValueError("The demo business identifier must have 15 digits.")
        result = {
            "onboardingId": "onb_WIFAQ_DEMO",
            "status": "PENDING_KYC",
            "companyChecks": {"registryMatch": "MATCH"},
            "nextStep": "SUBMIT_KYC",
        }
        return self.response(KYB, 201, result, result["status"])

    def kyc(self, body):
        result = {
            "onboardingId": body["onboardingId"],
            "status": "PENDING_IDENTITY",
            "persons": [{
                "personId": "per_WIFAQ_DEMO",
                "role": body["persons"][0]["role"],
                "status": "PENDING_IDENTITY_PROOF",
            }],
        }
        return self.response(KYC, 201, result, result["status"])

    def identity(self, body):
        result = {"personId": body["personId"], "status": "VERIFIED", "livenessCheck": "PASSED"}
        return self.response(IDENTITY, 200, result, result["status"])

    def esign(self, body):
        if body["otp"] != DEMO_OTP:
            raise ValueError("The demo signing code is invalid.")
        result = {"onboardingId": body["onboardingId"], "status": "COMPLETED"}
        return self.response(ESIGN, 200, result, result["status"])

    def start_cash_in(self, body):
        if body["ContractId"] != SHOP_CONTRACT or Decimal(body["Amount"]) <= 0:
            raise ValueError("The demo cash-in needs a valid wallet and a positive amount.")
        token = token_hex(16).upper()
        result = {"token": token, "cardId": body["ContractId"], "amountToCollect": float(body["Amount"])}
        self.cash_ins[token] = {"amount": body["Amount"], "cardId": body["ContractId"], "reference": ""}
        return self.response(CASH_IN_START, 200, result, "Awaiting cash-in confirmation")

    def confirm_cash_in(self, body):
        cash_in = self.cash_ins[body["Token"]]
        if body["Amount"] != cash_in["amount"]:
            raise ValueError("The cash-in amount changed.")
        if not cash_in["reference"]:
            self.shop_balance += int(Decimal(body["Amount"]) * 100)
            cash_in["reference"] = f"CASH-{token_hex(4).upper()}"
        result = {"transactionReference": cash_in["reference"], "cardId": cash_in["cardId"]}
        return self.response(CASH_IN_CONFIRM, 200, result, cash_in["reference"])

    def start_transfer(self, body):
        if (body["ContractId"], body["MobileNumber"], body["DestinationPhone"]) != (
            SHOP_CONTRACT, SHOP_PHONE, SUPPLIER_PHONE,
        ) or Decimal(body["Amount"]) <= 0:
            raise ValueError("The demo transfer needs valid wallets and a positive amount.")
        reference = f"M2M-{token_hex(4).upper()}"
        self.transfers[reference] = {
            "amount": int(Decimal(body["Amount"]) * 100),
            "contract": body["ContractId"], "sender": body["MobileNumber"], "result": None,
        }
        result = [{"referenceId": reference, "amount": body["Amount"], "totalFrai": "0.00"}]
        return self.response(TRANSFER_START, 200, result, reference)

    def transfer_otp(self, body):
        if body["phoneNumber"] != SHOP_PHONE:
            raise ValueError("The demo payer does not match.")
        return self.response(TRANSFER_OTP, 200, [{"codeOtp": DEMO_OTP}], "Demo OTP returned")

    def confirm_transfer(self, body):
        transfer = self.transfers[body["ReferenceId"]]
        if (body["ContractId"], body["MobileNumber"], body["Otp"]) != (
            transfer["contract"], transfer["sender"], DEMO_OTP,
        ):
            raise ValueError("The demo transfer approval does not match.")
        if transfer["result"] is None:
            if transfer["amount"] > self.shop_balance:
                raise ValueError("The demo wallet has insufficient funds.")
            self.shop_balance -= transfer["amount"]
            self.supplier_balance += transfer["amount"]
            transfer["result"] = {"value": decimal_amount(self.shop_balance)}
        return self.response(TRANSFER_CONFIRM, 200, transfer["result"], "Transfer confirmed")
