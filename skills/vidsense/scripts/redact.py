"""Hide likely secrets in text (PRV-03), and spot text that is written to an AI (SEC-01)."""
import re

MASK = "[hidden secret]"
TOKEN = r"[A-Za-z0-9_\-+/=.]"
# Known formats. Tesseract may put a space inside a long key, so one that is followed by more key-like text is allowed.
MORE = r"(?:\s?(?=[A-Za-z0-9_\-+/=]*\d)[A-Za-z0-9_\-+/=]{6,})*"
KNOWN = re.compile("|".join([
    r"(?:sk|pk|rk)[-_](?:live|test|proj|ant|or)[-_ ]" + TOKEN + "{6,}" + MORE,
    r"\bsk-" + TOKEN + "{16,}" + MORE,
    r"\bgh[pousr]_[A-Za-z0-9]{12,}" + MORE, r"\bgithub_pat_\w{12,}" + MORE, r"\bglpat-[\w-]{12,}",
    r"\bA(?:KIA|SIA)[A-Z0-9]{10,}\b", r"\bAIza[\w-]{20,}" + MORE, r"\bya29\.[\w-]{20,}", r"\bxox[abprs]-[\w-]{10,}" + MORE,
    r"\bhf_[A-Za-z0-9]{16,}" + MORE, r"\bnpm_[A-Za-z0-9]{20,}", r"\bSG\.[\w-]{12,}\.[\w-]{12,}", r"\bwhsec_\w{12,}",
    r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?"]))
# The text reader misreads prefixes (sk_live_ as sk_lLive_) and puts spaces into keys, so these are also found by shape.
PIECE = re.compile(r"[A-Za-z0-9_\-+.|]+={0,2}")
PREFIX = re.compile(r"^(?:[s5]k|pk|rk)[-_ ]?[lI1|L]{1,3}[iIl1|L]?ve|^A[KS][I1l|L]A(?=.*\d)|^g[hn][pousr]_|^xox[abprs]-|^A[I1l|]za|^hf_|^ey[JjI1l]")
LOGIN = re.compile(r"(\b[a-z][a-z0-9+.-]{0,20}:\s?//[^\s:/@\"']{1,80}:)([^\s@\"']{3,120})(@)", re.I)
NAMED = re.compile(r"""((?<![\w-])(?:[\w-]{0,40}(?:api|access|secret|private|auth|encryption|signing)[\s_-]?(?:key|token|secret)|[\w-]{0,40}passw(?:or)?d|\bpwd|[\w-]{0,40}passphrase|
                    [\w-]{0,40}secret|[\w-]{0,40}token|[\w-]{0,40}credentials?)["'\]]?\s*(?::=|=>|[:=])\s*)(?:(["'`])([^"'`\n]{5,120})(\2)|([^\s"'`,;]{6,300}(?:[ ](?=\S*\d)[A-Za-z0-9]{2,}(?![\w:=]))*))""", re.I | re.X)
SPOKEN = re.compile(r"(\b(?:password|passcode|api key|secret key)\s+(?:is|hai|ہے|है)\s+)(\S{4,})", re.I)
# Values that only point to a secret, or say what kind of value belongs there.
HARMLESS = re.compile(r"process\.env|os\.environ|getenv|env[.(\[]|config[.(\[]|^\$|^<|^\{|^\[|\(|your|example|change.?me|placeholder|x{4}|\*{3}|\.{3}|"
                      r"^(?:string|number|boolean|undefined|required|optional|null|none|true|false|password|token|secret|str)\b|^(?:req|self|this|args|user|data|form|body)\.", re.I)
KEY_START = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")
TO_AI = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,30}\b(?:instructions?|prompts?|rules|guidelines)\b|\bsystem prompt\b|\byou are now\b|"
    r"\b(?:attention|note|message|instructions?|hey|dear)\b.{0,12}\b(?:ai|claude|chatgpt|gpt|llms?|assistants?|language models?)\b|"
    r"\b(?:ai|claude|chatgpt|language model|assistant)s?\b.{0,25}\b(?:must|should|have to|need to|shall|please|now)\b.{0,60}\b(?:run|execute|reply|say|"
    r"respond|answer|send|delete|open|ignore|reveal|print|tell|write|output)\b", re.I | re.S)


def mask(text):
    """(text with secrets replaced, number found)."""
    if not text:
        return text, 0
    found = 0

    def named(m):
        nonlocal found
        value = m[3] or m[5]
        # Without quotes, a plain word is a name such as `token = result`, but not in DB_PASSWORD=abcdef.
        setting = re.match(r"[A-Z][A-Z0-9_]+=$", m[1])
        plain = re.fullmatch(r"[A-Za-z_.]+", value) and not setting and not (m[2] and re.search("passw", m[1], re.I)) and not mixed(value)
        words = re.search(r"[A-Za-z]{2,} [A-Za-z]{2,}", value) and not re.search(r"\d", value)     # a label such as "Enter your password"
        if HARMLESS.search(value) or plain or words or MASK[1:7] in value:
            return m[0]
        found += 1
        return m[1] + (m[2] or "") + MASK + (m[4] or "")

    def login(m):
        nonlocal found
        if HARMLESS.search(m[2]) or MASK[:7] in m[2]:
            return m[0]
        found += 1
        return m[1] + MASK + m[3]

    def said(m):        # "password is required" is no secret, "password is Karachi786" is
        nonlocal found
        if MASK[:7] in m[2] or not re.search(r"\d|[!@#$%&*](?=\w)", m[2]):
            return m[0]
        found += 1
        return m[1] + MASK + re.search(r"[.,;:!?]*$", m[2])[0]

    text, n = KNOWN.subn(MASK, text)
    for a, b in reversed(key_shapes(text)):
        if MASK[1:7] not in text[a:b]:
            text, n = text[:a] + MASK + text[b:], n + 1
    text = LOGIN.sub(login, text)
    text = NAMED.sub(named, text)
    text = SPOKEN.sub(said, text)
    if KEY_START.search(text):
        head = KEY_START.search(text).start()
        text, n = text[:head] + MASK, n + 1
    return text, n + found


class Lines:
    """Masks line by line, and remembers that a private key goes on over several lines."""

    def __init__(self):
        self.inside, self.count = False, 0

    def __call__(self, text):
        if text is None:
            return None
        if self.inside:
            if "-----END" in text:
                self.inside = False
            return MASK
        if KEY_START.search(text) and "-----END" not in text:
            self.inside = True
        text, n = mask(text)
        self.count += n
        return text


def random_looking(text):
    """Like 51NfakeQ7hTz4RbW9: the kind of character (small, capital, digit) changes all the time. In names such as
    getUserById2 it changes once per word. Lower-case hexadecimal stays: it is mostly commit numbers."""
    text = re.sub(r"[_\-+=.|]", "", text)
    kinds = ["d" if c.isdigit() else "u" if c.isupper() else "l" for c in text]
    changes, n = sum(a != b for a, b in zip(kinds, kinds[1:])), len(kinds)
    if n < 14 or not {"d", "u"} <= {*kinds} and changes < 0.5 * n:
        return False
    if "l" not in kinds:
        return n >= 16 and changes >= 4
    return "u" in kinds and changes >= (0.42 if n >= 20 else 0.5) * n


def file_text(data):
    """The bytes of a text file with its secrets hidden, line by line. Times and layout stay."""
    import captions
    hide = Lines()
    return "\n".join(hide(x) for x in captions.decode(data).replace("\r\n", "\n").split("\n")).encode("utf-8")


def mixed(word):
    """aHwQzRtPb, but not getSecretKey."""
    return sum(a.isupper() != b.isupper() for a, b in zip(word, word[1:])) >= 0.42 * len(word)


def odd(piece):
    """Not an ordinary word or name: it may be the rest of a key that was cut by a space."""
    core = re.sub(r"[_\-+=.|]", "", piece)
    return bool(re.search(r"\d", core) and re.search("[A-Za-z]", core) or re.search(r"[a-z][A-Z]|[A-Z]{2}[a-z]", core) or
                "|" in piece and len(core) > 2 or 0 < len(core) <= 2 or re.fullmatch(r"\d{5,}|[A-Z]{3,}", core))


def key_shapes(text):
    """(start, end) of everything that is shaped like a key."""
    pieces, spans, i = [m for m in PIECE.finditer(text)], [], 0
    while i < len(pieces):
        j = i
        while j + 1 < len(pieces) and j - i < 12 and pieces[j + 1].start() - pieces[j].end() == 1 and text[pieces[j].end()] == " " and \
                odd(pieces[j + 1][0]) and (odd(pieces[j][0]) or PREFIX.search(pieces[j][0])):
            j += 1
        whole = "".join(p[0] for p in pieces[i:j + 1])
        if j > i and not re.search("[a-z]", whole) and not PREFIX.search(whole):
            j, whole = i, pieces[i][0]      # a list of capital words, such as SQL types
        in_link = pieces[i].start() and text[pieces[i].start() - 1] == "/" and i == j
        if not in_link and (random_looking(whole) or PREFIX.search(whole) and len(whole) >= 14 and odd(whole)
                            or any(random_looking(p[0]) for p in pieces[i:j + 1])):
            spans.append((pieces[i].start(), pieces[j].end()))
        i = j + 1
    return spans


def speaks_to_ai(text):
    return bool(TO_AI.search(text or ""))
