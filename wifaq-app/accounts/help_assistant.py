import http.client
import json
import logging
import re

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Business, HelpQuota

logger = logging.getLogger(__name__)

GUIDES = {
    "verification": (
        "How do I verify my business?",
        "Open Business verification from your account menu. Choose Registered business, Auto-entrepreneur, or the existing CIH business customer route. Support checks the registration and your authority separately and can request specific proof.",
        "verification, verify, registration, rnae, ice, vérification, registre, التحقق, السجل",
    ),
    "membership": (
        "How does shop membership work?",
        "A shop owner activates membership to browse suppliers and place new orders. In the demo it costs 149 DH for 30 days, or 126.65 DH with recorded CIH eligibility. Existing orders remain accessible when membership ends.",
        "membership, subscription, subscribe, abonnement, adhésion, اشتراك, العضوية",
    ),
    "wallet": (
        "How do I top up the wallet?",
        "A shop owner opens Wallet, enters an amount, and continues to demo checkout. Choose Bank card or Fatourati and use the sample details. A confirmed top-up adds the amount to the demo wallet. See its reference in Billing → Top-ups.",
        "wallet, top up, top-up, fund, fatourati, card, balance, portefeuille, recharge, محفظة, فاتورتي, الرصيد",
    ),
    "delivery": (
        "How do I check in a delivery?",
        "The supplier owner generates a delivery QR on the accepted order. The shop opens the same order and scans it or enters the short code. The code works once and expires after 15 minutes. After check-in, the shop reports the quantity and the supplier responds.",
        "delivery, qr, scan, check in, handoff, code, livraison, التسليم, توصيل, رمز",
    ),
    "settlement": (
        "How do I pay for what arrived?",
        "The shop owner reserves the order amount. The shop reports the count, the supplier confirms, and the shop owner approves the agreed payment. In the demo, the supplier receives the accepted amount and any remainder returns to the shop wallet. Both sides can see the receipt on the order.",
        "pay, reserve, payment, settlement, refund, receipt, paiement, réservation, remboursement, دفع, حجز, إيصال",
    ),
    "dispute": (
        "What if items are missing?",
        "Open the order and select Report a discrepancy. Both businesses use the same ticket and can submit a staged packing or opening clip. Reserved funds stay in place during review. The assigned reviewer can record a decision and the simulated split appears on the ticket.",
        "dispute, missing, discrepancy, damaged, evidence, shortage, ticket, litige, manquant, نزاع, ناقص, مفقود",
    ),
    "payout": (
        "How do I track a supplier payout?",
        "The supplier owner opens View supplier payout on a settled order or chooses it under Billing → Payouts. Request the payout and use its reference to match it to the order. A failed simulated payout returns funds to the wallet and can be retried.",
        "payout, cash out, cash-out, withdraw, deposit, virement, retrait, سحب, تحويل",
    ),
}

DEFAULT_ANSWER = "Ask about verification, membership, wallet funding, the delivery QR, order payment, disputes, or supplier payouts. You can also choose a suggested question."
PRIVATE_DETAILS = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|(?:\d[ \-]*){9,}", re.IGNORECASE)
PRIVATE_MESSAGE = "Leave out email addresses, card numbers, and other private details. Ask how the feature works in general."


def guide_for(question):
    words = re.sub(r"[^\w]+", " ", question.casefold()).strip()
    padded = f" {words} "
    scores = {}
    for name, (_, _, aliases) in GUIDES.items():
        scores[name] = sum(
            f" {alias.replace('-', ' ')} " in padded for alias in aliases.split(", ")
        )
    topic = max(scores, key=scores.get)
    return GUIDES[topic][1] if scores[topic] else DEFAULT_ANSWER


@transaction.atomic
def reserve_gemini_request(user_id):
    today = timezone.localdate()
    for scope, limit in (("all", 120), (f"user-{user_id}", 12)):
        HelpQuota.objects.get_or_create(scope=scope, defaults={"day": today})
        buckets = HelpQuota.objects.filter(scope=scope)
        buckets.exclude(day=today).update(day=today, requests=0)
        if not buckets.filter(requests__lt=limit).update(requests=F("requests") + 1):
            transaction.set_rollback(True)
            return False
    return True


def gemini_answer(question, membership):
    roles = {
        Business.Kind.SHOP: "shop owner" if membership.is_owner else "shop receiver",
        Business.Kind.SUPPLIER: "supplier owner",
    }
    notes = "\n".join(answer for _, answer, _ in GUIDES.values())
    instruction = (
        "You are Wifaq Help for a Moroccan hackathon prototype. Use only the product notes below. "
        "Reply briefly in the user's language, including French, Arabic or Darija if requested. "
        "Return plain text. Explain the steps available to the user's role. "
        "You cannot access any account, ticket, order status or balance. Never claim to take an action, "
        "collect a credential, or offer financial or legal advice. Payments and CIH verification are simulated. "
        "If the question is outside the notes, point the user to a relevant Wifaq screen or say you do not know. "
        f"User role: {roles[membership.business.kind]}.\n\n{notes}"
    )
    body = {
        "systemInstruction": {"parts": [{"text": instruction}]},
        "contents": [{"role": "user", "parts": [{"text": question}]}],
        "generationConfig": {"maxOutputTokens": 450, "temperature": 0.2},
    }
    model = settings.GEMINI_MODEL
    if not re.fullmatch(r"gemini-[a-z0-9.-]+", model):
        logger.warning("Wifaq Help has an invalid Gemini model configuration.")
        return None
    connection = http.client.HTTPSConnection("generativelanguage.googleapis.com", timeout=7)
    try:
        connection.request(
            "POST", f"/v1beta/models/{model}:generateContent", json.dumps(body).encode(),
            {"Content-Type": "application/json", "x-goog-api-key": settings.GEMINI_API_KEY},
        )
        response = connection.getresponse()
        if response.status != 200:
            logger.warning("Wifaq Help Gemini request returned HTTP %d.", response.status)
            return None
        result = json.loads(response.read(64 * 1024))
        candidate = result["candidates"][0]
        if candidate.get("finishReason") not in (None, "STOP"):
            return None
        parts = candidate["content"]["parts"]
        answer = "\n".join(part["text"] for part in parts if "text" in part and not part.get("thought")).strip()
        return answer[:1800] or None
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, IndexError, AttributeError):
        logger.warning("Wifaq Help could not read a Gemini answer.")
        return None
    finally:
        connection.close()
