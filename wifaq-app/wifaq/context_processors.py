from django.conf import settings


def hosted_demo(request):
    return {"hosted_demo": settings.HOSTED_DEMO}
