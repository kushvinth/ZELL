"""Names that fit where a person lives, written in Latin script."""

from __future__ import annotations

import random
import unicodedata
from functools import cache

from faker import Faker

# Faker locales and the countries they serve. Where Faker has no local data the
# country is listed with the closest neighbour that shares naming customs.
_LOCALES = {
    "en_GB": "GB GI FK GG JE IM",
    "en_IE": "IE",
    "en_NZ": "NZ FJ PG SB VU WS TO KI TV NR CK FM MH PW NU",
    "en_KE": "KE UG SS",
    "sw": "TZ BI RW KM MW ZM CD ET ER",
    "en_NG yo_NG ig_NG ha_NG": "NG",
    "yo_NG": "BJ",
    "ha_NG": "NE TD CM",
    "tw_GH": "GH TG CI LR SL",
    "zu_ZA": "ZA LS SZ BW ZW NA",
    "en_IN": "IN NP LK BT MU",
    "en_PK": "PK AF BD MV IR",
    "en_TH": "TH LA KH MM",
    "fr_DZ": "DZ MA TN MR LY EG SD SA AE QA KW OM BH JO LB SY IQ YE PS SO DJ SN ML GN GM BF",
    "fr_FR": "FR MC HT GP MQ GF RE PF NC CG GA CF MG YT WF PM BL MF SC",
    "fr_CA en_US": "CA",
    "nl_BE fr_BE": "BE",
    "nl_NL": "NL SR AW CW BQ SX",
    "de_DE": "DE",
    "de_AT": "AT",
    "de_CH": "CH",
    "de_LI": "LI",
    "de_LU": "LU",
    "it_IT": "IT SM VA MT",
    "es_ES": "ES AD GQ",
    "es_MX": "MX GT HN SV NI CR PA CU DO PR",
    "es_CO": "CO VE EC PE BO",
    "es_AR": "AR UY PY",
    "es_CL": "CL",
    "pt_BR": "BR",
    "pt_PT": "PT AO MZ CV GW ST TL",
    "da_DK": "DK GL FO",
    "sv_SE": "SE AX",
    "no_NO": "NO SJ",
    "fi_FI": "FI",
    "is_IS": "IS",
    "et_EE": "EE",
    "lv_LV": "LV",
    "lt_LT": "LT",
    "pl_PL": "PL",
    "cs_CZ": "CZ",
    "sk_SK": "SK",
    "hu_HU": "HU",
    "sl_SI": "SI",
    "hr_HR": "HR BA RS ME XK AL",
    "ro_RO": "RO MD",
    "tr_TR": "TR",
    "az_AZ": "AZ",
    "uz_UZ": "UZ TM TJ KG KZ",
    "ru_RU": "RU BY",
    "uk_UA": "UA",
    "bg_BG": "BG MK",
    "el_GR": "GR CY",
    "ka_GE": "GE",
    "hy_AM": "AM",
    "ko_KR": "KR KP",
    "ja_JP": "JP",
    "zh_CN": "CN HK MO",
    "zh_TW": "TW SG",
    "vi_VN": "VN",
    "id_ID": "ID MY BN",
}
_BY_COUNTRY = {
    code: locales.split()
    for locales, codes in _LOCALES.items()
    for code in codes.split()
}

_LETTERS = {
    **dict(
        zip(
            "абвгдежзийклмнопрстуфхцчшщъыьэюяіїєґ",
            "a b v g d e zh z i y k l m n o p r s t u f kh ts ch sh shch _ y _ e yu ya i yi ye g".split(),
        )
    ),
    **dict(
        zip(
            "αβγδεζηθικλμνξοπρσςτυφχψω",
            "a v g d e z i th i k l m n x o p r s s t y f ch ps o".split(),
        )
    ),
    **dict(
        zip(
            "აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ",
            "a b g d e v z t i k l m n o p zh r s t u p k gh q sh ch ts dz ts ch kh j h".split(),
        )
    ),
    **dict(
        zip(
            "աբգդեզէըթժիլխծկհձղճմյնշոչպջռսվտրցւփքօֆև",
            "a b g d e z e y t zh i l kh ts k h dz gh ch m y n sh o ch p j r s v t r ts v p k o f ev".split(),
        )
    ),
}
_HANGUL = (
    "g kk n d tt r m b pp s ss _ j jj ch k t p h".split(),
    "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split(),
    "_ k k k n n n t l k m l l l p l m p p t t ng t t k t p t".split(),
)


def _latin(text: str) -> str:
    """Transliterate Cyrillic, Greek, Georgian, Armenian and Korean names."""
    out = []
    for char in text:
        code = ord(char) - 0xAC00
        if 0 <= code < 11172:
            parts = code // 588, code % 588 // 28, code % 28
            out.append("".join(t[i] for t, i in zip(_HANGUL, parts)).replace("_", ""))
            continue
        low = char.casefold()
        base = low if low in _LETTERS else unicodedata.normalize("NFD", low)[0]
        out.append(_LETTERS.get(base, char).replace("_", ""))
    word = "".join(out)
    return word if word == text else word.title()


@cache
def _faker(locale: str) -> Faker:
    return Faker(locale)


class Namer:
    """Draws names. The same random generator always yields the same names."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.ready: dict[str, Faker] = {}

    def _source(self, locale: str) -> Faker:
        # Seeding a Faker is slow, so do it once per batch rather than per name.
        if locale not in self.ready:
            self.ready[locale] = _faker(locale)
            self.ready[locale].seed_instance(self.rng.getrandbits(32))
        return self.ready[locale]

    def name(self, code: str) -> str:
        """A plausible name for someone living in a country."""
        locale = self.rng.choice(_BY_COUNTRY.get(code, ["en_US"]))
        source = self._source(locale)
        if locale in {"ja_JP", "zh_CN", "zh_TW"}:
            return source.romanized_name().title()
        family = self._source("es_ES") if code == "PH" else source
        # Slavic, Baltic and Greek surnames change with gender.
        if self.rng.random() < 0.5:
            parts = source.first_name_female(), family.last_name_female()
        else:
            parts = source.first_name_male(), family.last_name_male()
        return _latin(" ".join(parts)).strip()
