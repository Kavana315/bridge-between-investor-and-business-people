import re
from typing import Optional


_FILLER_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "i", "in", "into", "is", "it", "of", "on", "or", "our", "the", "this",
    "to", "we", "with", "you",
}
_KEYBOARD_SEQUENCES = ("qwerty", "asdf", "zxcv", "poiuy", "lkjh", "mnbv")


def account_name_validation_error(value: str) -> Optional[str]:
    if not any(vowel in value.casefold() for vowel in "aeiou"):
        return "Enter a valid account name containing at least one vowel (A, E, I, O, or U)."
    return None


def description_validation_error(value: str, label: str) -> Optional[str]:
    words = re.findall(r"[a-z]+", value.lower())
    descriptive_words = {
        word for word in words
        if len(word) > 1 and word not in _FILLER_WORDS
    }
    vowel_words = {
        word for word in descriptive_words
        if any(vowel in word for vowel in "aeiou")
    }
    gibberish_words = [
        word for word in words
        if re.fullmatch(r"(.)\1{3,}", word)
        or re.fullmatch(r"(.{2,})\1+", word)
        or re.search(r"[bcdfghjklmnpqrstvwxyz]{6,}", word)
        or any(sequence in word for sequence in _KEYBOARD_SEQUENCES)
    ]

    if (
        len(words) < 3
        or len(descriptive_words) < 2
        or len(vowel_words) < 2
        or gibberish_words
    ):
        return (
            f"{label} must be a clear description with at least 3 words "
            "and 2 descriptive words."
        )
    return None
