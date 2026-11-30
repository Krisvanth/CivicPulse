from typing import Literal

Language = Literal["en", "hi", "kn", "ta", "te", "mr", "bn"]

LANGUAGES: dict[Language, str] = {
    "en": "English",
    "hi": "Hindi",
    "kn": "Kannada",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "bn": "Bengali",
}
