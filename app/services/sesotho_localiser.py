"""Bidirectional Sesotho Orthography Localiser (st-LS PEMS 1833 <-> st-ZA PanSALB 1959/1961).

Ported and expanded from Thato Macdonald Ntaopane's Sesotho Orthography Localiser prototype.
Supports:
- Automatic Sesotho locale detection (st-LS vs st-ZA)
- Deterministic 12-rule st-LS -> st-ZA conversion (with fixed word-boundary & hl/tl guards)
- Deterministic reverse st-ZA -> st-LS conversion
- Dual-locale output (producing both st-ZA and st-LS side-by-side)
- Word-level diff generation and execution metrics
"""

from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass, field

from app.schemas import DiffToken, LocaliserRuleOptions

APOS = r"['\u2018\u2019]"

SESOTHO_SAMPLES: dict[int, dict[str, str]] = {
    1: {
        "title": "Official & Government (st-LS)",
        "locale": "st-LS",
        "text": (
            "'Muso oa Lesotho o tšepisa ho loanela toka le khotso ea sechaba sa heso.\n"
            "Bo-ntate le bo-'mè ba ile ba bokana hekeng ea motse ho buisana ka tsoelo-pele le poloko ea likhomo.\n"
            'Moeta-pele oa lekhotla o boletse hore: "Ha re na ho lumella tšenyo ea lintho tsa bohlōkōa sechabeng."\n'
            "Ke kōpa hore motho e mong le e mong a tšepahale, 'me Molimo o tla re hlohonolofatsa ka metsi a hloekileng lithabeng tsa rōna."
        ),
    },
    2: {
        "title": "Greeting & Dialogue (st-LS)",
        "locale": "st-LS",
        "text": (
            "Lumela motsoalle oa ka, na u phela joang kajeno?\n"
            "Kea leboha haholo, 'na ke phela hantle haholo.\n"
            "Na uena le eena le tla ea toropong ho reka chelete ea ho palama bese?\n"
            "E, re tla tsamaea ka maoto ho ea fihla sekolong se seholo sa motse.\n"
            "Ke batla ho u tsebisa hore re ngotsoe mangolong a lefatše lena la bo-ntat'a rōna."
        ),
    },
    3: {
        "title": "Proverbs / Maele (st-LS)",
        "locale": "st-LS",
        "text": (
            "Maele le Lipapali tsa Sesotho sa Lesotho:\n"
            "1. Moeta-pele ke kobo ea sechaba; eena o jara mathata 'ohle a motse.\n"
            "2. Khomo ha e nye bolokoe kaofela; e sala le bo bong ka teng.\n"
            "3. Ho hloeka pelong ke ho tšoana le metsi a letsa a phallang sedibeng.\n"
            "4. Motho ke motho ka batho ba bang; kahoo u se ke ua lebala batho ba heno.\n"
            "5. 'Nete e tla hlōla kamehla, 'me leshano le tla nyamela joaloka phoka hoseng."
        ),
    },
    4: {
        "title": "Biblical Excerpt — Exoda 24 (st-LS)",
        "locale": "st-LS",
        "text": (
            "(Exoda 24: Ka moo likhomo le batho ba neng ba sebeletsa ka teng)\n"
            "Moshe a ngola mantsoe 'ohle a Morena. A tsoha hoseng ka meso, a haha aletare tlaase thabeng, "
            "a emisa le lōtse tse leshome le metso e 'meli, ho ea ka meloko e leshome le metso e 'meli ea Iseraele.\n"
            "Eaba o rōma bahlankana ba bana ba Iseraele, 'me ba hlahisa linyehelo tsa secheso, "
            "ba hlabela Morena likhomo ho ba mahlabelo a khotso.\n"
            "A nka buka ea selekane, a e balla sechaba, eaba se re: "
            '"Tsohle tseo Morena a li boletseng re tla li etsa, \'me re tla li mamela."'
        ),
    },
    5: {
        "title": "South African Standard Sample (st-ZA)",
        "locale": "st-ZA",
        "text": (
            "Dumela motswalle wa ka, na o phela jwang kajeno?\n"
            "Ke a leboha haholo, nna ke phela hantle. Mmuso wa setjhaba o tshepisa kgotso le tswelopele.\n"
            "Bontate le bomme ba ile ba bokana ho buisana ka dikgomo le dintho tsa bohlokwa tsa lefatshe la rona.\n"
            "Nnete e tla hlola kamehla, mme Modimo o tla re hlohonolofatsa."
        ),
    },
}


@dataclass
class ConversionOutcome:
    text: str
    changes_count: int = 0
    triggered_rules: list[str] = field(default_factory=list)


def detect_sesotho_locale(text: str) -> tuple[str, float]:
    """Detect whether Sesotho text follows Lesotho (st-LS) or South African (st-ZA) orthography."""
    ls_patterns = [
        r"\bkh|\bKh|kh",
        r"tš|Tš|TŠ",
        r"(?:^|\s)['\u2018\u2019][mMnN]",
        r"\b(?:ea|oa|eo|u|uena|eena|oona|eona|kea|rea|lia|joang|joalo)\b",
        r"(?<![htHT])l[iu]",
        r"[ōòóēèéêô]",
        r"\bbo-[a-zA-Z]+",
        r"ch",
    ]
    za_patterns = [
        r"kg|Kg|KG",
        r"tjh|Tjh|TJH",
        r"tsh|Tsh|TSH",
        r"\b(?:mm|nn)[a-zA-Z]+",
        r"\b(?:ya|wa|yo|wena|yena|wona|yona|jwang|jwalo)\b",
        r"\b(?:ke|re|le|di|se|ba)\s+a\b",
        r"\b(?:di|du)[a-zA-Z]+",
        r"\b(?:bontate|bomme|moetapele|tswelopele)\b",
    ]

    ls_score = sum(len(re.findall(p, text, flags=re.IGNORECASE)) for p in ls_patterns)
    za_score = sum(len(re.findall(p, text, flags=re.IGNORECASE)) for p in za_patterns)

    total = ls_score + za_score
    if total == 0:
        return "st-ZA", 0.50

    if ls_score > za_score:
        return "st-LS", round(ls_score / total, 2)
    if za_score > ls_score:
        return "st-ZA", round(za_score / total, 2)
    return "st-ZA", 0.50


def convert_ls_to_za(
    source_text: str,
    options: LocaliserRuleOptions | None = None,
) -> ConversionOutcome:
    """Convert Lesotho Sesotho (PEMS 1833 / st-LS) to South African Sesotho (PanSALB / st-ZA)."""
    opts = options or LocaliserRuleOptions()
    t = source_text
    changes = 0
    triggered: list[str] = []

    def mark_rule(rule_name: str, count: int) -> None:
        nonlocal changes
        if count > 0:
            changes += count
            if rule_name not in triggered:
                triggered.append(rule_name)

    def apply_sub(pattern: str, repl, rule_name: str, flags: int = 0) -> None:
        nonlocal t
        local_hits = 0

        def _wrapped(match: re.Match) -> str:
            nonlocal local_hits
            replacement = repl(match) if callable(repl) else match.expand(repl)
            if replacement != match.group(0):
                local_hits += 1
            return replacement

        t = re.sub(pattern, _wrapped, t, flags=flags)
        mark_rule(rule_name, local_hits)

    # 1. Diacritic Normalization (strip macrons/accents while preserving tš for Rule 4)
    if opts.diacritics:
        diacritics = {
            "ō": "o", "Ō": "O", "ò": "o", "Ò": "O", "ó": "o", "Ó": "O",
            "ē": "e", "Ē": "E", "è": "e", "È": "E", "é": "e", "É": "E",
            "ê": "e", "Ê": "E", "ô": "o", "Ô": "O",
        }
        diacritic_hits = 0
        for old, new in diacritics.items():
            if old in t:
                diacritic_hits += t.count(old)
                t = t.replace(old, new)
        mark_rule("Diacritic Normalization", diacritic_hits)

    # 2. Compound Class 2a Prefix & Hyphens
    if opts.compound_hyphens:
        apply_sub(rf"\bBo-{APOS}?m[eè]\b", "Bomme", "Compound De-hyphenation")
        apply_sub(rf"\bbo-{APOS}?m[eè]\b", "bomme", "Compound De-hyphenation")
        apply_sub(r"\bBo-([a-zA-Z]+)", r"Bo\1", "Compound De-hyphenation")
        apply_sub(r"\bbo-([a-zA-Z]+)", r"bo\1", "Compound De-hyphenation")
        apply_sub(r"\b([a-zA-Z]{2,})-([a-zA-Z]{2,})\b", r"\1\2", "Compound De-hyphenation")

    # 3. Initial Geminate Nasals 'm / 'n -> mm / nn (including 'ngoe -> nngwe)
    if opts.geminate_nasals:
        apply_sub(
            rf"(^|[\s\(\[\{{\"\']){APOS}([mM])([a-zA-Z]*)",
            lambda m: m.group(1) + ("Mm" if m.group(2).isupper() else "mm") + m.group(3),
            "Initial Geminate 'm -> mm",
        )
        apply_sub(
            rf"(^|[\s\(\[\{{\"\']){APOS}([nN])goe\b",
            lambda m: m.group(1) + ("Nngwe" if m.group(2).isupper() else "nngwe"),
            "Syllabic 'ngoe -> nngwe",
        )
        apply_sub(
            rf"(^|[\s\(\[\{{\"\']){APOS}([nN])([a-zA-Z]*)",
            lambda m: m.group(1) + ("Nn" if m.group(2).isupper() else "nn") + m.group(3),
            "Initial Geminate 'n -> nn",
        )

    # 4. Focus Marker -a- Disjunction
    if opts.focus_marker:
        concords = [
            ("kea", "ke a"), ("Kea", "Ke a"), ("KEA", "KE A"),
            ("rea", "re a"), ("Rea", "Re a"), ("REA", "RE A"),
            ("lea", "le a"), ("Lea", "Le a"), ("LEA", "LE A"),
            ("lia", "di a"), ("Lia", "Di a"), ("LIA", "DI A"),
            ("sea", "se a"), ("Sea", "Se a"), ("SEA", "SE A"),
            ("baa", "ba a"), ("Baa", "Ba a"), ("BAA", "BA A"),
        ]
        for src, dst in concords:
            apply_sub(rf"\b{src}\b", dst, "Focus Marker -a- Disjunction")

    # 5. Absolute Pronouns & High-Frequency Glide Stems
    if opts.absolute_pronouns:
        prons = [
            ("eena", "yena"), ("Eena", "Yena"), ("EENA", "YENA"),
            ("oona", "wona"), ("Oona", "Wona"), ("OONA", "WONA"),
            ("eona", "yona"), ("Eona", "Yona"), ("EONA", "YONA"),
            ("oena", "wena"), ("Oena", "Wena"), ("OENA", "WENA"),
            ("uena", "wena"), ("Uena", "Wena"), ("UENA", "WENA"),
            ("joang", "jwang"), ("Joang", "Jwang"), ("JOANG", "JWANG"),
            ("joalo", "jwalo"), ("Joalo", "Jwalo"), ("JOALO", "JWALO"),
            ("joaloka", "jwaloka"), ("Joaloka", "Jwaloka"), ("JOALOKA", "JWALOKA"),
            ("moea", "moya"), ("Moea", "Moya"), ("MOEA", "MOYA"),
            ("meea", "meya"), ("Meea", "Meya"), ("MEEA", "MEYA"),
            ("moeeng", "moyeng"), ("Moeeng", "Moyeng"), ("MOEENG", "MOYENG"),
        ]
        for src, dst in prons:
            apply_sub(rf"\b{src}\b", dst, "Absolute Pronouns / Glides")

    # 6. Palatal Glides ea / eo / eane -> ya / yo / yane & -ea / -ee verb endings
    if opts.glides_y:
        for src, dst, label in [
            ("ea", "ya", "Palatal Glide ea -> ya"),
            ("Ea", "Ya", "Palatal Glide ea -> ya"),
            ("EA", "YA", "Palatal Glide ea -> ya"),
            ("eo", "yo", "Demonstrative eo -> yo"),
            ("Eo", "Yo", "Demonstrative eo -> yo"),
            ("EO", "YO", "Demonstrative eo -> yo"),
            ("eane", "yane", "Demonstrative eane -> yane"),
            ("Eane", "Yane", "Demonstrative eane -> yane"),
        ]:
            apply_sub(rf"\b{src}\b", dst, label)

        apply_sub(r"\b([a-zA-Z]{2,})ea\b", r"\1ya", "Verb Ending -ea -> -ya")
        apply_sub(r"\b([a-zA-Z]{2,})Ea\b", r"\1Ya", "Verb Ending -ea -> -ya")
        apply_sub(r"\b([a-zA-Z]{2,})ee\b", r"\1ye", "Subjunctive Ending -ee -> -ye")

    # 7. Labial Glides oa / oe -> wa / we
    if opts.glides_w:
        for src, dst in [("oa", "wa"), ("Oa", "Wa"), ("OA", "WA")]:
            apply_sub(rf"\b{src}\b", dst, "Possessive Concord oa -> wa")

        apply_sub(
            r"([bcdfghjklmnprstvwxyzBCDFGHJKLMNPRSTVWXYZ])oa\b",
            r"\1wa",
            "Passive Ending -oa -> -wa",
        )
        apply_sub(
            r"([bcdfghjklmnprstvwxyzBCDFGHJKLMNPRSTVWXYZ])oe\b",
            r"\1we",
            "Passive Ending -oe -> -we",
        )

        stems = [
            ("tsoa", "tswa"), ("Tsoa", "Tswa"), ("TSOA", "TSWA"),
            ("tsoe", "tswe"), ("Tsoe", "Tswe"), ("TSOE", "TSWE"),
            ("tshoa", "tshwa"), ("Tshoa", "Tshwa"), ("TSHOA", "TSHWA"),
            ("tshoe", "tshwe"), ("Tshoe", "Tshwe"), ("TSHOE", "TSHWE"),
            ("tšoa", "tshwa"), ("Tšoa", "Tshwa"), ("TŠOA", "TSHWA"),
            ("tšoe", "tshwe"), ("Tšoe", "Tshwe"), ("TŠOE", "TSHWE"),
            ("shoa", "shwa"), ("Shoa", "Shwa"), ("SHOA", "SHWA"),
            ("shoe", "shwe"), ("Shoe", "Shwe"), ("SHOE", "SHWE"),
            ("loana", "lwana"), ("Loana", "Lwana"), ("LOANA", "LWANA"),
            ("loane", "lwane"), ("Loane", "Lwane"), ("LOANE", "LWANE"),
            ("utloa", "utlwa"), ("Utloa", "Utlwa"), ("UTLOA", "UTLWA"),
            ("utloi", "utlwi"), ("Utloi", "Utlwi"), ("UTLOI", "UTLWI"),
            ("hlatsoa", "hlatswa"), ("Hlatsoa", "Hlatswa"),
            ("hloek", "hlwek"), ("Hloek", "Hlwek"), ("HLOEK", "HLWEK"),
            ("khoeli", "kgwedi"), ("Khoeli", "Kgwedi"),
            ("kgoeli", "kgwedi"), ("Kgoeli", "Kgwedi"),
            ("bohlokoa", "bohlokwa"), ("Bohlokoa", "Bohlokwa"),
            ("nkoana", "nkwana"), ("Nkoana", "Nkwana"),
            ("ngotsoe", "ngotswe"), ("Ngotsoe", "Ngotswe"),
            ("fetotsoe", "fetotswe"), ("Fetotsoe", "Fetotswe"),
            ("motsoalle", "motswalle"), ("Motsoalle", "Motswalle"),
        ]
        for src, dst in stems:
            apply_sub(src, dst, "Labial Glide -oa-/-oe- -> -wa-/-we-")

    # 8. Second Person Pronoun u -> o (and ua -> wa)
    if opts.pronouns_u_to_o:
        apply_sub(r"\bua\b", "wa", "2nd Person Concord ua -> wa")
        apply_sub(r"\bUa\b", "Wa", "2nd Person Concord ua -> wa")
        apply_sub(r"\bu\b", "o", "2nd Person Concord u -> o")
        apply_sub(r"\bU\b", "O", "2nd Person Concord u -> o")

    # 9. Palatal Affricate ch -> tjh
    if opts.ch_to_tjh:
        for src, dst in [("ch", "tjh"), ("Ch", "Tjh"), ("CH", "TJH")]:
            apply_sub(src, dst, "Palatal Affricate ch -> tjh")

    # 10. Aspirated Alveolar Affricate tš / tšh -> tsh
    if opts.ts_to_tsh:
        for src, dst in [
            ("tšh", "tsh"), ("Tšh", "Tsh"), ("TŠH", "TSH"),
            ("tš", "tsh"), ("Tš", "Tsh"), ("TŠ", "TSH"),
        ]:
            apply_sub(src, dst, "Aspirated Affricate tš -> tsh")

    # 11. Velar Fricative kh -> kg
    if opts.kh_to_kg:
        for src, dst in [("kh", "kg"), ("Kh", "Kg"), ("KH", "KG")]:
            apply_sub(src, dst, "Velar Affricate kh -> kg")

    # 12. Allophonic l -> d before close vowels (i, u), protecting hl/tl digraphs
    if opts.l_to_d:
        def _l_to_d(match: re.Match) -> str:
            prefix, l_char, vowel = match.group(1), match.group(2), match.group(3)
            if prefix.lower() in ("h", "t"):
                return match.group(0)
            return prefix + ("D" if l_char.isupper() else "d") + vowel

        apply_sub(
            r"(^|[^a-zA-Z]|[a-zA-Z])([lL])([iuIU])",
            _l_to_d,
            "Allophonic [l] -> [d] before /i, u/",
        )

    return ConversionOutcome(text=t, changes_count=changes, triggered_rules=triggered)


def convert_za_to_ls(
    source_text: str,
    options: LocaliserRuleOptions | None = None,
) -> ConversionOutcome:
    """Convert South African Sesotho (PanSALB / st-ZA) to Lesotho Sesotho (PEMS 1833 / st-LS)."""
    opts = options or LocaliserRuleOptions()
    t = source_text
    changes = 0
    triggered: list[str] = []

    def mark_rule(rule_name: str, count: int) -> None:
        nonlocal changes
        if count > 0:
            changes += count
            if rule_name not in triggered:
                triggered.append(rule_name)

    def apply_sub(pattern: str, repl, rule_name: str, flags: int = 0) -> None:
        nonlocal t
        local_hits = 0

        def _wrapped(match: re.Match) -> str:
            nonlocal local_hits
            replacement = repl(match) if callable(repl) else match.expand(repl)
            if replacement != match.group(0):
                local_hits += 1
            return replacement

        t = re.sub(pattern, _wrapped, t, flags=flags)
        mark_rule(rule_name, local_hits)

    # 1. Allophonic d -> l before close vowels (i, u)
    if opts.l_to_d:
        apply_sub(
            r"([dD])([iuIU])",
            lambda m: ("L" if m.group(1).isupper() else "l") + m.group(2),
            "Reverse Allophonic [d] -> [l] before /i, u/",
        )

    # 2. Velar Fricative kg -> kh
    if opts.kh_to_kg:
        for src, dst in [("kg", "kh"), ("Kg", "Kh"), ("KG", "KH")]:
            apply_sub(src, dst, "Reverse Velar Affricate kg -> kh")

    # 3. Palatal Affricate tjh -> ch
    if opts.ch_to_tjh:
        for src, dst in [("tjh", "ch"), ("Tjh", "Ch"), ("TJH", "CH")]:
            apply_sub(src, dst, "Reverse Palatal Affricate tjh -> ch")

    # 4. Alveolar Affricate tsh -> tš
    if opts.ts_to_tsh:
        for src, dst in [("tsh", "tš"), ("Tsh", "Tš"), ("TSH", "TŠ")]:
            apply_sub(src, dst, "Reverse Aspirated Affricate tsh -> tš")

    # 5. Initial Geminate Nasals mm / nn -> 'm / 'n
    if opts.geminate_nasals:
        apply_sub(r"\bMm([a-zA-Z]+)", r"'M\1", "Reverse Geminate Mm -> 'M")
        apply_sub(r"\bmm([a-zA-Z]+)", r"'m\1", "Reverse Geminate mm -> 'm")
        apply_sub(r"\bNngwe\b", "'Ngoe", "Reverse Syllabic Nngwe -> 'Ngoe")
        apply_sub(r"\bnngwe\b", "'ngoe", "Reverse Syllabic nngwe -> 'ngoe")
        apply_sub(r"\bNn([a-zA-Z]+)", r"'N\1", "Reverse Geminate Nn -> 'N")
        apply_sub(r"\bnn([a-zA-Z]+)", r"'n\1", "Reverse Geminate nn -> 'n")

    # 6. Focus Marker -a- Conjunction
    if opts.focus_marker:
        concords = [
            ("ke a", "kea"), ("Ke a", "Kea"), ("KE A", "KEA"),
            ("re a", "rea"), ("Re a", "Rea"), ("RE A", "REA"),
            ("le a", "lea"), ("Le a", "Lea"), ("LE A", "LEA"),
            ("li a", "lia"), ("Li a", "Lia"), ("LI A", "LIA"),
            ("se a", "sea"), ("Se a", "Sea"), ("SE A", "SEA"),
            ("ba a", "baa"), ("Ba a", "Baa"), ("BA A", "BAA"),
        ]
        for src, dst in concords:
            apply_sub(rf"\b{src}\b", dst, "Reverse Focus Marker Conjunction")

    # 7. Absolute Pronouns & Common Glide Stems
    if opts.absolute_pronouns:
        prons = [
            ("yena", "eena"), ("Yena", "Eena"), ("YENA", "EENA"),
            ("wona", "oona"), ("Wona", "Oona"), ("WONA", "OONA"),
            ("yona", "eona"), ("Yona", "Eona"), ("YONA", "EONA"),
            ("wena", "uena"), ("Wena", "Uena"), ("WENA", "UENA"),
            ("jwang", "joang"), ("Jwang", "Joang"), ("JWANG", "JOANG"),
            ("jwalo", "joalo"), ("Jwalo", "Joalo"), ("JWALO", "JOALO"),
            ("jwaloka", "joaloka"), ("Jwaloka", "Joaloka"), ("JWALOKA", "JOALOKA"),
            ("moya", "moea"), ("Moya", "Moea"), ("MOYA", "MOEA"),
            ("meya", "meea"), ("Meya", "Meea"), ("MEYA", "MEEA"),
            ("moyeng", "moeeng"), ("Moyeng", "Moeeng"), ("MOYENG", "MOEENG"),
        ]
        for src, dst in prons:
            apply_sub(rf"\b{src}\b", dst, "Reverse Absolute Pronouns / Glides")

    # 8. Labial Glides wa / we -> oa / oe
    if opts.glides_w:
        for src, dst in [("wa", "oa"), ("Wa", "Oa"), ("WA", "OA")]:
            apply_sub(rf"\b{src}\b", dst, "Reverse Possessive Concord wa -> oa")

        stems = [
            ("tswa", "tsoa"), ("Tswa", "Tsoa"), ("TSWA", "TSOA"),
            ("tswe", "tsoe"), ("Tswe", "Tsoe"), ("TSWE", "TSOE"),
            ("tšwa", "tšoa"), ("Tšwa", "Tšoa"), ("TŠWA", "TŠOA"),
            ("tšwe", "tšoe"), ("Tšwe", "Tšoe"), ("TŠWE", "TŠOE"),
            ("shwa", "shoa"), ("Shwa", "Shoa"), ("SHWA", "SHOA"),
            ("shwe", "shoe"), ("Shwe", "Shoe"), ("SHWE", "SHOE"),
            ("lwana", "loana"), ("Lwana", "Loana"),
            ("lwane", "loane"), ("Lwane", "Loane"),
            ("utlwa", "utloa"), ("Utlwa", "Utloa"),
            ("utlwi", "utloi"), ("Utlwi", "Utloi"),
            ("hlatswa", "hlatsoa"), ("Hlatswa", "Hlatsoa"),
            ("hlwek", "hloek"), ("Hlwek", "Hloek"),
            ("khweli", "khoeli"), ("Khweli", "Khoeli"),
            ("bohlokwa", "bohlokoa"), ("Bohlokwa", "Bohlokoa"),
            ("nkwana", "nkoana"), ("Nkwana", "Nkoana"),
            ("ngotswe", "ngotsoe"), ("Ngotswe", "Ngotsoe"),
            ("fetotswe", "fetotsoe"), ("Fetotswe", "Fetotsoe"),
            ("motswalle", "motsoalle"), ("Motswalle", "Motsoalle"),
        ]
        for src, dst in stems:
            apply_sub(src, dst, "Reverse Labial Glide -wa-/-we- -> -oa-/-oe-")

        apply_sub(
            r"([bcdfghjklmnprstvwxyzBCDFGHJKLMNPRSTVWXYZ])wa\b",
            r"\1oa",
            "Reverse Passive Ending -wa -> -oa",
        )
        apply_sub(
            r"([bcdfghjklmnprstvwxyzBCDFGHJKLMNPRSTVWXYZ])we\b",
            r"\1oe",
            "Reverse Passive Ending -we -> -oe",
        )

    # 9. Palatal Glides ya / yo / yane -> ea / eo / eane & -ya / -ye verb endings
    if opts.glides_y:
        for src, dst, label in [
            ("ya", "ea", "Reverse Palatal Glide ya -> ea"),
            ("Ya", "Ea", "Reverse Palatal Glide ya -> ea"),
            ("YA", "EA", "Reverse Palatal Glide ya -> ea"),
            ("yo", "eo", "Reverse Demonstrative yo -> eo"),
            ("Yo", "Eo", "Reverse Demonstrative yo -> eo"),
            ("YO", "EO", "Reverse Demonstrative yo -> eo"),
            ("yane", "eane", "Reverse Demonstrative yane -> eane"),
            ("Yane", "Eane", "Reverse Demonstrative yane -> eane"),
        ]:
            apply_sub(rf"\b{src}\b", dst, label)

        apply_sub(r"\b([a-zA-Z]{2,})ya\b", r"\1ea", "Reverse Verb Ending -ya -> -ea")
        apply_sub(r"\b([a-zA-Z]{2,})ye\b", r"\1ee", "Reverse Subjunctive Ending -ye -> -ee")

    # 10. Context-aware 2nd-person concord o -> u
    if opts.pronouns_u_to_o:
        second_person_contexts = [
            (r"\b(na|Na)\s+o\b", r"\1 u"),
            (r"\b(ho)\s+o\b", r"\1 u"),
            (r"\b(o)\s+(phela\s+joang|se\s+ke|ka\s+se|tla\s+fumana|lokela|kopa)\b", r"u \2"),
            (r"\b(O)\s+(phela\s+joang|se\s+ke|ka\s+se|tla\s+fumana|lokela|kopa)\b", r"U \2"),
        ]
        for pattern, repl in second_person_contexts:
            apply_sub(pattern, repl, "Reverse 2nd Person Concord o -> u")

    # 11. Standard Compound Hyphenation (known high-frequency compounds)
    if opts.compound_hyphens:
        compounds = [
            (r"\bBomme\b", "Bo-'mè"),
            (r"\bbomme\b", "bo-'mè"),
            (r"\bBontate\b", "Bo-ntate"),
            (r"\bbontate\b", "bo-ntate"),
            (r"\bMoetapele\b", "Moeta-pele"),
            (r"\bmoetapele\b", "moeta-pele"),
            (r"\bTsoelopele\b", "Tsoelo-pele"),
            (r"\btsoelopele\b", "tsoelo-pele"),
        ]
        for pattern, repl in compounds:
            apply_sub(pattern, repl, "Reverse Compound Hyphenation")

    return ConversionOutcome(text=t, changes_count=changes, triggered_rules=triggered)


def build_word_diff(original_text: str, converted_text: str) -> list[DiffToken]:
    """Generate SequenceMatcher-aligned word-level diff tokens (handles apostrophes/hyphen shifts)."""
    orig_tokens = re.findall(r"\s+|[.,!?:;\"()\[\]{}]+|[^\s.,!?:;\"()\[\]{}]+", original_text)
    conv_tokens = re.findall(r"\s+|[.,!?:;\"()\[\]{}]+|[^\s.,!?:;\"()\[\]{}]+", converted_text)

    matcher = difflib.SequenceMatcher(a=orig_tokens, b=conv_tokens, autojunk=False)
    tokens: list[DiffToken] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for tok in conv_tokens[j1:j2]:
                tokens.append(DiffToken(original=tok, converted=tok, changed=False))
        elif tag in ("replace", "insert"):
            orig_span = "".join(orig_tokens[i1:i2]).strip()
            for tok in conv_tokens[j1:j2]:
                is_word = bool(re.search(r"[a-zA-Zšōòóēèéêô]", tok))
                tokens.append(
                    DiffToken(
                        original=orig_span or tok,
                        converted=tok,
                        changed=is_word,
                    )
                )
    return tokens


def localise_dual_locale(
    text: str,
    direction: str = "both",
    source_locale: str = "auto",
    rules: LocaliserRuleOptions | None = None,
) -> dict:
    """Process Sesotho text in either locale and output st-ZA, st-LS, or both."""
    start = time.perf_counter()
    detected, confidence = detect_sesotho_locale(text)
    effective_source = detected if source_locale == "auto" else source_locale

    if direction == "ls_to_za":
        za_outcome = convert_ls_to_za(text, rules)
        ls_text = text
        za_text = za_outcome.text
        changes = za_outcome.changes_count
        triggered = za_outcome.triggered_rules
    elif direction == "za_to_ls":
        ls_outcome = convert_za_to_ls(text, rules)
        za_text = text
        ls_text = ls_outcome.text
        changes = ls_outcome.changes_count
        triggered = ls_outcome.triggered_rules
    else:
        # Dual output: normalise cleanly into BOTH st-ZA and st-LS
        if effective_source == "st-LS":
            za_outcome = convert_ls_to_za(text, rules)
            za_text = za_outcome.text
            ls_text = text
            changes = za_outcome.changes_count
            triggered = za_outcome.triggered_rules
        else:
            # First ensure SA standard compliance, then generate aligned Lesotho standard
            za_clean = convert_ls_to_za(text, rules)
            za_text = za_clean.text
            ls_outcome = convert_za_to_ls(za_text, rules)
            ls_text = ls_outcome.text
            changes = za_clean.changes_count + ls_outcome.changes_count
            triggered = list(dict.fromkeys(za_clean.triggered_rules + ls_outcome.triggered_rules))

    elapsed_ms = round((time.perf_counter() - start) * 1000, 3)
    words = len(text.split()) if text.strip() else 0

    return {
        "detected_locale": detected,
        "detection_confidence": confidence,
        "direction": direction,
        "source_text": text,
        "output_st_za": za_text,
        "output_st_ls": ls_text,
        "word_count": words,
        "changes_count": changes,
        "triggered_rules": triggered,
        "processing_ms": elapsed_ms,
        "diff_ls_to_za": build_word_diff(ls_text, za_text),
        "diff_za_to_ls": build_word_diff(za_text, ls_text),
    }
