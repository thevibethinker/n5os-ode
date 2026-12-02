"""Public generic detectors shared with the export gate."""
import re
import fnmatch

# Domains that are reserved for documentation or are public no-reply services.
ALLOWED_EMAIL_DOMAINS = (
    "example.com", "example.org", "example.net", "example.edu",
    "users.noreply.github.com", "noreply.github.com",
)
ALLOWED_EMAIL_ADDRESSES = (
    "git@github.com", "noreply@github.com", "noreply@anthropic.com",
    "actions@github.com",
)
ALLOWED_EMAIL_TLDS = (".example", ".test", ".invalid", ".localhost")
# Domains that only ever stand for "put your own here". A placeholder local part
# ("me@", "user@") is NOT enough: the domain has to be a placeholder too.
PLACEHOLDER_EMAIL_DOMAIN = re.compile(r"@(your[-_a-z]*|my[-_]?domain)\.[a-z]{2,}$", re.IGNORECASE)
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9][A-Za-z0-9-]{0,62}(?:\.[A-Za-z0-9-]{1,63}){0,6}\.[A-Za-z]{2,24})")
# Endings that are file types and not top-level domains ("pkg@1.2.json" is not an address).
NOT_A_TLD = (".json", ".yaml", ".yml", ".txt", ".png", ".html", ".git")

PHONE_RE = re.compile(
    # North American shapes with separators, e.g. (212) 555-0100, 212-555-0100, +1 212 555 0100
    r"(?<![\w.+-])(?:\+?1[\s.-])?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w-])"
    # International: +CC then two to five groups of digits, or one unbroken run
    r"|(?<![\w.])\+\d{1,3}(?:[\s.-]?\d{2,6}){2,5}(?!\d)"
    r"|(?<![\w.])\+\d{10,15}(?!\d)"
)
# 555-01xx numbers are reserved for fiction, in North American numbers only.
FICTIONAL_PHONE = re.compile(r"^(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?555[\s.-]?01\d\d$")

SECRET_KEY_WORD = (r"(?:api[_-]?key|apikey|secret|token(?!s\b|s?[_-]?(?:count|limit|budget|usage|type|estimate|window|length|size)|iz)"
                   r"|passwd|password|pwd|credential|authorization|auth[_-]?key|access[_-]?key|private[_-]?key)")
SECRET_RES = [
    ("secret:provider_key", re.compile(
        r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{20,}|zo_sk_[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}"
        r"|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}"
        r"|xox[abprs]-[A-Za-z0-9-]{10,}|fc-[a-f0-9]{24,}|whsec_[A-Za-z0-9]{16,}"
        r"|[rs]k_(?:live|test)_[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_-]{16,}"
        r"|npm_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|\d{8,10}:AA[A-Za-z0-9_-]{30,})")),
    ("secret:private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("secret:jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{6,}")),
    ("secret:webhook_url", re.compile(
        r"(?i)hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9/_-]{16,}"
        r"|discord(?:app)?\.com/api/webhooks/\d+/[\w-]{16,}")),
    # Authorization headers and credentials inside URLs: the value is group 1.
    ("secret:bearer", re.compile(r"(?i)\b(?:bearer|basic)\s+([A-Za-z0-9+/_\-.=~]{16,200})")),
    ("secret:url_credentials", re.compile(r"[a-z][a-z0-9+.-]{1,20}://[^\s/:@]{1,80}:([^\s/@]{6,200})@")),
    ("secret:url_token", re.compile(
        r"(?i)[?&](?:token|key|api[_-]?key|access[_-]?token|secret|sig|signature|auth)=([A-Za-z0-9+/_\-.%~]{12,400})")),
    # name = value or name: value, quoted or not, where the name says it is a secret. The
    # pattern starts at the key word (nothing unbounded before it), so long lines stay fast.
    ("secret:assigned_literal", re.compile(
        r"(?i)" + SECRET_KEY_WORD + r"[\w.-]{0,40}[\"'\]\s]{0,4}(?:[:=]|=>)\s{0,8}[bfruBFRU]{0,2}([\"']?)([^\s\"',;]{8,400})")),
]

GENERIC_LINE_RES = [
    ("id:service", re.compile(r"\bsvc_[A-Za-z0-9_-]{8,}")),
    ("id:conversation", re.compile(r"\bcon_[A-Za-z0-9]{12,}")),
    ("handle:zo", re.compile(r"(?i)(?<![\w-])[<{]?([A-Za-z0-9][A-Za-z0-9_-]{0,62})[>}]?(?:\.zo\.computer|\.zo\.space|@zo\.computer)\b")),
    ("path:user_home", re.compile(r"(?:/Users/|/home/)(?!workspace\b|user\b|username\b|you\b|runner\b|\.z\b|<|\$|\{)[A-Za-z][\w.-]*/")),
    ("path:journal_or_vault", re.compile(
        r"(?:\bZo/(?:journal|learnings|SOUL\.md)|\bPersonal/(?:Journal|Vault|Health|Finance|Legal)\b"
        r"|(?<![\w])\.?vault/[\w.-]+|\bjournals?/\d{4}-\d{2})", re.IGNORECASE)),
    ("address:street", re.compile(
        r"\b\d{1,5}\s+(?:[NSEW]\.?\s+)?(?:(?:[A-Z][a-z]+|\d{1,3}(?:st|nd|rd|th))\s+){1,3}"
        r"(?:Street|Avenue|Boulevard|Road|Lane|Drive|Place|Court|Terrace|Parkway|St|Ave|Blvd|Rd|Ln)\b")),
]
PLACEHOLDER_HANDLES = {"your", "yourhandle", "your-handle", "your_handle", "handle", "example", "user", "username",
                       "yourname", "your-name", "name", "api", "docs", "www", "support", "help", "you"}

# Paths that must never exist in a public tree, whatever they contain.
FORBIDDEN_TREE_GLOBS = [
    "**/journal/**", "**/Journal/**", "**/journals/**", "**/vault/**", "**/Vault/**", "**/.vault/**",
    "**/private/**", "**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/*.p12", "**/*.pfx",
    "**/id_rsa", "**/id_ed25519", "**/*.sqlite", "**/*.sqlite3", "**/*.db", "**/credentials.json",
    "**/token.json", "**/*.kdbx", "**/secret.txt", "**/secrets.yaml", "**/secrets.yml", "**/secrets.json",
    "**/.claude/settings.local.json", "**/SESSION_STATE.md",
    # A git directory below the root, and archives (their content cannot be scanned).
    "**/.git/**", "**/*.zip", "**/*.tar", "**/*.tgz", "**/*.gz", "**/*.bz2", "**/*.xz", "**/*.7z",
    "**/*.rar", "**/*.whl", "**/*.jar",
]


def glob_match(rel: str, pattern: str) -> bool:
    """fnmatch with a '**/' prefix that also matches the tree root."""
    if fnmatch.fnmatchcase(rel, pattern):
        return True
    if pattern.startswith("**/") and fnmatch.fnmatchcase(rel, pattern[3:]):
        return True
    return False


def matches_any(rel: str, patterns) -> str | None:
    for pat in patterns:
        if glob_match(rel, pat):
            return pat
    return None


def _email_allowed(addr: str) -> bool:
    low = addr.lower()
    if low in ALLOWED_EMAIL_ADDRESSES:
        return True
    # "name@example.com.json" is a file named after an address: judge the address inside it.
    # "pkg@1.2.json" has no domain left once the file ending is removed, so it is not one.
    while low.endswith(NOT_A_TLD):
        low = low[:low.rindex(".")]
    domain = low.rsplit("@", 1)[1]
    if "." not in domain or not re.search(r"\.[a-z]{2,}$", domain):
        return True
    if any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS):
        return True
    if domain.endswith(ALLOWED_EMAIL_TLDS):
        return True
    return bool(PLACEHOLDER_EMAIL_DOMAIN.search(low))


def _looks_like_secret_value(value: str, quoted: bool = True) -> bool:
    """False for placeholders, names and code; True for anything that could be a real credential."""
    v = value.strip("\"'")
    if len(v) < 8 or len(set(v)) < 5:
        return False                      # too short, or one repeated character ("xxxxxxxx")
    if re.search(r"(?i)your|example|placeholder|changeme|redacted|xxxx|\.\.\.", v):
        return False
    if re.search(r"[()\[\]{}<>$|\\]", v) or v.endswith((":", ".")):
        return False                      # code, a template or a type hint, not a literal value
    if re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", v):
        return False                      # an environment-variable NAME such as SOME_SERVICE_TOKEN
    if not re.search(r"\d", v):
        # Letters only: a credential if it is one long quoted run with no word separators
        # (or an all-capitals base32 run); otherwise a word, identifier or attribute path.
        if re.fullmatch(r"[A-Z2-7]{16,}", v):
            return True
        return bool(quoted and re.fullmatch(r"[A-Za-z+/=]{20,}", v))
    if not quoted and re.fullmatch(r"_*[A-Za-z]+\d{0,2}(?:[_.]+[A-Za-z]+\d{0,2})*", v):
        return False                      # unquoted code: an identifier or attribute path such as settings.key_v2
    return True


def scan_line_generic(line: str) -> list[tuple[str, str]]:
    hits = []
    for m in EMAIL_RE.finditer(line):
        if not _email_allowed(m.group(1)):
            hits.append(("email", "email address outside example domains"))
            break
    for m in PHONE_RE.finditer(line):
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) >= 10 and not FICTIONAL_PHONE.match(m.group(0)):
            hits.append(("phone", "phone-number shape"))
            break
    for name, rx in SECRET_RES:
        for m in rx.finditer(line):
            if name == "secret:assigned_literal":
                if not _looks_like_secret_value(m.group(2), quoted=bool(m.group(1))):
                    continue
            elif m.groups() and not _looks_like_secret_value(m.group(1)):
                continue
            hits.append((name, "secret-shaped string"))
            break
    for name, rx in GENERIC_LINE_RES:
        for m in rx.finditer(line):
            if name == "handle:zo" and m.group(1).lower() in PLACEHOLDER_HANDLES:
                continue
            hits.append((name, name.replace(":", " ")))
            break
    return hits
