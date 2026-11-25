"""Questions only the owner decides (owner decision 4). The listener checks a Builder's question against these
before any model sees it; a match goes to the owner as a HELPMEE. BigBossSteven's prompt holds the same rules, so
a question these patterns miss is still escalated by Steven. Matching errs on the side of asking the owner."""
import re

RULES = (
    ("spending money", r"\b(pay|paid|payments?|purchases?|buy(ing)?|billing|invoices?|credit card|subscri(be|ption)s?"
                       r"|pricing plan|paid (plan|tier|api|version)|upgrade to (the )?(pro|paid|premium|team)|spend)\b"
                       r"|\$\s?\d|\d\s?(usd|eur|dollars?)\b"),
    ("publishing or messaging anyone", r"\b(publish(ing)?|tweet|announce|press release|make (the )?repo public"
                                       r"|(send|post) (an? )?(email|message|sms|newsletter|announcement)"
                                       r"|email (the |a |our )?(users?|customers?|team|someone|people)"
                                       r"|message (the |a )?(users?|customers?|someone|people)|post (it )?(to|on) "
                                       r"(twitter|x|reddit|slack|discord|linkedin|social))\b"),
    ("secrets or accounts", r"\b(secrets?(\.env)?|api[ _-]?keys?|passwords?|credentials?|private keys?"
                            r"|(delete|remove|close|create|share) (an? |the |my |user |their )?accounts?)\b"),
    ("deleting data", r"\b(delete|drop|wipe|erase|purge|truncate)\b.{0,40}\b(data|database|db|tables?|records"
                      r"|bucket|backups?|production|prod|users?)\b"),
    ("changing what the job is for", r"\b(change|drop|abandon|re-?scope|redefine) (the )?(goal|scope|purpose)\b"
                                     r"|\binstead of (building|doing) (it|this|the job)\b"),
)
_COMPILED = tuple((why, re.compile(rx, re.I)) for why, rx in RULES)


def needs_owner(text):
    """The rule a question falls under, or None."""
    for why, rx in _COMPILED:
        if rx.search(text or ""):
            return why
    return None
