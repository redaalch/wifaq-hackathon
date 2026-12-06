from django import template

register = template.Library()


@register.filter
def business_initials(name):
    return "".join(word[0].upper() for word in name.split()[:2])
