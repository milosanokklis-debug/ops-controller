"""The priority a new job gets: the rule agents choose by, and the check every create command makes."""
LEVELS = CRITICAL, IMPORTANT, NORMAL, NICE = range(4)
RULE = ("0 critical: the hub or a lane is down, a security hole, data loss, wrong live data; "
        "1 important: an important fix, or something that blocks other work; 2 normal; 3 nice to have")


def add_option(parser):
    parser.add_argument("--priority", metavar="<0-3>", help="required. " + RULE)


def check(value, what="--priority"):
    """The priority, or refused with the rule."""
    from opsctl.jobcli import Refused
    if type(value) is not int or value not in LEVELS:
        raise Refused("%s must be 0, 1, 2 or 3. %s" % (what, RULE))
    return value


def chosen(args):
    """The --priority of a create command."""
    return check(int(args.priority) if args.priority in map(str, LEVELS) else None)
