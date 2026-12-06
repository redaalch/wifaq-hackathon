from django import forms
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from .access import business_member
from .help_assistant import GUIDES, PRIVATE_DETAILS, PRIVATE_MESSAGE, gemini_answer, guide_for, reserve_gemini_request
from .models import Business


class HelpQuestionForm(forms.Form):
    question = forms.CharField(label="Your question", max_length=500, widget=forms.Textarea(attrs={
        "rows": 2, "placeholder": "Ask how something works…", "dir": "auto", "aria-describedby": "help-privacy",
    }))


@business_member
@require_http_methods(["GET", "POST"])
def help_assistant(request, membership):
    configured = bool(settings.GEMINI_API_KEY)
    if membership.business.kind == Business.Kind.SUPPLIER:
        choices = ("delivery", "dispute", "payout", "verification")
    elif membership.is_owner:
        choices = ("verification", "membership", "wallet", "delivery", "dispute")
    else:
        choices = ("delivery", "dispute")
    form = HelpQuestionForm()
    question = answer = source = error = ""
    status = 200
    if request.method == "POST":
        topic = request.POST.get("topic")
        if topic in choices:
            question, answer, _ = GUIDES[topic]
            source = "guide"
        else:
            form = HelpQuestionForm(request.POST)
            if not form.is_valid():
                error = "Enter a question of up to 500 characters."
                status = 400
            else:
                question = form.cleaned_data["question"]
                if PRIVATE_DETAILS.search(question):
                    error = PRIVATE_MESSAGE
                    status = 400
                else:
                    answer = (
                        gemini_answer(question, membership)
                        if configured and reserve_gemini_request(request.user.pk) else None
                    )
                    source = "gemini" if answer else "guide"
                    answer = answer or guide_for(question)
        if request.headers.get("Accept") == "application/json":
            return JsonResponse({"error": error} if error else {
                "question": question, "answer": answer, "source": source,
            }, status=status)
        if not error:
            form = HelpQuestionForm()
    return render(request, "accounts/help.html", {
        "membership": membership, "form": form, "configured": configured,
        "topics": [(topic, GUIDES[topic][0]) for topic in choices],
        "question": question if answer else "", "answer": answer, "source": source, "error": error,
    }, status=status)
