"""Language definitions and code mappings for transcription and translation."""

from __future__ import annotations

LANGUAGES: list[dict[str, str]] = [
    {"code": "en", "name": "English", "native": "English", "speech": "en-US", "mymemory": "en-GB", "popular": "1"},
    {"code": "hi", "name": "Hindi", "native": "हिन्दी", "speech": "hi-IN", "mymemory": "hi-IN", "popular": "1"},
    {"code": "es", "name": "Spanish", "native": "Español", "speech": "es-ES", "mymemory": "es-ES", "popular": "1"},
    {"code": "fr", "name": "French", "native": "Français", "speech": "fr-FR", "mymemory": "fr-FR", "popular": "1"},
    {"code": "de", "name": "German", "native": "Deutsch", "speech": "de-DE", "mymemory": "de-DE", "popular": "1"},
    {"code": "ja", "name": "Japanese", "native": "日本語", "speech": "ja-JP", "mymemory": "ja-JP", "popular": "1"},
    {"code": "ko", "name": "Korean", "native": "한국어", "speech": "ko-KR", "mymemory": "ko-KR", "popular": "1"},
    {"code": "zh-CN", "name": "Chinese (Simplified)", "native": "简体中文", "speech": "zh-CN", "mymemory": "zh-CN", "popular": "1"},
    {"code": "zh-TW", "name": "Chinese (Traditional)", "native": "繁體中文", "speech": "zh-TW", "mymemory": "zh-TW", "popular": "0"},
    {"code": "ar", "name": "Arabic", "native": "العربية", "speech": "ar-SA", "mymemory": "ar-SA", "popular": "1"},
    {"code": "pt", "name": "Portuguese", "native": "Português", "speech": "pt-BR", "mymemory": "pt-BR", "popular": "0"},
    {"code": "ru", "name": "Russian", "native": "Русский", "speech": "ru-RU", "mymemory": "ru-RU", "popular": "0"},
    {"code": "it", "name": "Italian", "native": "Italiano", "speech": "it-IT", "mymemory": "it-IT", "popular": "0"},
    {"code": "ta", "name": "Tamil", "native": "தமிழ்", "speech": "ta-IN", "mymemory": "ta-IN", "popular": "1"},
    {"code": "te", "name": "Telugu", "native": "తెలుగు", "speech": "te-IN", "mymemory": "te-IN", "popular": "1"},
    {"code": "bn", "name": "Bengali", "native": "বাংলা", "speech": "bn-IN", "mymemory": "bn-IN", "popular": "0"},
    {"code": "mr", "name": "Marathi", "native": "मराठी", "speech": "mr-IN", "mymemory": "mr-IN", "popular": "0"},
    {"code": "gu", "name": "Gujarati", "native": "ગુજરાતી", "speech": "gu-IN", "mymemory": "gu-IN", "popular": "0"},
    {"code": "kn", "name": "Kannada", "native": "ಕನ್ನಡ", "speech": "kn-IN", "mymemory": "kn-IN", "popular": "0"},
    {"code": "ml", "name": "Malayalam", "native": "മലയാളം", "speech": "ml-IN", "mymemory": "ml-IN", "popular": "0"},
    {"code": "pa", "name": "Punjabi", "native": "ਪੰਜਾਬੀ", "speech": "pa-IN", "mymemory": "pa-IN", "popular": "0"},
    {"code": "ur", "name": "Urdu", "native": "اردو", "speech": "ur-PK", "mymemory": "ur-PK", "popular": "0"},
    {"code": "tr", "name": "Turkish", "native": "Türkçe", "speech": "tr-TR", "mymemory": "tr-TR", "popular": "0"},
    {"code": "nl", "name": "Dutch", "native": "Nederlands", "speech": "nl-NL", "mymemory": "nl-NL", "popular": "0"},
    {"code": "id", "name": "Indonesian", "native": "Bahasa Indonesia", "speech": "id-ID", "mymemory": "id-ID", "popular": "0"},
    {"code": "vi", "name": "Vietnamese", "native": "Tiếng Việt", "speech": "vi-VN", "mymemory": "vi-VN", "popular": "0"},
    {"code": "th", "name": "Thai", "native": "ไทย", "speech": "th-TH", "mymemory": "th-TH", "popular": "0"},
    {"code": "pl", "name": "Polish", "native": "Polski", "speech": "pl-PL", "mymemory": "pl-PL", "popular": "0"},
    {"code": "uk", "name": "Ukrainian", "native": "Українська", "speech": "uk-UA", "mymemory": "uk-UA", "popular": "0"},
    {"code": "sv", "name": "Swedish", "native": "Svenska", "speech": "sv-SE", "mymemory": "sv-SE", "popular": "0"},
    {"code": "el", "name": "Greek", "native": "Ελληνικά", "speech": "el-GR", "mymemory": "el-GR", "popular": "0"},
    {"code": "he", "name": "Hebrew", "native": "עברית", "speech": "he-IL", "mymemory": "he-IL", "popular": "0"},
    {"code": "ro", "name": "Romanian", "native": "Română", "speech": "ro-RO", "mymemory": "ro-RO", "popular": "0"},
    {"code": "cs", "name": "Czech", "native": "Čeština", "speech": "cs-CZ", "mymemory": "cs-CZ", "popular": "0"},
    {"code": "fa", "name": "Persian", "native": "فارسی", "speech": "fa-IR", "mymemory": "fa-IR", "popular": "0"},
    {"code": "sw", "name": "Swahili", "native": "Kiswahili", "speech": "sw-KE", "mymemory": "sw-KE", "popular": "0"},
]

LANGUAGE_MAP: dict[str, dict[str, str]] = {lang["code"]: lang for lang in LANGUAGES}
LANGUAGE_MAP["auto"] = {
    "code": "auto",
    "name": "Auto-detect",
    "native": "Auto",
    "speech": "en-US",
    "mymemory": "autodetect",
    "popular": "0",
}


def get_language_name(code: str | None) -> str:
    if not code:
        return "Auto-detect"
    if code in LANGUAGE_MAP:
        return LANGUAGE_MAP[code]["name"]
    short = code.split("-")[0]
    if short in LANGUAGE_MAP:
        return LANGUAGE_MAP[short]["name"]
    return code.upper()


def get_speech_code(code: str | None) -> str:
    if not code or code == "auto":
        return "en-US"
    if code in LANGUAGE_MAP:
        return LANGUAGE_MAP[code]["speech"]
    short = code.split("-")[0]
    if short in LANGUAGE_MAP:
        return LANGUAGE_MAP[short]["speech"]
    return "en-US"


def get_mymemory_code(code: str | None) -> str:
    if not code or code == "auto":
        return "en-GB"
    if code in LANGUAGE_MAP:
        return LANGUAGE_MAP[code]["mymemory"]
    short = code.split("-")[0]
    if short in LANGUAGE_MAP:
        return LANGUAGE_MAP[short]["mymemory"]
    return code


def normalize_translator_code(code: str | None) -> str:
    if not code or code == "auto":
        return "auto"
    if code in LANGUAGE_MAP:
        return code
    lower = code.lower()
    if lower in ("zh", "zh-hans", "zh-cn"):
        return "zh-CN"
    if lower in ("zh-hant", "zh-tw"):
        return "zh-TW"
    short = lower.split("-")[0]
    if short in LANGUAGE_MAP:
        return short
    return code
