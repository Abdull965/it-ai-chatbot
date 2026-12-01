"""Spots personal details in text that is about to be stored.

The model is told not to put personal details in a hand-over summary. Telling is not enough, so the
summary is also checked here, in code, and a summary that fails is sent back to be rewritten.

This catches the obvious forms: email addresses, phone numbers, university usernames, student numbers
and a password written out. It is deliberately narrow. IT problems are full of harmless numbers (error
codes, versions, network addresses, dates), and refusing those would lose the hand-over altogether.
It is a net with holes, not a guarantee: it cannot catch a name written in ordinary words, a phone
number without its leading 0, or a password given with no word near it saying so. So a summary that
has passed this check is "checked", never "known to be anonymous", and a command deletes tickets
outright once they pass a fixed age (see tickets/store.py; in the cluster a job runs it once a day). That is also why the summary is still treated as personal
data once stored: kept only with its ticket and deleted with it.
"""

import re
import unicodedata

# Every pattern here was loosened once and then tightened again (2026-11-24): catching more spellings
# of a personal detail also caught ordinary sentences, and a summary wrongly refused costs a student
# their hand-over to staff. "My password is not accepted" and "error 500 at login.example.com" must
# pass. tests/test_second_pass.py holds the sentences each change is checked against, both ways.

# What a password looks like written out: no spaces, at least four characters, a digit or a symbol
# among them. The words that follow "password is" in a description of a fault ("not accepted",
# "wrong", "saved") have neither. A password made only of letters is therefore missed.
_SECRET = r"(?=\S*[\d!@#$%^&*_+=?~])\S{4,}"
_PASSWORD_WORD = r"(?:pass\s?(?:word|code|wd|phrase)|pass|pwd|pw|pin)"

_PATTERNS = {
    "an email address": re.compile(
        # Written normally: something, an @, something, with no spaces.
        r"[\w.+'\"-]+@[\w-]+"
        # Written with spaces round the @. The name must then have a dot or a digit in it and the
        # rest must have a dot, or "a Teams call @ 3pm" and "my @example.ac.uk address" would count.
        r"|\b[\w+'-]*[.\d][\w.+'-]*\s*@\s*[\w-]+\s*\.\s*[\w.-]+"
    ),
    # An address written to avoid the @.
    "a spelled-out email address": re.compile(
        r"(?i)[\w.+-]+\s*[(\[]\s*at\s*[)\]]\s*[\w-]+"                                 # a.student(at)shu.ac.uk
        # "a.student at shu.ac.uk": the name must be words joined by dots, underscores or hyphens.
        # A number or a single word before "at" is how faults are described ("error 500 at ...").
        r"|\b[a-z]+(?:[._-][a-z0-9]+)+\s+at\s+[\w-]+(?:\.|\s+dot\s+)[\w-]+"
        r"|\b[\w.]+\s+at\s+\w+(?:\s+dot\s+\w+)+"                                      # a.student at shu dot ac dot uk
        r"|\be-?mail(?:\s+address)?\s+is\s+\S+\s+at\s+\S+"                            # my email is astudent at gmail.com
    ),
    # University usernames are a "b" followed by seven digits. Error codes such as C1900101 are not.
    "a username": re.compile(r"(?<!\w)[bB][\s-]?\d{7}(?!\w)"),
    # A number is only called a student number when the text says so.
    "a student number": re.compile(r"(?i)\bstudent\s*(?:number|no\.?|id|#)\s*(?:is|:|=|#|-)?\s*\d(?:\s?\d){4,9}\b"),
    "a phone number": re.compile(
        # Starting with +: nine to fourteen digits with the spaces, dashes and brackets people use.
        # Nothing else in an IT problem starts with a plus sign and runs that long.
        r"(?<![\w.])\+(?:[\s().–—-]*\d){9,14}(?!\w)"
        # Starting with 0: at least three digits together first, then six or more. The run of digits
        # at the start is what separates a phone number from a date (01-12-2026), a network card's
        # address (00-50-56-...) or a version number, which all break after one or two.
        r"|(?<![\w.])\(?0\d{2,4}\)?(?:[\s()./–—-]*\d){6,10}(?!\w)"
        # Or spelled out digit by digit with single spaces: 0 7 7 0 0 9 0 0 1 2 3.
        r"|(?<![\w.])0(?: \d){9,10}(?!\w)"
    ),
    "a password": re.compile(
        # The text says what the password is: "password is x", "pw: x", "the password I use is x".
        rf"(?i)\b{_PASSWORD_WORD}(?:\s+i\s+use)?\s*(?:'s|is|was|:|=|-)\s*{_SECRET}"
        # Or the word is followed directly by something mixing letters and digits: "password Summer2026".
        r"|\b(?:pass(?:word|code|wd)|pw)\s+(?=\S*\d)(?=\S*[a-z])\S{6,}"
    ),
}


def personal_detail_in(text: str) -> str | None:
    """Name the kind of personal detail found in the text, or None if it looks clean."""
    # Look-alike characters (a full-width @, for one) are folded to their plain forms first, and
    # characters that show nothing (zero-width spaces, soft hyphens) are taken out: one of those in the
    # middle of an address hides it from the patterns below while leaving it readable to a person.
    text = unicodedata.normalize("NFKC", text)
    text = "".join(character for character in text if unicodedata.category(character) != "Cf")
    for kind, pattern in _PATTERNS.items():
        if pattern.search(text):
            return kind
    return None
