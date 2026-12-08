import csv
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
RULES_PATH = ROOT / "dataset" / "verification_demo_rules.csv"
ROLES = {"business", "investor"}
CHECKS = {"identity_terms", "financial_terms", "legal_terms"}
IMAGE_DOCUMENT_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff",
}
SUPPORTED_DOCUMENT_EXTENSIONS = {".pdf", ".txt", ".docx"} | IMAGE_DOCUMENT_EXTENSIONS
MAX_DOCUMENT_SIZE = 10_000_000


def load_verification_rules():
    rules = {role: {} for role in ROLES}
    with RULES_PATH.open(encoding="utf-8-sig", newline="") as dataset:
        for row in csv.DictReader(dataset):
            role = row["role"].strip().lower()
            check = row["check"].strip().lower()
            keywords = [word.strip().lower() for word in row["keywords"].split("|") if word.strip()]
            example = row["synthetic_example"].strip()
            if role not in ROLES or check not in CHECKS or not keywords or not example:
                raise ValueError("Verification demo dataset contains an invalid rule")
            if check in rules[role]:
                raise ValueError(f"Duplicate verification rule: {role}/{check}")
            rules[role][check] = {
                "keywords": keywords,
                "weight": int(row["weight"]),
                "synthetic_example": example,
            }

    for role, role_rules in rules.items():
        if set(role_rules) != CHECKS:
            raise ValueError(f"Verification demo dataset is missing checks for {role}")
    return rules


VERIFICATION_RULES = load_verification_rules()


def validate_document_upload(filename: str, content: bytes) -> str:
    filename = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not filename or filename in {".", ".."}:
        raise ValueError("Choose a document with a valid filename")
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_DOCUMENT_EXTENSIONS:
        raise ValueError("Upload a PDF, TXT, DOCX, or supported image file")
    if not content:
        raise ValueError("The uploaded document is empty")
    if len(content) > MAX_DOCUMENT_SIZE:
        raise ValueError("Documents must be 10 MB or smaller")
    if suffix in IMAGE_DOCUMENT_EXTENSIONS and not _has_image_signature(content, suffix):
        raise ValueError("The uploaded image file is invalid or does not match its extension")
    return filename


def _has_image_signature(content: bytes, suffix: str) -> bool:
    from PIL import Image, UnidentifiedImageError

    expected_format = {
        ".png": "PNG",
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".gif": "GIF",
        ".webp": "WEBP",
        ".bmp": "BMP",
        ".tif": "TIFF",
        ".tiff": "TIFF",
    }[suffix]
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format != expected_format or image.width * image.height > 20_000_000:
                return False
            image.verify()
    except (Image.DecompressionBombError, OSError, SyntaxError, UnidentifiedImageError):
        return False
    return True


def _extract_searchable_text(content: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in IMAGE_DOCUMENT_EXTENSIONS:
        return ""
    if suffix == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(BytesIO(content), strict=False)
            if reader.is_encrypted:
                raise ValueError("Password-protected PDF files cannot be checked")
            return "\n".join(page.extract_text() or "" for page in reader.pages)[:100000]
        except PdfReadError as error:
            raise ValueError("The PDF could not be read. Check that it is a valid PDF.") from error
    if suffix == ".docx":
        try:
            with ZipFile(BytesIO(content)) as document:
                xml = ElementTree.fromstring(document.read("word/document.xml"))
        except (BadZipFile, KeyError, ElementTree.ParseError) as error:
            raise ValueError("The DOCX file could not be read. Check that it is a valid document.") from error
        return " ".join(
            node.text or ""
            for node in xml.iter()
            if node.tag.endswith("}t")
        )[:100000]
    return content[:100000].decode("utf-8-sig", errors="ignore")


def verify_document_content(content: bytes, filename: str, role: str):
    if role not in ROLES:
        raise ValueError(f"Unsupported verification role: {role}")

    role_rules = VERIFICATION_RULES[role]
    is_image = Path(filename).suffix.lower() in IMAGE_DOCUMENT_EXTENSIONS
    searchable_text = _extract_searchable_text(content, filename).lower()
    filename = filename.lower()
    checks = {
        "file_present": bool(content),
        "size_check": 100 <= len(content) <= 10_000_000,
    }
    score = 20 + (10 if checks["file_present"] else 0) + (15 if checks["size_check"] else 0)

    for check, rule in role_rules.items():
        found = any(
            keyword in searchable_text or (not is_image and keyword in filename)
            for keyword in rule["keywords"]
        )
        checks[check] = found
        if found:
            score += rule["weight"]

    score = min(score, 100)
    return {
        "trust_score": score,
        "risk_level": "High trust" if score >= 75 else "Review required" if score >= 50 else "Low trust",
        "checks": checks,
        "verified_role": role,
        "notice": (
            "Image file shared successfully. Image contents are not OCR-checked; "
            "the demo score does not verify the document or authenticate identity."
            if is_image
            else "Synthetic demo checks only; these keyword rules do not authenticate documents or verify identity."
        ),
    }
