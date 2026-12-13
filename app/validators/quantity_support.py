"""Generic unit bindings around the unchanged Brigand numeric Validator v3.

Exact numeric/unit identity only; unit conversion and arbitrary semantic units
are deliberately not guessed. No source or translation is rewritten.
"""
import re,unicodedata
from collections import Counter
from app.vendor.brigand import numeric_validator as nv

UNITS={
 'meter':(r'(?:meters?|metres?|m)\b',r'(?:メートル|m(?![A-Za-z]))'),
 'centimeter':(r'(?:centimeters?|centimetres?|cm)\b',r'(?:センチメートル|センチ|cm(?![A-Za-z]))'),
 'millimeter':(r'(?:millimeters?|millimetres?|mm)\b',r'(?:ミリメートル|ミリ|mm(?![A-Za-z]))'),
 'kilogram':(r'(?:kilograms?|kg)\b',r'(?:キログラム|kg(?![A-Za-z]))'),
 'gram':(r'(?:grams?|g)\b',r'(?:グラム|g(?![A-Za-z]))'),
 'liter':(r'(?:liters?|litres?|L)\b',r'(?:リットル|L(?![A-Za-z]))'),
 'milliliter':(r'(?:milliliters?|millilitres?|mL)\b',r'(?:ミリリットル|mL(?![A-Za-z]))'),
 'watt':(r'(?:watts?|W)\b',r'(?:ワット|W(?![A-Za-z]))'),
 'volt':(r'(?:volts?|V)\b',r'(?:ボルト|V(?![A-Za-z]))')}

def errors(source,target):
    source=unicodedata.normalize('NFKC',source);target=unicodedata.normalize('NFKC',target)
    found=[]
    for name,(en,ja) in UNITS.items():
        required=Counter()
        for amount,span,_ in nv.quantities(source,'en')[0]:
            if re.match(r'[\s-]*'+en,source[span[1]:],re.I):required[amount]+=1
        actual=Counter(nv.value(m[1]) for m in re.finditer('('+nv.JP_NUMBER+r')\s*(?:'+ja+'|'+en+')',target,re.I))
        if required-actual:found.append('numeric_unit_binding_changed:'+name)
    return found
