import io
import zipfile

import main
from fastapi.testclient import TestClient
from verification import validate_document_upload, verify_document_content


def test_docx_text_is_used_for_investor_verification():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as document:
        document.writestr(
            "word/document.xml",
            '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>'
            "passport proof of funds investment mandate"
            "</w:t></w:r></w:p></w:body></w:document>",
        )

    result = verify_document_content(buffer.getvalue(), "investor.docx", "investor")

    assert result["checks"]["identity_terms"]
    assert result["checks"]["financial_terms"]
    assert result["checks"]["legal_terms"]


def test_document_upload_validation_rejects_unsupported_and_oversized_files():
    try:
        validate_document_upload("contract.doc", b"valid content")
    except ValueError as error:
        assert "PDF, TXT, or DOCX" in str(error)
    else:
        raise AssertionError("Unsupported document extensions must be rejected")

    try:
        validate_document_upload("large.txt", b"x" * 10_000_001)
    except ValueError as error:
        assert "10 MB or smaller" in str(error)
    else:
        raise AssertionError("Oversized documents must be rejected")


def test_profile_document_upload_is_retrievable_and_verifiable(tmp_path, monkeypatch):
    database = tmp_path / "profile-documents.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()

    with TestClient(main.app) as client:
        registration = client.post("/api/register", json={
            "name": "Investor Example",
            "email": "investor-document@example.test",
            "password": "test-password-123",
            "role": "investor",
        })
        assert registration.status_code == 200
        token = registration.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        profile = client.post("/api/profile", headers=headers, json={
            "sector": "SaaS",
            "funding_amount": 500_000,
            "investment_interest": "Software businesses",
        })
        assert profile.status_code == 200

        upload = client.post(
            "/api/profile/document",
            headers=headers,
            files={"file": ("investor_kyc.txt", (
                "passport kyc proof of funds bank statement "
                "investment mandate fund registration; "
                "This sample demonstrates a profile verification file with "
                "more than one hundred bytes of readable text."
            ), "text/plain")},
        )
        assert upload.status_code == 200
        assert upload.json()["document"]["filename"] == "investor_kyc.txt"

        saved = client.get("/api/profile", headers=headers).json()["profile"]
        assert saved["document"]["filename"] == "investor_kyc.txt"
        assert "document_content" not in saved

        verification = client.post("/api/verify-profile-document", headers=headers)
        assert verification.status_code == 200
        assert verification.json()["trust_score"] == 100
        assert verification.json()["verified_role"] == "investor"
