"""The art-direction question: the owner sees one image per option and only the owner picks (hub contract v3.96, which
also refuses a device's answer). The website reads the text that question() writes."""
from opsctl import attachments
from opsctl.proof import Refused

LETTERS = "ABCDE"
MAX_QUESTION, MAX_NOTE = 300, 200  # with 5 image lines the text fits the hub's 2000-character flag reason
HELPMEE_PREFIX = "HELPMEE (art direction images)"
OWNER_ONLY = ("ART DIRECTION (", "HELPMEE (art direction")


def reserved(text):
    """Whether text is an art-direction question, or the HELPMEE of one whose images failed."""
    return str(text or "").startswith(OWNER_ONLY)


def prefix(n):
    return "ART DIRECTION (round %d): " % n


def one_line(what, text, limit):
    """text without outer spaces, or Refused when it is empty, too long or has a line break or control character."""
    text = (text or "").strip()
    if not text or len(text) > limit or not text.isprintable():
        raise Refused("%s must be one line of 1 to %d characters" % (what, limit))
    return text


def read_options(options, env):
    """[(note, image name, image bytes)] of the --option LETTER IMAGE NOTE triples, or Refused."""
    if not 2 <= len(options) <= len(LETTERS):
        raise Refused("give 2 to 5 options, each as --option LETTER IMAGE NOTE; got %d" % len(options))
    if "".join(letter for letter, _, _ in options) != LETTERS[:len(options)]:
        raise Refused("the option letters must be %s, in order" % ", ".join(LETTERS[:len(options)]))
    read = []
    for letter, path, note in options:
        note = one_line("option %s: the note" % letter, note, MAX_NOTE)
        try:
            (name, data), = attachments.read_images([path], env)
        except attachments.AttachError as e:
            raise Refused("option %s: %s" % (letter, e))
        if any(data == other for _, _, other in read):
            raise Refused("option %s: %s is the same image as an earlier option's" % (letter, name))
        read.append((note, name, data))
    return read


def question(n, text, notes, ids):
    return "\n".join([prefix(n) + text] + ["%s: %s" % pair for pair in zip(LETTERS, notes)]
                     + ["[image:%s]" % i for i in ids])


def helpmee(reason):
    return '%s: %s. Answer "done" when it is fixed.' % (HELPMEE_PREFIX, " ".join(reason.split())[:1000].rstrip(" ."))


def open_question(questions, start):
    """An unanswered owner question whose text starts with start."""
    return any(q.get("answer") is None and q.get("audience") == "owner" and str(q.get("text") or "").startswith(start)
               for q in questions or [])
