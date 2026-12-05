"""Build apps/api/app/data/wordle_round_words.txt: the answers a random Wordle round may pick.

A random round (WORDLE_RANDOM_ENABLED) needs an answer people would expect from a daily puzzle: an everyday English
word, not a plural, a past tense, a name or a brand. This starts from the everyday words of the hint list
(``wordle_hint_words.txt``) and drops:

- plurals ending in S (a word ending in SS, US or IS stays: GLASS, BONUS, BASIS);
- past tenses ending in ED (a word ending in EED stays: GREED, SPEED);
- ``EXCLUDED``: names, places, brands, foreign words, spoken contractions, offensive words and the few plurals and
  past tenses the two rules miss. The list was made by reading every remaining word (4 Dec 2026).

Run once when the hint list changes; it needs nothing beyond the standard library:

    uv run python scripts/build_wordle_round_words.py
"""

from __future__ import annotations

from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "apps" / "api" / "app" / "data"
SOURCE = DATA / "wordle_hint_words.txt"
TARGET = DATA / "wordle_round_words.txt"

NAMES = """
ALLAN ALLEN ARIEL ARGUS BARRY BENJI BENNY BETTY BILLY BOBBY BOWIE BRENT BRITT BROCK BUBBA BUFFY BUNDY BURKE BUTCH
CHANG CHING CLAIR CLINT COHEN COLBY COLIN CONEY COREY COWAN CRAIG DANNY DARCY DELLA DENIS DIANA DIANE DONNA DONNY
DORIS DRACO EMERY ERICA FELIX FITCH FOLEY GABBY GARTH GEMMA GUIDO HARRY HENRY HOGAN HURST JENNY JERRY JESSE JESUS
JIMMY JOLIE JULIA KELLY KERRY KIRBY KYLIE LACEY LAIRD LAURA LEVIN LEWIS LIANG LOGAN LOHAN LOUIE LOUIS LOWRY MALIK
MANDY MANNY MARGE MARGO MARIA MATTY MERLE MILLY MISSY MITCH MOIRA MOLLY MONTE MONTY MORAN NANCY NELLY NICKY NORMA
OLLIE OSCAR PAOLO PATEL PATSY PATTY PEDRO PEGGY PERRY PETER PLATT POLLY PRATT PUTIN RALPH RAMON RANDY REDDY RILEY
ROGER ROHAN ROMEO ROWAN RUBIN RUBIO RUFUS SALLY SAMMY SANTO SERGE SHAWN SILVA SLADE SLOAN STARR STEIN SWAIN TAMMY
TANIA TERRY TOMMY TWAIN TYLER WALDO WALLY WEBER WILLY
"""
PLACES_AND_PEOPLES = """
ACCRA ALAMO AMMAN ANGLO ASSAM BANTU CAPRI CHILE CHINA CONGO COSTA DERRY DEVON DIXIE DOVER DUTCH GENOA GREEK INDIA
JAPAN MACON MAYAN MECCA PARIS PARMA RHINE ROMAN SEINE SPAIN SUDAN SWEDE SWISS TONGA WELSH WIGAN WIGHT
"""
BRANDS_AND_TITLES = """
BAFTA BARCA BAYER CHEVY CISCO FEDEX HONDA INTEL KRAFT LINUX PEPSI PRIUS ROCHE TASER TESLA XEROX YAHOO
"""
RELIGION_AND_MYTH = """
BIBLE HYDRA KORAN KYRIE PLUTO QURAN SHIVA TORAH VENUS VIRGO
"""
FOREIGN_AND_RARE = """
ACTIN ALOHA AMOUR ANNUM AVANT BANCO BANDA BELLO BLANC BRILL CALIF CARTE CREME CRORE DOLCE FACTO FAIRE FORZA GARDE
HARAM HAUTE INTER INTRA KANJI KAPPA LEONE MAGNA MAHAL MASSA MASSE MATER MONDE NAGAR PADRE PASHA PETIT PINOT PORTE
PRIMA PROTO QUASI SABHA SAHIB SALLE SAVOY SCALA SHEIK SUPRA SWAMI TAKIN TERRA TERRE VERDE VERSA VILLE VITRO
"""
SPOKEN_FORMS = """
DUNNO FELLA FOOTY GIMME GONNA GOTTA HELLA HOMIE KINDA LEMME LOTTA NOONE OUTTA SORTA WANNA
"""
OFFENSIVE = """
BITCH BONER BOOTY BUSTY DILDO FECAL GYPSY HORNY IDIOT JIHAD KINKY LYNCH MORON NAZIS NEGRO NIGER NIGGA PADDY PENIS
PORNO PRICK PUBIC PUSSY QUEER SEMEN SHITE SISSY SLAVE SPANK SPERM TITTY VOMIT WELCH WHORE
"""
# Plurals and past tenses the suffix rules let through.
INFLECTED = """
FREED MENUS SEMIS TAXIS
"""
EXCLUDED = frozenset(
    " ".join(
        (NAMES, PLACES_AND_PEOPLES, BRANDS_AND_TITLES, RELIGION_AND_MYTH, FOREIGN_AND_RARE, SPOKEN_FORMS, OFFENSIVE)
        + (INFLECTED,)
    ).split()
)


def round_word(word: str) -> bool:
    """Whether an everyday word may be a random round's answer."""
    if word in EXCLUDED:
        return False
    if word.endswith("S") and not word.endswith(("SS", "US", "IS")):
        return False
    return not (word.endswith("ED") and not word.endswith("EED"))


def main() -> int:
    words = sorted({line.strip().upper() for line in SOURCE.read_text().splitlines() if line.strip()})
    kept = [word for word in words if round_word(word)]
    TARGET.write_text("\n".join(kept) + "\n")
    print(f"{len(kept)} of {len(words)} words written to {TARGET.relative_to(DATA.parents[3])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
