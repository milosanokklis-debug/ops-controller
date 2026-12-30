"""Questions only the owner decides (owner decision 4). The listener checks a Builder's question against these
before any model sees it; a match goes to the owner as a HELPMEE. BigBossSteven's prompt holds the same rules, so
a question these patterns miss is still escalated by Steven. Matching errs on the side of asking the owner."""
import re

W = r"(?:\w+[\s'-]+){0,3}"  # up to three words between a verb and its object
NEW_REPO = r"^\s*NEW REPO\b"
GAP = r"[,:]?\s+(?:(?:e\.g\.|i\.e\.|\S*[^\s.?!;])\s+){0,5}?\S*?"
NEED = (r"(?:\b(?:i|we)(?:['’]\w+)?\s+(?:\w+\s+){0,3}?(?:need|require|want)(?:s|ed)?\b|\bneed(?:s|ed)? you to\b"
        r"|(?:^|[.?!;]\s+)need(?:ed)?\b)")
SECRET = (r"(?:\bsecrets?(?:\.env)?|\bapi[ _-]?keys?|\bpasswords?|\bcredentials?|\bprivate[ _-]?keys?"
          r"|(?<!design[ -])\btokens?)\b")
ACCOUNT = r"\baccounts?\b"
MONEY = (r"(?:\b(?:billing|invoices?|credit cards?|payments?|subscriptions?|pricing plans?)\b"
         r"|\$\s?\d|\d\s?(?:usd|eur|dollars?)\b)")
CHANGE = (r"creat(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|clos(?:e|es|ed|ing)"
          r"|shar(?:e|es|ed|ing)|open(?:s|ed|ing)?")
SECRET_ACT = (r"\b(?:" + CHANGE + r"|giv(?:e|es|en|ing)|gave|get(?:s|ting)?|got|fetch(?:es|ed|ing)?|provid(?:e"
              r"|es|ed|ing)"
              r"|send(?:s|ing)?|sent|past(?:e|es|ed|ing)|enter(?:s|ed|ing)?|typ(?:e|es|ed|ing)"
              r"|read(?:s|ing)?|print(?:s|ed|ing)?|cat|cop(?:y|ies|ied|ying)|us(?:e|es|ed|ing)"
              r"|set(?:s|ting)?|add(?:s|ed|ing)?|stor(?:e|es|ed|ing)|put(?:s|ting)?"
              r"|mak(?:e|es|ing)|made|generat(?:e|es|ed|ing)|issu(?:e|es|ed|ing)|rotat(?:e|es|ed|ing)"
              r"|renew(?:s|ed|ing)?|reset(?:s|ting)?|revok(?:e|es|ed|ing)|chang(?:e|es|ed|ing)"
              r"|regenerat(?:e|es|ed|ing)|updat(?:e|es|ed|ing)|refresh(?:es|ed|ing)?|invalidat(?:e|es|ed|ing)"
              r"|drop(?:s|ped|ping)?|suppl(?:y|ies|ied|ying)"
              r"|retriev(?:e|es|ed|ing)|extract(?:s|ed|ing)?|view(?:s|ed|ing)?"
              r"|look(?:s|ed|ing)? at|replac(?:e|es|ed|ing)|upload(?:s|ed|ing)?"
              r"|download(?:s|ed|ing)?|export(?:s|ed|ing)?|show(?:s|ing)?|see|log(?:s|ged|ging)?[ -]?in"
              r"|access(?:es|ed|ing)?(?!\s+service\b)|(?:can|could|may) (?:i|we) have)\b")
ACCOUNT_ACT = (r"\b(?:" + CHANGE + r"|register(?:s|ed|ing)?|sign(?:s|ed|ing)?[ -]up)\b")
MONEY_ACT = (r"\b(?:add(?:s|ed|ing)?|enter(?:s|ed|ing)?|us(?:e|es|ed|ing)|start(?:s|ed|ing)?|tak(?:e|es|ing)|took"
             r"|set(?:s|ting)? up|sign(?:s|ed|ing)? up for|approv(?:e|es|ed|ing)|get(?:s|ting)?|got"
             r"|mak(?:e|es|ing)|made|switch(?:es|ed|ing)? to"
             r"|cho(?:ose|oses|osing|se|sen)|charg(?:e|es|ed|ing)|put(?:s|ting)?|enabl(?:e"
             r"|es|ed|ing)"
             r"|upgrad(?:e|es|ed|ing)|subscri(?:be|bes|bed|bing)|extend(?:s|ed|ing)?|go(?:es|ing)? with"
             r"|activat(?:e|es|ed|ing)|renew(?:s|ed|ing)?|cancel(?:s|led|ling)?|order(?:s|ed|ing)?|cost(?:s|ing)?)\b")


SECRET_DONE = (r"given|got|gotten|fetched|provided|sent|shared|pasted|entered|typed|read|opened|printed|copied|used"
               r"|set|added|stored|put|created|made|generated|issued|rotated|renewed|reset|revoked|changed|regenerated"
               r"|updated|refreshed|invalidated|dropped|supplied|looked at|replaced|uploaded|downloaded|exported|shown"
               r"|retrieved|extracted|viewed"
               r"|seen|logged in|accessed|deleted|removed|closed|told|written|committed|loaded|sourced|grabbed")
ACCOUNT_DONE = r"created|deleted|removed|closed|shared|opened|registered|signed up"
MONEY_DONE = (r"added|entered|used|started|taken|set up|signed up for|approved|gotten|made|chosen|charged|put"
              r"|upgraded|extended|enabled|activated|renewed|cancell?ed|ordered|switched")
SECRET_NEAR = (r"\b(?:tell(?:s|ing)? me|writ(?:e|es|ing)|commit(?:s|ting)?|load(?:s|ing)?|sourc(?:e|es|ing)"
               r"|grab(?:s|bing)?)\s+(?:(?:the|a|an|my|our|this|that)\s+)?")


def _request(act, thing, done):
    return (r"(?:" + act + r"|" + NEED + r")" + GAP + thing
            + r"|" + thing + r"(?:[^.?!;]|\.(?!\s)){0,40}?\b(?:be|been|get|gets) (?:\w+ )?(?:" + done + r")\b"
            + r"|" + thing + r"[\s\S]{0,60}?(?:" + act
            + r"|\b(?:rotate|regenerate|renew|update|replace|create|add|paste|give"
            + r"|provide|supply|send|share|read|reset|revoke)) (?:it|one|them)\b"
            + r"|" + thing + r"[^.?!;]{0,40}\bfrom (?:you|the owner)\b"
            + r"|\bwhat(?:['’]s| is) (?:the |our |my )?(?:\w+ )?" + thing + r"\s*\?"
            + r"|" + thing + r"\s+(?:(?:is|are) (?:needed|required)\b|needs? (?:to be \w+|\w+ing)\b)")


RULES = (
    ("creating a GitHub repo", NEW_REPO),
    ("spending money", r"\b(pay(s|ing)?|paid|purchas(e|es|ed|ing)|buy(s|ing)?|bought|spend(s|ing)?|spent"
                       r"|subscri(be|bes|bed|bing) (to )?" + W + r"(pro|paid|premium|team|plan|tier)"
                       r"|subscri(be|bes|bed|bing) (us )?to (?!((?!(to|for|and|with)\b)[\w.'`-]+\s+){0,3}"
                       r"(events?|topics?|channels?|queues?|streams?|webhooks?)\b)[\"'@]?\w+"
                       r"|upgrad(e|es|ed|ing) to " + W + r"(pro|paid|premium|team|plan|tier))\b"
                       r"|\bis\b[^.?!;]{0,30}?" + MONEY + r"[^.?!;]{0,30}?\b(ok(ay)?|approved)\b"
                       r"|" + _request(MONEY_ACT, MONEY, MONEY_DONE)),
    ("publishing or messaging anyone", r"\b(publish(ing)?|tweet(ing)?|announc(e|ing)"
                                       r"|(i|we)('\w+)? (\w+ ){0,3}(published|tweeted|announced)"
                                       r"|(have|having) (it|this|them) (published|tweeted|announced)"
                                       r"|(can|could|may|must|shall|should|will)\b[^.?!;]{0,60}?"
                                       r"\bbe (\w+ )?(published|tweeted|announced)"
                                       r"|get(s|ting)?\b[^.?!;]{0,40}?\b(published|tweeted|announced)"
                                       r"|(writ(e|es|ing)|send(s|ing)?|post(s|ing)?|issu(e|es|ing)|put(s"
                                       r"|ting)? out) " + W
                                       + r"press release"
                                       r"|make " + W + r"public|(send|sends|sending|sent|post|posting) " + W
                                       + r"(emails?|messages?|sms|newsletters?|announcements?)"
                                       r"|(email|emailing|message|messaging|contact|contacting|dm) " + W
                                       + r"(users?|customers?|team|someone|people|clients?))\b"),
    ("secrets or accounts", _request(SECRET_ACT, SECRET, SECRET_DONE) + r"|" + SECRET_NEAR + SECRET
                            + r"|" + _request(ACCOUNT_ACT, ACCOUNT, ACCOUNT_DONE)),
    ("deleting data", r"\b(delet(e|es|ed|ing)|drop(s|ped|ping)?|wip(e|es|ed|ing)|eras(e|es|ed|ing)|purg(e|es|ed|ing)"
                      r"|truncat(e|es|ed|ing))\b.{0,40}\b(data|database|db|tables?|records|buckets?|backups?"
                      r"|production|prod|users?)\b"),
    ("changing what the job is for", r"\b(chang(e|es|ed|ing)|drop(s|ped|ping)?|abandon(s|ed|ing)?|re-?scop(e|es|ed|ing)"
                                     r"|redefin(e|es|ed|ing)) " + W + r"(goal|scope|purpose)\b"
                                     r"|\binstead of (building|doing) (it|this|the job)\b"),
)
_COMPILED = tuple((why, re.compile(rx, re.I)) for why, rx in RULES)


_LOGIN = re.compile(r"\b(?:log(?:ged|ging)?|sign(?:ed|ing|s)?)(?: (?:back|him|her|them|you|us|me|yourself|himself))?[ -]?in(?:to)?\b"
                    r"(?![ -](?:tests?|buttons?|forms?|routes?|handlers?|components?|endpoints?|bugs?)\b)"
                    r"|\b(?:2fa|mfa|two-factor|passkey|captcha|oauth|passcode|one-time (?:code|password)|(?:verification|device) code"
                    r"|session (?:has |is )?(?:expired|ended)|expired session|re-?auth\w*|authenticate|authori[sz]e)\b", re.I)


def needs_login(text):
    """Somebody may have to sign in somewhere: any word of a login, except for a part of an app that is being built. Rather one item
    too many for the owner than a login the PM settles. For what an agent handed the PM as the owner's; a Builder's question may be
    about the login of the app it builds, so this is no RULE."""
    return "a login" if _LOGIN.search(text or "") else None


def matching(text):
    """Every rule a text falls under, in the order of RULES."""
    return [why for why, rx in _COMPILED if rx.search(text or "")]


def needs_owner(text):
    """The first rule a question falls under, or None."""
    return next(iter(matching(text)), None)
