"""Questions only the owner decides (owner decision 4). The listener checks a Builder's question against these
before any model sees it; a match goes to the owner as a HELPMEE. BigBossSteven's prompt holds the same rules, so
a question these patterns miss is still escalated by Steven. Matching errs on the side of asking the owner."""
import re

W = r"(?:\w+[\s'-]+){0,3}"  # up to three words between a verb and its object
NEW_REPO = r"^\s*NEW REPO\b"

RULES = (
    ("creating a GitHub repo", NEW_REPO),
    ("spending money", r"\b(pay(s|ing|ment|ments)?|paid|purchas(e|es|ed|ing)|buy(s|ing)?|bought|billing|invoices?"
                       r"|credit cards?|subscri(be|bes|bed|bing|ption|ptions)|pricing plans?|spend(s|ing)?|spent"
                       r"|upgrad(e|es|ed|ing) to " + W + r"(pro|paid|premium|team|plan|tier))\b"
                       r"|\$\s?\d|\d\s?(usd|eur|dollars?)\b"),
    ("publishing or messaging anyone", r"\b(publish(es|ed|ing)?|tweet(s|ed|ing)?|announc(e|es|ed|ing)|press release"
                                       r"|make " + W + r"public|(send|sends|sending|sent|post|posting) " + W
                                       + r"(emails?|messages?|sms|newsletters?|announcements?)"
                                       r"|(email|emailing|message|messaging|contact|contacting|dm) " + W
                                       + r"(users?|customers?|team|someone|people|clients?))\b"),
    ("secrets or accounts", r"\b(secrets?(\.env)?|api[ _-]?keys?|passwords?|credentials?|private keys?|tokens?"
                            r"|(delet|remov|clos|creat|shar)(e|es|ed|ing) " + W + r"accounts?)\b"),
    ("deleting data", r"\b(delet(e|es|ed|ing)|drop(s|ped|ping)?|wip(e|es|ed|ing)|eras(e|es|ed|ing)|purg(e|es|ed|ing)"
                      r"|truncat(e|es|ed|ing))\b.{0,40}\b(data|database|db|tables?|records|buckets?|backups?"
                      r"|production|prod|users?)\b"),
    ("changing what the job is for", r"\b(chang(e|es|ed|ing)|drop(s|ped|ping)?|abandon(s|ed|ing)?|re-?scop(e|es|ed|ing)"
                                     r"|redefin(e|es|ed|ing)) " + W + r"(goal|scope|purpose)\b"
                                     r"|\binstead of (building|doing) (it|this|the job)\b"),
)
_COMPILED = tuple((why, re.compile(rx, re.I)) for why, rx in RULES)


def needs_owner(text):
    """The rule a question falls under, or None."""
    for why, rx in _COMPILED:
        if rx.search(text or ""):
            return why
    return None
