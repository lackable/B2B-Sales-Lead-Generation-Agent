"""Runs, companies, contacts and run_results: normalisers, upserts and the export query."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from leadgen.db import repositories as repo
from leadgen.db.base import current_actor, set_actor, utcnow
from leadgen.db.models import Company, Contact, Run, RunResult


def _make_user(db, username="alice"):
    user = repo.users.create(
        db,
        username=username,
        username_normalized=username,
        password_hash="h",
        recovery_code_hash="r",
    )
    db.commit()
    return user


def _company(name="Wipro", website="https://www.wipro.com", contacts=(), **extra):
    return {
        "name": name,
        "website": website,
        "industry": "IT Services",
        "location": "Bengaluru, India",
        "business_summary": "Consulting.",
        "linkedin_verified": "https://www.linkedin.com/company/wipro",
        "revenue_ttm": 5000000000.0,
        "net_income_ttm": 1234.5,
        "employee_count": 250000,
        "decision_makers": list(contacts),
        **extra,
    }


def _dm(name="Asha Rao", url="https://www.linkedin.com/in/asha-rao/", position="CEO"):
    return {"name": name, "position": position, "linkedin_url": url}


@pytest.fixture
def run(db_session):
    user = _make_user(db_session)
    created = repo.runs.create(db_session, run_id="session-1", user_id=user.id, query="Indian IT firms")
    db_session.commit()
    return created


# ── normalisers ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "raw, expected",
    [
        ("www.wipro.com", "wipro.com"),
        ("https://www.wipro.com/en-IN/", "wipro.com"),
        ("http://walmart.com", "walmart.com"),  # lstrip("www.") would have produced "almart.com"
        ("wordpress.org", "wordpress.org"),
        ("https://WWW.Infosys.COM", "infosys.com"),
        ("shop.www.example.com", "shop.www.example.com"),
        ("", None),
        (None, None),
    ],
)
def test_normalize_domain_only_strips_a_leading_www(raw, expected):
    assert repo.leads.normalize_domain(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("https://www.linkedin.com/in/Asha-Rao/", "linkedin.com/in/asha-rao"),
        ("http://in.linkedin.com/in/asha-rao?trk=x", "linkedin.com/in/asha-rao"),
        ("linkedin.com/in/asha-rao", "linkedin.com/in/asha-rao"),
        ("https://de.linkedin.com/in/J%C3%B6rg-M%C3%BCller-123/", "linkedin.com/in/jörg-müller-123"),
        ("https://www.linkedin.com/in/jörg-müller-123", "linkedin.com/in/jörg-müller-123"),
        ("https://www.linkedin.com/in/jürgen-schmidt#about", "linkedin.com/in/jürgen-schmidt"),
        ("https://www.linkedin.com/company/wipro", None),  # a company page, not a person
        ("N/A", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_linkedin_url_accepts_personal_profiles_only(raw, expected):
    assert repo.leads.normalize_linkedin_url(raw) == expected


# ── runs ──────────────────────────────────────────────────────────────────────

def test_run_lifecycle(db_session, run):
    assert run.status == "running" and run.error is None

    repo.runs.set_status(db_session, "session-1", status="error", error="boom")
    db_session.commit()

    assert db_session.get(Run, "session-1").status == "error"
    assert db_session.get(Run, "session-1").error == "boom"


def test_a_run_error_is_kept_when_another_step_finishes_later(db_session, run):
    repo.runs.set_status(db_session, "session-1", status="error", error="shortlister failed")
    repo.runs.set_status(db_session, "session-1", status="done")
    repo.runs.set_status(db_session, "session-1", status="running")
    assert (run.status, run.error) == ("error", "shortlister failed")

    repo.runs.set_status(db_session, "session-1", status="error", error="LinkedIn step failed")
    assert (run.status, run.error) == ("error", "shortlister failed | LinkedIn step failed")


def test_act_as_run_owner_sets_the_actor_and_rejects_unknown_runs(db_session, run):
    repo.runs.act_as_owner(db_session, "session-1")
    assert current_actor(db_session) == run.user_id

    with pytest.raises(LookupError):
        repo.runs.act_as_owner(db_session, "missing")


# ── shortlister results ───────────────────────────────────────────────────────

def test_save_shortlister_results_writes_companies_run_results_and_contacts(db_session, run):
    repo.runs.act_as_owner(db_session, "session-1")
    repo.leads.save_shortlister_results(db_session, "session-1", [_company(contacts=[_dm(), _dm("No Url", url="")])])
    db_session.commit()

    company = db_session.scalars(select(Company)).one()
    assert (company.domain, company.name, company.industry) == ("wipro.com", "Wipro", "IT Services")
    assert company.updated_by == run.user_id
    result = db_session.scalars(select(RunResult)).one()
    assert (result.run_id, result.revenue, result.profit, result.employees) == ("session-1", 5e9, 1234.5, 250000)
    contact = db_session.scalars(select(Contact)).one()  # the contact without a LinkedIn URL is skipped
    assert (contact.name, contact.linkedin_url_normalized) == ("Asha Rao", "linkedin.com/in/asha-rao")
    assert contact.updated_by == run.user_id


def test_companies_without_a_domain_are_skipped(db_session, run, capsys):
    repo.leads.save_shortlister_results(db_session, "session-1", [_company(website="NOT FOUND"), _company(website="")])
    db_session.commit()

    assert db_session.scalars(select(Company)).all() == []
    assert "no website domain" in capsys.readouterr().out


def test_a_duplicate_domain_in_one_run_keeps_the_first_company(db_session, run, capsys):
    repo.leads.save_shortlister_results(
        db_session,
        "session-1",
        [_company("Wipro A", revenue_ttm=1.0), _company("Wipro B", website="wipro.com", revenue_ttm=2.0)],
    )
    db_session.commit()

    assert [c.name for c in db_session.scalars(select(Company))] == ["Wipro A"]
    assert db_session.scalars(select(RunResult)).one().revenue == 1.0
    assert "Wipro B" in capsys.readouterr().out


def test_a_company_without_a_company_linkedin_page_is_kept(db_session, run):
    repo.leads.save_shortlister_results(db_session, "session-1", [_company(linkedin_verified="NOT FOUND")])
    db_session.commit()

    assert db_session.scalars(select(Company)).one().linkedin_url is None


def test_reupsert_keeps_existing_facts_and_the_hunter_email(db_session, run):
    repo.leads.save_shortlister_results(db_session, "session-1", [_company(contacts=[_dm()])])
    db_session.commit()
    repo.leads.record_email(
        db_session, linkedin_url="https://linkedin.com/in/asha-rao", domain="wipro.com",
        email="asha@wipro.com", verification_status="valid",
    )
    db_session.commit()

    # The LinkedIn step only knows name, website and LinkedIn; it must not blank the rest.
    repo.leads.save_linkedin_results(
        db_session, company_name="Wipro Ltd", website="wipro.com", company_linkedin="",
        decision_makers=[_dm(position="Chief Executive")],
    )
    db_session.commit()
    db_session.expire_all()

    company = db_session.scalars(select(Company)).one()
    contact = db_session.scalars(select(Contact)).one()
    assert (company.name, company.industry, company.summary) == ("Wipro Ltd", "IT Services", "Consulting.")
    assert company.location == "Bengaluru, India"  # not replaced by the LinkedIn step's search country
    assert company.linkedin_url == "https://www.linkedin.com/company/wipro"
    assert (contact.email, contact.email_verification_status) == ("asha@wipro.com", "valid")
    assert contact.position == "Chief Executive"


def test_a_resave_without_a_position_keeps_the_known_one(db_session, run):
    repo.leads.save_shortlister_results(db_session, "session-1", [_company(contacts=[_dm(position="CEO")])])
    db_session.commit()

    repo.leads.save_linkedin_results(
        db_session, company_name="Wipro", website="wipro.com", company_linkedin="",
        decision_makers=[_dm(position="")],
    )
    db_session.commit()
    db_session.expire_all()

    assert db_session.scalars(select(Contact)).one().position == "CEO"


def test_the_same_person_can_be_a_contact_at_two_companies(db_session, run):
    repo.leads.save_shortlister_results(
        db_session, "session-1",
        [_company(contacts=[_dm()]), _company("Wipro Infra", website="wiproinfra.com", contacts=[_dm()])],
    )
    db_session.commit()

    assert len(db_session.scalars(select(Contact)).all()) == 2


def test_upserts_stamp_updated_at_and_updated_by(db_session, run):
    repo.leads.save_shortlister_results(db_session, "session-1", [_company(contacts=[_dm()])])
    db_session.commit()
    contact = db_session.scalars(select(Contact)).one()
    first_found, first_updated = contact.last_found_at, contact.updated_at

    other = _make_user(db_session, "bob")
    set_actor(db_session, other.id)
    repo.leads.save_linkedin_results(
        db_session, company_name="Wipro", website="wipro.com", company_linkedin="",
        decision_makers=[_dm()],
    )
    db_session.commit()
    db_session.expire_all()

    assert contact.last_found_at > first_found
    assert contact.updated_at > first_updated
    assert contact.updated_by == other.id


def test_run_results_need_an_existing_run(db_session):
    with pytest.raises(IntegrityError):
        repo.leads.save_shortlister_results(db_session, "missing-run", [_company()])
        db_session.flush()


# ── Hunter emails ─────────────────────────────────────────────────────────────

def test_record_email_matches_by_linkedin_url_and_company_domain(db_session, run):
    repo.leads.save_shortlister_results(
        db_session, "session-1",
        [_company(contacts=[_dm()]), _company("Wipro Infra", website="wiproinfra.com", contacts=[_dm()])],
    )
    db_session.commit()

    updated = repo.leads.record_email(
        db_session, linkedin_url="linkedin.com/in/ASHA-RAO", domain="www.wipro.com",
        email="asha@wipro.com", verification_status="accept_all",
    )
    db_session.commit()

    assert updated == 1
    rows = db_session.execute(select(Company.domain, Contact.email).join(Contact)).all()
    assert sorted(rows) == [("wipro.com", "asha@wipro.com"), ("wiproinfra.com", None)]


def test_record_email_without_a_match_changes_nothing(db_session, run):
    assert repo.leads.record_email(
        db_session, linkedin_url="https://linkedin.com/in/nobody", domain="",
        email="x@y.com", verification_status=None,
    ) == 0


# ── export query ──────────────────────────────────────────────────────────────

def test_export_rows_follow_run_order_and_the_60_day_window(db_session, run):
    repo.leads.save_shortlister_results(
        db_session, "session-1",
        [
            _company("Zeta", website="zeta.com", contacts=[_dm("Recent", url="linkedin.com/in/recent")]),
            _company("Alpha", website="alpha.com"),
        ],
    )
    db_session.commit()
    zeta = db_session.scalars(select(Company).where(Company.domain == "zeta.com")).one()
    db_session.add(Contact(
        company_id=zeta.id, name="Old", linkedin_url="linkedin.com/in/old",
        linkedin_url_normalized="linkedin.com/in/old", last_found_at=utcnow() - timedelta(days=61),
    ))
    db_session.commit()

    companies, contacts = repo.leads.export_rows(db_session, "session-1")

    assert [(company.name, result.revenue) for company, result in companies] == [("Zeta", 5e9), ("Alpha", 5e9)]
    assert [(company.name, contact.name) for company, contact in contacts] == [("Zeta", "Recent")]


def test_parallel_writers_upsert_the_same_company_without_errors(run):
    """Ten LinkedIn subprocesses may save the same company at once; each uses its own connection."""
    from concurrent.futures import ThreadPoolExecutor

    from leadgen.db.session import session_scope

    def _save(index):
        with session_scope() as db:
            repo.leads.save_linkedin_results(
                db, company_name="Wipro", website="wipro.com", company_linkedin="",
                decision_makers=[_dm(f"Person {index}", url=f"linkedin.com/in/p{index}")],
            )

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(_save, range(10)))

    with session_scope() as db:
        assert len(db.scalars(select(Company)).all()) == 1
        assert len(db.scalars(select(Contact)).all()) == 10
