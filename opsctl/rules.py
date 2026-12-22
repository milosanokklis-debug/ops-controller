"""Questions only the owner decides (owner decision 4). The listener checks a Builder's question against these
before any model sees it; a match goes to the owner as a HELPMEE. BigBossSteven's prompt holds the same rules, so
a question these patterns miss is still escalated by Steven. Matching errs on the side of asking the owner."""
import re

W = r"(?:\w+[\s'-]+){0,3}"  # up to three words between a verb and its object
# from an act to its object: up to five words, never across the end of a sentence, then a path or quote
GAP = r"\s+(?:\S*[^\s.?!;]\s+){0,5}?\S*?"
NEED = r"(?:\b(?:i|we)(?:'\w+)?\s+(?:\w+\s+){0,3}?(?:need|require|want)(?:s|ed)?\b|\bneed(?:s|ed)? you to\b)"
SECRET = (r"(?:\bsecrets?(?:\.env)?|\bapi[ _-]?keys?|\bpasswords?|\bcredentials?|\bprivate[ _-]?keys?"
          r"|(?<!design[ -])\btokens?)\b")
ACCOUNT = r"\baccounts?\b"
MONEY = (r"(?:\b(?:billing|invoices?|credit cards?|payments?|subscriptions?|pricing plans?)\b"
         r"|\$\s?\d|\d\s?(?:usd|eur|dollars?)\b)")
SECRET_ACT = (r"\b(?:giv(?:e|es|en|ing)|gave|get(?:s|ting)?|got|fetch(?:es|ed|ing)?|provid(?:e|es|ed|ing)"
              r"|send(?:s|ing)?|sent|shar(?:e|es|ed|ing)|past(?:e|es|ed|ing)|enter(?:s|ed|ing)?|typ(?:e|es|ed|ing)"
              r"|read(?:s|ing)?|open(?:s|ed|ing)?|print(?:s|ed|ing)?|cat|cop(?:y|ies|ied|ying)|us(?:e|es|ed|ing)"
              r"|set(?:s|ting)?|add(?:s|ed|ing)?|stor(?:e|es|ed|ing)|put(?:s|ting)?|creat(?:e|es|ed|ing)"
              r"|mak(?:e|es|ing)|made|generat(?:e|es|ed|ing)|issu(?:e|es|ed|ing)|rotat(?:e|es|ed|ing)"
              r"|renew(?:s|ed|ing)?|reset(?:s|ting)?|revok(?:e|es|ed|ing)|chang(?:e|es|ed|ing)"
              r"|delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|clos(?:e|es|ed|ing))\b")
ACCOUNT_ACT = (r"\b(?:creat(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|clos(?:e|es|ed|ing)"
               r"|shar(?:e|es|ed|ing)|open(?:s|ed|ing)?|register(?:s|ed|ing)?|sign(?:s|ed|ing)?[ -]up)\b")
MONEY_ACT = (r"\b(?:add(?:s|ed|ing)?|enter(?:s|ed|ing)?|us(?:e|es|ed|ing)|start(?:s|ed|ing)?|tak(?:e|es|ing)|took"
             r"|set(?:s|ting)? up|sign(?:s|ed|ing)? up for|approv(?:e|es|ed|ing)|get(?:s|ting)?|got"
             r"|cho(?:ose|oses|osing|se|sen)|charg(?:e|es|ed|ing)|put(?:s|ting)?)\b")


def _request(act, thing):
    """A request for `thing`, not a mention: an act before it, or after it (rotate it, is needed, needs rotating)."""
    return (r"(?:" + act + r"|" + NEED + r")" + GAP + thing
            + r"|" + thing + r".{0,60}?\b(?:rotate|create|paste|give|send|share|read|reset|revoke) (?:it|one|them)\b"
            + r"|" + thing + r"\s+(?:(?:is|are) (?:needed|required)\b|needs? (?:to be \w+|\w+ing)\b)")


RULES = (
    ("spending money", r"\b(pay(s|ing)?|paid|purchas(e|es|ed|ing)|buy(s|ing)?|bought|spend(s|ing)?|spent"
                       r"|subscri(be|bes|bed|bing) (to )?" + W + r"(pro|paid|premium|team|plan|tier)"
                       r"|upgrad(e|es|ed|ing) to " + W + r"(pro|paid|premium|team|plan|tier))\b"
                       r"|" + _request(MONEY_ACT, MONEY)),
    ("publishing or messaging anyone", r"\b(publish(ing)?|tweet(ing)?|announc(e|ing)"
                                       r"|(i|we)('\w+)? (\w+ ){0,3}(published|tweeted|announced)"
                                       r"|(can|could|may|must|shall|should|will)\b[^.?!;]{0,60}?"
                                       r"\bbe (published|tweeted|announced)"
                                       r"|(writ(e|es|ing)|send(s|ing)?|post(s|ing)?|issu(e|es|ing)) " + W
                                       + r"press release"
                                       r"|make " + W + r"public|(send|sends|sending|sent|post|posting) " + W
                                       + r"(emails?|messages?|sms|newsletters?|announcements?)"
                                       r"|(email|emailing|message|messaging|contact|contacting|dm) " + W
                                       + r"(users?|customers?|team|someone|people|clients?))\b"),
    ("secrets or accounts", _request(SECRET_ACT, SECRET) + r"|" + _request(ACCOUNT_ACT, ACCOUNT)),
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
