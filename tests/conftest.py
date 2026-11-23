import pytest


@pytest.fixture()
def finance_db_path(tmp_path, monkeypatch):
    path = tmp_path / "finance.sqlite"
    monkeypatch.setenv("FINANCE_DB_PATH", str(path))
    monkeypatch.setenv("FINANCE_AUTO_SEED", "1")
    from app.financial_api import reset_finance_state

    reset_finance_state()
    yield path
    reset_finance_state()


@pytest.fixture()
def seeded_repo(finance_db_path):
    from app.financial_data import FinanceRepository

    return FinanceRepository(db_path=finance_db_path, auto_seed=True)


@pytest.fixture()
def empty_repo(finance_db_path):
    from app.financial_data import FinanceRepository

    return FinanceRepository(db_path=finance_db_path, auto_seed=False)
