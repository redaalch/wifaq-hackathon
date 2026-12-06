from django import forms
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from .access import business_member
from .help_assistant import GUIDES, PRIVATE_DETAILS, PRIVATE_MESSAGE, gemini_answer, guide_for, reserve_gemini_request
from .models import Business


TOPIC_LABELS = {
    "verification": "Business verification",
    "membership": "Shop membership",
    "wallet": "Wallet top-ups",
    "delivery": "Delivery QR",
    "settlement": "Pay for what arrived",
    "dispute": "Missing items",
    "payout": "Supplier payouts",
}


class HelpQuestionForm(forms.Form):
    question = forms.CharField(label="Your question", max_length=500, widget=forms.Textarea(attrs={
        "rows": 2, "placeholder": "Ask a question…", "dir": "auto", "enterkeyhint": "send",
        "aria-describedby": "help-privacy",
    }))


def help_choices(membership):
    if membership is None:
        return ("settlement", "membership", "delivery", "dispute")
    if membership.business.kind == Business.Kind.SUPPLIER:
        return ("delivery", "dispute", "payout", "verification")
    if membership.is_owner:
        return ("delivery", "wallet", "dispute", "membership", "verification")
    return ("delivery", "dispute")


def help_context(membership=None, first_name=""):
    if not settings.DEMO_MODE:
        return None
    return {
        "form": HelpQuestionForm(),
        "configured": bool(membership and settings.GEMINI_API_KEY),
        "first_name": first_name,
        "topics": [(topic, TOPIC_LABELS[topic]) for topic in help_choices(membership)],
        "action": reverse("help-assistant" if membership else "guest-help"),
        "fallback": reverse("help-assistant" if membership else "how-it-works"),
    }


def help_reply(request, membership=None):
    topic = request.POST.get("topic")
    if topic in help_choices(membership):
        question, answer, _ = GUIDES[topic]
        return {"question": question, "answer": answer, "source": "guide"}
    form = HelpQuestionForm(request.POST)
    if not form.is_valid():
        return {"error": "Enter a question of up to 500 characters."}
    question = form.cleaned_data["question"]
    if PRIVATE_DETAILS.search(question):
        return {"error": PRIVATE_MESSAGE}
    answer = None
    if membership and settings.GEMINI_API_KEY and reserve_gemini_request(request.user.pk):
        answer = gemini_answer(question, membership)
    return {
        "question": question,
        "answer": answer or guide_for(question),
        "source": "gemini" if answer else "guide",
    }


@business_member
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("question")
def help_assistant(request, membership):
    context = help_context(membership, request.user.first_name)
    if request.method == "GET":
        return render(request, "accounts/help.html", {"membership": membership, "help_chat": context})
    result = help_reply(request, membership)
    status = 400 if "error" in result else 200
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(result, status=status)
    if "error" in result:
        context["form"] = HelpQuestionForm(request.POST)
    context.update(result)
    return render(request, "accounts/help.html", {"membership": membership, "help_chat": context}, status=status)


@require_POST
@sensitive_post_parameters("question")
def guest_help(request):
    result = help_reply(request)
    return JsonResponse(result, status=400 if "error" in result else 200)
