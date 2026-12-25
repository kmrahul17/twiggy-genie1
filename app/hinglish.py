"""Conservative normalization for common Roman-Hindi food-ordering phrases.

Not a general translator. Unresolved negative ingredient/safety phrases ask a
question rather than guessing. The existing English planner remains authoritative.
"""
import re

MARKERS=r"\b(?:mujhe|chahiye|dikhao|dikhana|bina|rupaye|rupees? ke|ke andar|se kam|teekha|tikha|kam teekha|moongfali|mungfali|doodh|anda|ande|shakahari|karo|kar do|karna|nahi|nahin|mat|khana|kitna|mein|wala|wali|accha|achha|acha|aur)\b"
ALLERGEN_TERMS={
    "moongfali":"peanut","mungfali":"peanut","moongphali":"peanut",
    "doodh":"dairy","milk":"dairy","anda":"egg","ande":"egg",
    "gehun":"gluten","gehu":"gluten","wheat":"gluten","soya":"soy",
    "jhinga":"shellfish","prawn":"shellfish","prawns":"shellfish",
    "peanut":"peanut","peanuts":"peanut","dairy":"dairy","gluten":"gluten",
    "egg":"egg","eggs":"egg","soy":"soy","shellfish":"shellfish",
    "tree nut":"tree_nut","tree nuts":"tree_nut","nuts":"nuts"
}
ALLERG="(?:"+"|".join(re.escape(x) for x in sorted(ALLERGEN_TERMS,key=len,reverse=True))+")"
NUMS={"ek":"one","do":"two","teen":"three","char":"four","chaar":"four","paanch":"five","chhe":"six","saat":"seven","aath":"eight","nau":"nine","das":"ten"}

def normalize_hinglish(message):
    """Return (text, handled, unresolved). Only explicit known expressions are changed."""
    s=message.lower().strip()
    if re.search(r"[\u0900-\u097f\u0c00-\u0c7f]",s):
        return message,True,True
    if not re.search(MARKERS,s):return message,False,False
    if re.fullmatch(r"(?:haan|ha|han)[, ]+(?:order karo|order kar do|confirm karo|place order)[.! ]*",s):
        return "yes",True,False
    if re.fullmatch(r"(?:nahi|nahin|na)[.! ]*",s):
        return "no",True,False
    if re.search(r"\b(?:order|confirm)\s+mat\s+(?:karo|karna|kar do)\b",s):
        return "don't order",True,False
    if re.search(r"\b(?:cart\s+clear|clear\s+cart|order\s+cancel|cancel\s+order)\s+mat\b",s):
        return "do not clear cart" if "cart" in s else "do not cancel order",True,False
    # Quantity edits must retain remaining constraints, e.g. "do kar do, bina doodh".
    s=re.sub(r"\b(?:(?:isko|ise|quantity)\s+)?("+ "|".join(NUMS)+r"|\d+)\s+(?:kar do|kardo|karna|karo)\b",lambda m:"make it "+NUMS.get(m[1],m[1]),s)
    s=re.sub(r"\b(\d[\d,]*)\s*(?:rupaye|rupees?|rs\.?|₹)?\s*(?:ke andar|se kam|tak)\b",r"under \1",s)
    s=re.sub(r"\b(\d+)\s*(?:minute|minutes|min)\s*(?:mein|me|ke andar)\b",r"within \1 minutes",s)
    # Allergy nouns and negative phrases are replaced before general language words.
    s=re.sub(rf"\b({ALLERG})\s+se\s+allergy(?:\s+hai)?\b",lambda m:"allergic to "+ALLERGEN_TERMS[m[1]],s)
    # Unknown named allergy is preserved as a restriction for the fail-closed parser.
    s=re.sub(r"\b([a-z]+)\s+se\s+allergy(?:\s+hai)?\b",r"allergic to \1",s)
    s=re.sub(rf"\b(?:bina|without)\s+({ALLERG})\b",lambda m:"without "+ALLERGEN_TERMS[m[1]],s)
    s=re.sub(rf"\b({ALLERG})\s+(?:nahi|nahin|mat\s+(?:dalna|daalna)|mat\s+(?:dalo|daalo))(?:\s+chahiye)?\b",lambda m:"no "+ALLERGEN_TERMS[m[1]],s)
    # Translate known allergens in coordinated exclusions, while refusing an unknown
    # ingredient in a simple Hindi list ("bina moongfali aur til").
    def list_alias(m):
        return m[1]+ALLERGEN_TERMS[m[2]]
    s=re.sub(rf"(\b(?:aur|and|or)\s+)({ALLERG})\b",list_alias,s)
    for m in re.finditer(rf"\b(?:without|no)\s+(?:{ALLERG}|tree_nut)\s+aur\s+([a-z]+)",s):
        if m[1] not in ALLERGEN_TERMS and m[1]!="tree_nut":return message,True,True
    # Unrecognised exclusion or negation is never treated as positive intent.
    if re.search(r"\b(?:bina|nahi|nahin|mat)\b",s):return message,True,True
    s=re.sub(r"\b(?:kam teekha|kam tikha|zyada teekha nahi)\b","less spicy",s)
    s=re.sub(r"\b(?:teekha|tikha)\b","spicy",s)
    s=re.sub(r"\b(?:shakahari|shaakahari)\b","vegetarian",s)
    s=re.sub(r"\b(?:halka|halka sa)\b","light",s)
    # Numerical phrases before food names; don't rewrite English 'do not'.
    s=re.sub(r"\b("+ "|".join(NUMS)+r")\s+(?=(?:dosa|idli|paneer|chicken|biryani|gulab jamun|meals|paratha|plate|order)\b)",lambda m:NUMS[m[1]]+" ",s)
    for source,target in (("kuch accha","something nice"),("kuch achha","something nice"),("kuch acha","something nice"),("kuch","something"),("khana","meal"),("aur","and")):
        s=re.sub(r"\b"+source+r"\b",target,s)
    browse=bool(re.search(r"\b(?:dikhao|dikhana|batao|suggest karo)\b",s))
    s=re.sub(r"\b(?:mujhe|chahiye|dikhao|dikhana|batao|kar do|kardo|karo|hai|wala|wali)\b"," ",s)
    s=re.sub(r"\s+"," ",s).strip(" ,.")
    if browse:s="show me "+s
    return s or "something nice",True,False
