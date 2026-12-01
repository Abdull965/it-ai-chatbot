"""Where the help library is fetched from, and the terms each source may be reused under.

Only sources whose terms allow reuse are listed. Each was checked on the date given beside it, and the
licence is stored with every page and shown with any answer that uses it. Sources that were looked at
and left out, and why, are in notes/decisions.md (D-038).

Each source names its pages one by one. Nothing is followed from page to page, so the library holds
what was chosen for it and nothing a page happened to link to. (GNOME's help, the first source and no
longer loaded by default, is the exception: it is crawled within the address pattern given.)
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote, unquote

# Matches no address, for a source whose pages are all named.
_NOTHING_MORE = re.compile(r"(?!)")


def _as_fetched(address: str) -> str:
    return address


@dataclass(frozen=True)
class Source:
    key: str
    licence: str
    start_urls: tuple[str, ...]
    # Only addresses matching this are followed from a page. Anything else on the site is ignored.
    allowed: re.Pattern[str] = _NOTHING_MORE
    max_pages: int = 200
    format: Literal["html", "markdown"] = "html"
    # The address a student is given for a page, when it is not the address the page is fetched from.
    shown_as: Callable[[str], str] = _as_fetched
    # Sections left out by their heading: lists of references and links, which answer nothing.
    left_out: frozenset[str] = frozenset()
    # Headings at which a page's own content is over. That section and everything after it is dropped:
    # feedback forms, "written for", and teasers for other pages.
    ends_at: frozenset[str] = frozenset()
    # How a page is named. A fixed title, for a source that is one document. Or the browser-tab title
    # with this ending removed, for a site whose main heading is shared by a whole group of pages.
    title: str = ""
    tab_title_ending: str = ""


# The UK's National Cyber Security Centre: its guidance written for individuals and families.
# Terms checked 2026-11-29 (www.ncsc.gov.uk/section/about-this-website/terms-and-conditions): content
# is Crown copyright and may be reused under the Open Government Licence v3.0, with the source
# acknowledged. Material marked as a third party's, and images, are excluded from that. Only the
# text of these pages is loaded.
_NCSC = "https://www.ncsc.gov.uk"
NCSC = Source(
    key="ncsc",
    licence="Contains public sector information licensed under the Open Government Licence v3.0, National Cyber Security Centre, "
            "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
    start_urls=tuple(f"{_NCSC}/{path}" for path in (
        "guidance/recovering-a-hacked-account",
        "guidance/hacked-device-action-to-take",
        "guidance/data-breaches",
        "guidance/securing-your-devices",
        "guidance/setting-2-step-verification-2sv",
        "guidance/buying-selling-second-hand-devices",
        "guidance/what-is-an-antivirus-product",
        "guidance/scam-missed-parcel-sms-messages",
        "guidance/sextortion-scams-how-to-protect-yourself",
        "guidance/shopping-online-securely",
        "guidance/smart-devices-in-the-home",
        "guidance/social-media-how-to-use-it-safely",
        "guidance/online-gaming-for-families-and-individuals",
        "collection/phishing-scams",
        "collection/phishing-scams/spot-scams",
        "collection/phishing-scams/what-to-do",
        "collection/phishing-scams/report-scam-email",
        "collection/phishing-scams/report-scam-text-message",
        "collection/phishing-scams/report-scam-call",
        "collection/phishing-scams/report-scam-website",
        "collection/top-tips-for-staying-secure-online",
        "collection/top-tips-for-staying-secure-online/use-a-strong-and-separate-password-for-email",
        "collection/top-tips-for-staying-secure-online/three-random-words",
        "collection/top-tips-for-staying-secure-online/password-managers",
        "collection/top-tips-for-staying-secure-online/activate-2-step-verification-on-your-email",
        "collection/top-tips-for-staying-secure-online/install-the-latest-software-and-app-updates",
        "collection/top-tips-for-staying-secure-online/always-back-up-your-most-important-data",
    )),
    left_out=frozenset({"Pages"}),
    ends_at=frozenset({"Downloads", "Written for", "Was this article helpful?"}),
    tab_title_ending=" | National Cyber Security Centre",
)

# Microsoft's own troubleshooting articles for Windows 10 and 11, from the public repository they are
# written in. Licence checked 2026-11-29 (the repository's LICENSE and LICENSE-CODE files): Creative
# Commons Attribution 4.0 for the text, MIT for code samples. They are written for support staff, so
# they are more technical than a student needs; the assistant puts them in plainer words. A student
# is given the article's address on Microsoft's site.
#
# Chosen one by one. Left out after review on 2026-11-29: articles for Windows Vista, XP and 8, and
# ones for administrators of a company network (slow file copying, missing connection icons).
_MICROSOFT_FILES = "https://raw.githubusercontent.com/MicrosoftDocs/SupportArticles-docs/main/support/windows-client/"
_MICROSOFT_SITE = "https://learn.microsoft.com/en-us/troubleshoot/windows-client/"
MICROSOFT = Source(
    key="microsoft-windows",
    licence="CC BY 4.0 (code samples: MIT), Microsoft, https://creativecommons.org/licenses/by/4.0/",
    start_urls=tuple(f"{_MICROSOFT_FILES}{article}.md" for article in (
        "networking/wireless-network-connectivity-issues-troubleshooting",
        "networking/802-1x-authentication-issues-troubleshooting",
        "networking/tcp-ip-connectivity-issues-troubleshooting",
        "networking/troubleshoot-dns-client-resolution-issues",
        "performance/stop-code-error-troubleshooting",
        "performance/windows-based-computer-freeze-troubleshooting",
        "performance/windows-startup-issues-troubleshooting",
        "performance/windows-boot-issues-troubleshooting",
        "shell-experience/scenario-guide-black-screen-after-sign-in",
        "shell-experience/modern-inbox-store-apps-troubleshooting-guidance",
        "setup-upgrade-and-drivers/windows-10-upgrade-issues-troubleshooting",
    )),
    format="markdown",
    shown_as=lambda fetched: _MICROSOFT_SITE + fetched.removeprefix(_MICROSOFT_FILES).removesuffix(".md"),
)

# Wikipedia, for what a standard or a term means. The standards themselves (IEEE's, ISO's) are sold
# and cannot be loaded; an encyclopaedia's account of what each covers can. Terms checked 2026-11-29
# (Wikimedia Foundation Terms of Use): text is under Creative Commons Attribution-ShareAlike 4.0.
# Fetched through Wikipedia's page service, which gives the article without the site's menus.
#
# NOT in the library. On 2026-11-29 the loader asked for these 36 pages a fifth of a second apart and
# Wikipedia refused every one ("Please respect our robot policy"). Its policy asks automated readers
# to give a way to contact them and to go slowly. The loader now waits a second between pages, but it
# gives no contact details (the project sends none to outside services), so this source stays out
# until the build owner decides whether to supply one. It can be loaded by name once that is settled.
_WIKIPEDIA_SERVICE = "https://en.wikipedia.org/api/rest_v1/page/html/"
WIKIPEDIA = Source(
    key="wikipedia",
    licence="CC BY-SA 4.0, Wikipedia contributors, https://creativecommons.org/licenses/by-sa/4.0/",
    start_urls=tuple(_WIKIPEDIA_SERVICE + quote(title, safe="") for title in (
        "IEEE_802.11", "Wi-Fi", "Wi-Fi_Protected_Access", "IEEE_802.1X", "Eduroam", "Extensible_Authentication_Protocol",
        "IEEE_802.3", "Ethernet", "Dynamic_Host_Configuration_Protocol", "Domain_Name_System", "IP_address", "Virtual_private_network",
        "Multi-factor_authentication", "Passkey_(authentication)", "Password_manager", "Single_sign-on",
        "Phishing", "Malware", "Ransomware", "Social_engineering_(security)", "Antivirus_software", "Firewall_(computing)",
        "Disk_encryption", "BitLocker", "Transport_Layer_Security", "HTTPS", "Bluetooth",
        "ISO/IEC_27001", "NIST_Cybersecurity_Framework", "Cyber_Essentials", "General_Data_Protection_Regulation",
        "Blue_screen_of_death", "Solid-state_drive", "Random-access_memory", "Device_driver", "USB-C",
    )),
    shown_as=lambda fetched: "https://en.wikipedia.org/wiki/" + unquote(fetched.removeprefix(_WIKIPEDIA_SERVICE)),
    left_out=frozenset({"References", "External links", "See also", "Further reading", "Notes", "Citations", "Bibliography", "Sources", "Footnotes"}),
)

# The US National Institute of Standards and Technology's guideline on passwords and sign-in, a
# freely published standard used well beyond the US. Terms checked 2026-11-29 (www.nist.gov/oism/
# copyrights): information on NIST sites, unless marked as copyrighted, "may be distributed or copied".
NIST = Source(
    key="nist",
    licence="Public information, National Institute of Standards and Technology (US), https://www.nist.gov/oism/copyrights",
    start_urls=("https://pages.nist.gov/800-63-4/sp800-63b.html",),
    # The page's first main heading is "ABSTRACT".
    title="NIST Special Publication 800-63B: Digital Identity Guidelines, Authentication and Authenticator Management",
)

# The first content the chatbot was built on: help for the GNOME desktop on Linux, under Creative
# Commons Attribution-ShareAlike 3.0. Kept so that the early measurements can be repeated; not part of
# the library students are served from, because its steps are for a system few of them use.
GNOME_HELP = Source(
    key="gnome-help",
    licence="CC BY-SA 3.0, GNOME Documentation Project, https://creativecommons.org/licenses/by-sa/3.0/",
    start_urls=tuple(
        f"https://help.gnome.org/gnome-help/{topic}.html"
        for topic in ("net", "net-wireless", "net-wired", "net-problem", "printing", "user-accounts", "accounts", "files", "bluetooth", "hardware")
    ),
    allowed=re.compile(
        r"^https://help\.gnome\.org/gnome-help/"
        r"(net|printing|user|accounts|files|bluetooth|sharing|backup|disk|power|display|sound|keyboard|mouse|privacy|session)"
        r"[a-z0-9-]*\.html$"
    ),
)

LIBRARY = (NCSC, MICROSOFT, NIST)
SOURCES = {source.key: source for source in (*LIBRARY, WIKIPEDIA, GNOME_HELP)}
