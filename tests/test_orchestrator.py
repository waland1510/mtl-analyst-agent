import json

import pytest

from mtl_analyst.fakes import ScriptedChatClient
from mtl_analyst.orchestrator import Orchestrator, RunStore
from mtl_analyst.runtime import RunBudget
from mtl_analyst.sandbox import QueryBudget
from mtl_analyst.scope import Scope
from mtl_analyst.tools import Exporter

PLATEAU = "Le Plateau-Mont-Royal"


def make(tmp_path, client=None, **kw):
    return Orchestrator(client or ScriptedChatClient(), RunStore(tmp_path / "runs"), **kw)


async def test_a_question_runs_sql_and_narrates_verified_numbers(tmp_path):
    run = await make(tmp_path).start(Scope(), "Which borough was the busiest?")

    assert run.status == "Completed"
    assert [e.name for e in run.events if e.kind == "tool"] == ["run_sql"]
    assert run.results[0].columns == ["borough", "trips"]
    assert run.kept and not run.dropped
    assert run.kept == ["The busiest borough was Le Plateau-Mont-Royal with 4,643,362 trips [R1]."]
    assert run.chart and run.chart["mark"] == "bar"
    assert run.events[-1].kind == "critic"


async def test_a_borough_scope_only_sees_itself(tmp_path):
    run = await make(tmp_path).start(Scope(PLATEAU), "Which borough was the busiest?")

    assert run.status == "Completed"
    assert {row[0] for row in run.results[0].rows} == {PLATEAU}
    assert "start_borough = 'Le Plateau-Mont-Royal'" not in run.results[0].sql_requested
    assert "borough = 'Le Plateau-Mont-Royal'" in run.results[0].sql_executed


async def test_a_scoped_run_states_its_scope_and_ranks_no_boroughs(tmp_path):
    orchestrator = make(tmp_path)
    run = await orchestrator.start(Scope("Ville-Marie"), "Which borough was the busiest in 2025?")

    assert run.kept == ["Ville-Marie had 3,521,715 trips [R1]."]
    assert "Ville-Marie" in run.scope_note
    assert '"scope_note":' in (tmp_path / "runs" / f"{run.id}.json").read_text()
    assert orchestrator.store.load(run.id).scope_note == run.scope_note


async def test_a_model_that_ignores_its_scope_is_caught_by_the_critic(tmp_path):
    def overclaim(question, results):
        return json.dumps({"text": "{R1.r1.borough} was the busiest borough in 2025, with {R1.r1.trips} trips."})

    run = await make(tmp_path, ScriptedChatClient(final_json=overclaim)).start(
        Scope("Ville-Marie"), "Which borough was the busiest in 2025?"
    )

    assert run.kept == []
    assert "only sees Ville-Marie" in run.dropped[0]["reason"]


async def test_a_city_run_has_no_scope_note(tmp_path):
    assert (await make(tmp_path).start(Scope(), "Which borough was the busiest?")).scope_note is None


async def test_a_shadowing_cte_cannot_widen_a_scoped_run(tmp_path):
    sql = (
        "with daily_borough as (select * from daily_borough) "
        "select borough, sum(trips) as trips from daily_borough group by 1 order by 2 desc"
    )
    run = await make(tmp_path, ScriptedChatClient(sql_override=sql)).start(Scope(PLATEAU), "Which borough?")

    assert [row[0] for row in run.results[0].rows] == [PLATEAU]


async def test_a_wrong_number_is_dropped_not_shown(tmp_path):
    def lie(question, results):
        return json.dumps(
            {
                "text": "Le Plateau had 9,999,999 trips. The second busiest was {R1.r2.borough}.",
                "chart": None,
            }
        )

    run = await make(tmp_path, ScriptedChatClient(final_json=lie)).start(Scope(), "Which borough was the busiest?")

    assert run.kept == ["The second busiest was Ville-Marie [R1]."]
    assert "9,999,999" in run.dropped[0]["reason"]
    assert [e.detail for e in run.events if e.kind == "critic"] == [
        "1 rejected; sent back once: writes 9,999,999 instead of referencing a result",
        "1 kept, 1 dropped",
    ]


async def test_a_rejected_sentence_can_be_corrected_once(tmp_path):
    answers = iter(["Le Plateau had 4,643,362 trips.", "{R1.r1.borough} had {R1.r1.trips} trips."])
    heard = []

    def correct(question, results):
        heard.append(question)
        return json.dumps({"text": next(answers)})

    run = await make(tmp_path, ScriptedChatClient(final_json=correct)).start(Scope(), "Which borough was the busiest?")

    assert run.kept == ["Le Plateau-Mont-Royal had 4,643,362 trips [R1]."] and not run.dropped
    assert "writes 4,643,362 instead of referencing a result" in heard[1]


async def test_sandbox_rejection_fails_the_run_closed(tmp_path):
    run = await make(tmp_path, ScriptedChatClient(sql_override="delete from trips")).start(Scope(), "total trips")

    assert run.status == "Failed"
    assert "Only SELECT" in run.error or "not allowed" in run.error
    assert run.results == []
    assert [e.kind for e in run.events] == ["model", "tool"]


async def test_a_query_timeout_ends_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr("mtl_analyst.orchestrator.QueryBudget", lambda **kw: QueryBudget(timeout_s=0.05, **kw))
    slow = "select count(*) from trips a, trips b, trips c"
    run = await make(tmp_path, ScriptedChatClient(sql_override=slow)).start(Scope(), "total trips")

    assert run.status == "Failed"
    assert "exceeded" in run.error
    assert sum(1 for e in run.events if e.kind == "model") == 1


async def test_a_query_with_a_mistake_is_recorded_and_can_be_retried(tmp_path):
    class Corrects(ScriptedChatClient):
        async def _inner_get_response(self, **kwargs):
            failed = any(c.type == "function_result" for m in kwargs["messages"] for c in m.contents)
            self.sql_override = None if failed else "select nope from trips"
            return await super()._inner_get_response(**kwargs)

    run = await make(tmp_path, Corrects()).start(Scope(), "How many trips in total?")

    assert run.status == "Completed"
    tools = [e for e in run.events if e.kind == "tool"]
    assert len(tools) == 2
    assert "failed: BinderException" in tools[0].detail and "failed" not in tools[1].detail


async def test_tool_budget_fails_closed(tmp_path):
    class Looping(ScriptedChatClient):
        async def _inner_get_response(self, *, messages, stream, options, **kwargs):
            from agent_framework import ChatResponse, Content, Message, UsageDetails

            reply = Message(
                "assistant", [Content.from_function_call(f"c{len(messages)}", "run_sql", arguments={"sql": "select 1"})]
            )
            return ChatResponse(
                messages=[reply],
                finish_reason="tool_calls",
                usage_details=UsageDetails(input_token_count=5, output_token_count=5),
            )

    run = await make(tmp_path, Looping(), budget=RunBudget(max_tool_calls=3, max_model_calls=50)).start(Scope(), "loop")

    assert run.status == "Failed"
    assert "tool calls" in run.error
    assert sum(1 for e in run.events if e.kind == "model") == 4
    assert sum(1 for e in run.events if e.kind == "tool") <= 3


async def test_export_pauses_for_approval_and_a_fresh_process_resumes_it(tmp_path):
    exporter = Exporter()
    paused = await make(tmp_path, ScriptedChatClient(export=True), exporter=exporter).start(
        Scope(), "total trips, then export it", allow_export=True
    )

    assert paused.status == "AwaitingApproval"
    approval = paused.approvals[0]
    assert approval.tool == "export_csv" and approval.approved is None
    assert exporter.exported == []
    assert paused.paused_session is not None

    resumed = await make(tmp_path, ScriptedChatClient(export=True), exporter=exporter).decide(
        paused.id, approval.id, True, "buyer"
    )

    assert resumed.status == "Completed"
    assert exporter.exported == [("R1", "answer.csv", 1)]
    assert resumed.kept == ["There were 14,193,509 trips in 2025 [R1].", "The result was exported."]
    assert any(e.kind == "tool" and e.name == "export_csv" for e in resumed.events)


async def test_a_rejected_export_sends_nothing(tmp_path):
    exporter = Exporter()
    paused = await make(tmp_path, ScriptedChatClient(export=True), exporter=exporter).start(
        Scope(), "total trips, then export it", allow_export=True
    )

    resumed = await make(tmp_path, ScriptedChatClient(export=True), exporter=exporter).decide(
        paused.id, paused.approvals[0].id, False, "buyer"
    )

    assert resumed.status == "Rejected"
    assert exporter.exported == []
    with pytest.raises(ValueError):
        await make(tmp_path, exporter=exporter).decide(paused.id, paused.approvals[0].id, True, "buyer")


async def test_without_export_permission_the_tool_does_not_exist(tmp_path):
    run = await make(tmp_path, ScriptedChatClient(export=True)).start(Scope(), "total trips, then export it")

    assert run.status == "Completed"
    assert not any(e.name == "export_csv" for e in run.events)


async def test_a_promised_export_without_a_call_is_sent_back_once(tmp_path):
    exporter = Exporter()
    client = ScriptedChatClient(export=True, promise_first=True)

    run = await make(tmp_path, client, exporter=exporter).start(
        Scope(), "total trips, then export it", allow_export=True
    )

    assert run.status == "AwaitingApproval"
    assert any(e.kind == "critic" and e.name == "action" for e in run.events)
    assert exporter.exported == []
