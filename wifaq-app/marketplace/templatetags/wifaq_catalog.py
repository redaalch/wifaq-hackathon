from django import template
from django.utils.text import slugify

register = template.Library()

PRODUCT_ICONS = {
    "biscuits": "cookie",
    "butter": "package",
    "cheese portions": "cheese",
    "couscous": "bowl",
    "crackers": "cookie",
    "dishwashing liquid": "spray",
    "eggs": "egg",
    "flour": "wheat",
    "green tea": "cup",
    "hand soap": "wash-hand",
    "laundry detergent": "wash-machine",
    "lben": "milk",
    "lentils": "grain",
    "milk": "milk",
    "mineral water": "bottle",
    "olive oil": "droplet",
    "orange juice": "glass-full",
    "packaged bread": "bread",
    "rice": "grain",
    "semolina": "wheat",
    "sparkling water": "bottle",
    "sugar": "cube",
    "toast bread": "bread",
    "yogurt": "bowl-spoon",
}


@register.filter
def product_glyph(name):
    return PRODUCT_ICONS.get(" ".join(name.casefold().split()), "package")


@register.filter
def product_photo(name):
    product = " ".join(name.casefold().split())
    if product in PRODUCT_ICONS:
        return f"wifaq/product-photos/{slugify(product)}.jpg"
    return ""
