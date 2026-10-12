import pytest
from fastapi.testclient import TestClient

from careercrew_api.main import create_app
from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ProposedChange,
    RunRequest,
    RunState,
    RunStatus,
)
from careercrew_ports import JobPublishError, RunStateError

RUN_ID = "0123456789abcdef0123456789abcdef"
ASKED = ApprovalRequest(
    run_id=RUN_ID,
    resume_id="9f2c",
    changes=[
        ProposedChange(n=2, original="Managed migrations", text="Ran migrations", reason="r"),
        ProposedChange(n=4, original="Mentored engineers", text="Coached engineers", reason="r"),
    ],
)
WAITING = RunState(
    run_id=RUN_ID, status=RunStatus.WAITING_FOR_APPROVAL, result=ASKED.model_dump_json()
)


class Publisher:
    def __init__(self, *, broken: bool = False) -> None:
        self.decisions: list[ApprovalDecision] = []
        self._broken = broken

    async def publish(self, request: RunRequest) -> None:
        raise AssertionError("a decision starts no run")

    async def publish_decision(self, decision: ApprovalDecision) -> None:
        if self._broken:
            raise JobPublishError("sidecar unreachable")
        self.decisions.append(decision)


class Store:
    def __init__(self, state: RunState | None = WAITING, *, broken: bool = False) -> None:
        self.state = state
        self.saved: list[RunState] = []
        self._broken = broken

    async def save(self, state: RunState) -> None:
        self.saved.append(state)
        self.state = state

    async def get(self, run_id: str) -> RunState | None:
        if self._broken:
            raise RunStateError("state store unreachable")
        return self.state


def _post(publisher: Publisher, store: Store, body: object, run_id: str = RUN_ID):  # type: ignore[no-untyped-def]
    client = TestClient(create_app(publisher, store))
    return client.post(f"/runs/{run_id}/decision", json=body)


def test_a_decision_on_a_waiting_run_is_queued_and_the_run_is_running_again() -> None:
    publisher, store = Publisher(), Store()

    response = _post(publisher, store, {"rejected_lines": [4]})

    assert response.status_code == 202
    assert response.json() == {"schema_version": "1", "run_id": RUN_ID, "status": "running"}
    assert publisher.decisions == [ApprovalDecision(run_id=RUN_ID, rejected_lines=[4])]
    assert store.saved == [RunState(run_id=RUN_ID, status=RunStatus.RUNNING)]


def test_accepting_everything_is_an_empty_list_and_duplicates_count_once() -> None:
    publisher = Publisher()

    assert _post(publisher, Store(), {}).status_code == 202
    assert _post(publisher, Store(), {"rejected_lines": [4, 2, 4]}).status_code == 202

    assert [decision.rejected_lines for decision in publisher.decisions] == [[], [2, 4]]


def test_a_second_decision_finds_the_run_no_longer_waiting() -> None:
    publisher, store = Publisher(), Store()
    client = TestClient(create_app(publisher, store))

    first = client.post(f"/runs/{RUN_ID}/decision", json={"rejected_lines": []})
    second = client.post(f"/runs/{RUN_ID}/decision", json={"rejected_lines": [2]})

    assert (first.status_code, second.status_code) == (202, 409)
    assert len(publisher.decisions) == 1


@pytest.mark.parametrize(
    "state",
    [
        RunState(run_id=RUN_ID, status=RunStatus.RUNNING),
        RunState(run_id=RUN_ID, status=RunStatus.SUCCEEDED, result="{}"),
        RunState(run_id=RUN_ID, status=RunStatus.WAITING_FOR_APPROVAL, result="not a request"),
    ],
    ids=["running", "finished", "waiting-without-a-question"],
)
def test_a_run_that_is_not_waiting_for_a_decision_refuses_one(state: RunState) -> None:
    publisher = Publisher()

    response = _post(publisher, Store(state), {"rejected_lines": []})

    assert response.status_code == 409
    assert publisher.decisions == []


def test_rejecting_a_line_that_was_not_proposed_is_refused() -> None:
    publisher, store = Publisher(), Store()

    response = _post(publisher, store, {"rejected_lines": [2, 99]})

    assert response.status_code == 422
    assert (publisher.decisions, store.saved) == ([], [])


@pytest.mark.parametrize(
    "body",
    [{"rejected_lines": [-1]}, {"rejected_lines": "all"}, {"rejected_lines": [], "accept": True}],
)
def test_a_body_that_is_not_a_decision_is_refused(body: object) -> None:
    assert _post(Publisher(), Store(), body).status_code == 422


def test_an_unknown_run_or_a_malformed_id_has_nothing_to_decide() -> None:
    assert _post(Publisher(), Store(None), {}).status_code == 404
    assert _post(Publisher(), Store(), {}, run_id="not-a-run-id").status_code == 422


def test_a_decision_that_cannot_be_queued_leaves_the_run_waiting() -> None:
    store = Store()

    response = _post(Publisher(broken=True), store, {"rejected_lines": [4]})

    assert response.status_code == 503
    assert store.state == WAITING


def test_a_run_store_that_is_down_is_a_503() -> None:
    assert _post(Publisher(), Store(broken=True), {}).status_code == 503
