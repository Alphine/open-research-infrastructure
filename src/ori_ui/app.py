"""The page. Run it with ``python -m ori_ui``; it needs the ``ui`` extra."""

import streamlit as st

from ori_ui.data import (
    Outcome,
    as_table,
    compare_args,
    recommend,
    record_args,
    run_ori,
    simulate_args,
)


def _error(outcome: Outcome) -> None:
    st.error(outcome.stderr or f"ori exited with code {outcome.code}")
    if "no quota set" in outcome.stderr:
        st.caption("Set the quota once for this competition, then press Simulate again:")
        st.code(
            "ori kaggle quota set --competition NAME --daily 5 --total 50 "
            "--ends-at 2027-01-31T12:00:00+07:00 --kaggle-dir ori-kaggle",
            language="bash",
        )


def _validation_card(result: dict[str, object]) -> None:
    st.markdown("##### Validation")
    validation = result.get("validation")
    issues = validation.get("issues", []) if isinstance(validation, dict) else []
    if result.get("valid"):
        st.success("The file satisfies the contract and the sample's IDs.")
    else:
        st.error("The file is not valid.")
    if issues:
        st.dataframe(issues, use_container_width=True)


def _rank_card(rank: object) -> None:
    st.markdown("##### Estimated rank")
    if not isinstance(rank, dict):
        st.info("Give a leaderboard CSV and a score to see an estimate.")
        return
    st.metric(
        "Rank", f"{rank['rank']} of {rank['of']}", f"top {rank['percentile']}%", delta_color="off"
    )
    st.caption(str(rank["caveat"]))


def _quota_card(result: dict[str, object]) -> None:
    st.markdown("##### Quota")
    quota = result.get("quota")
    if not isinstance(quota, dict):
        st.info("Give a competition name to see the quota.")
        return
    left, right = st.columns(2)
    left.metric("Today", quota["remaining_today"])
    right.metric(
        "Total",
        "no limit" if quota["remaining_total"] is None else quota["remaining_total"],
    )
    st.write(
        f"Resets at {quota['resets_at']}. "
        f"Suggestion (pacing only): {quota['suggested_today']} today."
    )
    reasons = result.get("reasons")
    for reason in reasons if isinstance(reasons, list) else []:
        st.warning(str(reason))


def _advice_card(result: dict[str, object]) -> None:
    st.subheader("What to do next")
    show = {"error": st.error, "warning": st.warning, "info": st.info, "success": st.success}
    for item in recommend(result):
        show[item.level](item.text)


def main() -> None:
    st.set_page_config(page_title="ORI - Kaggle", page_icon=":material/fact_check:", layout="wide")
    st.title("ORI: dry run before you submit")
    st.caption("Everything runs on this computer. ORI never contacts Kaggle.")
    with st.sidebar, st.form("simulate"):
        st.markdown("**Files**")
        file = st.text_input("Submission CSV", help="The file you plan to upload.")
        sample = st.text_input("Sample submission CSV", help="The competition's sample file.")
        contract = st.text_input("Contract (YAML)", help="Rules the file must satisfy.")
        st.markdown("**Score and leaderboard** (optional)")
        board = st.text_input("Leaderboard CSV", help="Needs Rank, TeamName and Score columns.")
        score = st.text_input("Your score")
        direction = st.selectbox("Better score is", ["higher", "lower"])
        st.markdown("**Quota** (optional)")
        competition = st.text_input("Competition name")
        kaggle_dir = st.text_input("Quota folder", value="ori-kaggle")
        runs_dir = st.text_input("Runs folder", value="ori-runs")
        go = st.form_submit_button("Simulate", type="primary", use_container_width=True)
        st.caption("Press Simulate once: every box is read together.")

    if go:
        if not (file and sample and contract):
            st.warning("Fill in the submission, the sample and the contract.")
        else:
            outcome = run_ori(
                simulate_args(
                    file=file, sample=sample, contract=contract, competition=competition or None,
                    board=board or None, score=score or None, direction=direction,
                    kaggle_dir=kaggle_dir,
                )
            )  # fmt: skip
            st.session_state["simulation"] = outcome
            # What was simulated, so that "record" cannot name another file after the boxes change.
            st.session_state["simulated"] = {
                "competition": competition, "file": file, "score": score, "kaggle_dir": kaggle_dir,
            }  # fmt: skip
    shown = st.session_state.get("simulation")
    if isinstance(shown, Outcome):
        if shown.document is None:
            _error(shown)
        else:
            result = shown.document
            if result.get("ready"):
                st.success("Ready to submit", icon=":material/check_circle:")
            else:
                st.error("Not ready to submit", icon=":material/cancel:")
            _advice_card(result)
            columns = st.columns(3, border=True)
            with columns[0]:
                _validation_card(result)
            with columns[1]:
                _rank_card(result.get("rank"))
            with columns[2]:
                _quota_card(result)
            simulated = st.session_state.get("simulated", {})
            if (
                simulated.get("competition")
                and result.get("ready")
                and st.button("I submitted this file: record it")
            ):
                recorded = run_ori(
                    record_args(
                        competition=simulated["competition"],
                        file=simulated["file"],
                        score=simulated["score"] or None,
                        kaggle_dir=simulated["kaggle_dir"],
                    )
                )
                if recorded.ok:
                    st.success("Recorded.")
                else:
                    _error(recorded)

    st.subheader("Run history")
    history = run_ori(compare_args(runs_dir))
    if history.document is None:
        _error(history)
    else:
        rows = as_table(history.document)
        if rows:
            st.dataframe(rows, use_container_width=True)
        else:
            st.info("No runs yet.")
        st.caption(
            "Self-reported values. ORI does not check that runs used the same data or metric."
        )


main()
