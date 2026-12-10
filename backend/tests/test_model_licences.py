"""Model licence gate (roadmap Phase 1, app/model_licences.py): production never runs an uncleared model by accident."""
import pytest


@pytest.fixture
def production(monkeypatch):
    from app.config import get_settings

    def go(approved=""):
        monkeypatch.setenv("PIP_ENVIRONMENT", "production")
        monkeypatch.setenv("PIP_SECRET_KEY", "x" * 40)
        monkeypatch.setenv("PIP_APPROVED_MODELS", approved)
        get_settings.cache_clear()
    yield go
    monkeypatch.undo()
    get_settings.cache_clear()


def test_development_is_not_gated():
    from app import model_licences
    assert all(model_licences.problem(k) is None for k in model_licences.REGISTER)


def test_production_blocks_every_uncleared_model(production):
    from app import model_licences
    production()
    for k, m in model_licences.REGISTER.items():
        assert (model_licences.problem(k) is None) == (m["status"] == model_licences.CLEARED)
    with pytest.raises(model_licences.LicenceNotCleared, match="PIP_APPROVED_MODELS=x3d:"):
        model_licences.require("x3d")
    assert not next(r for r in model_licences.status() if r["key"] == "x3d")["may_run"]


def test_recorded_approval_lets_only_that_model_run(production):
    from app import model_licences
    production("x3d:LEGAL-2027-004, yolo:LEGAL-2027-003,bogus")
    assert model_licences.approvals() == {"x3d": "LEGAL-2027-004", "yolo": "LEGAL-2027-003"}
    assert model_licences.problem("x3d") is None and model_licences.problem("yolo") is None
    assert model_licences.problem("weapon") is not None
    row = next(r for r in model_licences.status() if r["key"] == "x3d")
    assert row["may_run"] and row["approved_reference"] == "LEGAL-2027-004"


def test_switching_on_uncleared_models_is_refused_in_production(production):
    from app.services import experimental_x3d, verification
    from app.services import detectors
    production()
    for call in (lambda: experimental_x3d.validate_setting({"enabled": True}),
                 lambda: detectors.validate_setting("weapon", {"enabled": True}),
                 lambda: verification.validate_setting({"enabled": True})):
        with pytest.raises(ValueError, match="licence not cleared"):
            call()
    assert experimental_x3d.validate_setting({"enabled": False})["enabled"] is False     # switching off always works
    assert "licence not cleared" in " ".join(experimental_x3d.availability()["problems"])


def test_analysis_needs_yolo_and_only_the_appearance_model_in_use(production, monkeypatch):
    from app import model_licences
    production("yolo:REF-1")
    monkeypatch.setenv("PIP_APPEARANCE_BACKEND", "histogram")
    from app.config import get_settings
    get_settings.cache_clear()
    model_licences.require(*model_licences.analysis_keys())                 # histogram needs no model
    monkeypatch.setenv("PIP_APPEARANCE_BACKEND", "resnet50")
    get_settings.cache_clear()
    with pytest.raises(model_licences.LicenceNotCleared, match="ResNet50"):
        model_licences.require(*model_licences.analysis_keys())


def test_admin_sees_the_register(admin):
    s = admin.get("/api/settings").json()
    keys = {r["key"] for r in s["model_licences"]}
    assert keys == {"yolo", "reid_resnet50", "x3d", "weapon", "vision_llm"}
    assert next(r for r in s["model_licences"] if r["key"] == "x3d")["status"] == "not_cleared"
