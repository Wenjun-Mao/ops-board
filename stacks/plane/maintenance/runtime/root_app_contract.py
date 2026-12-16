"""Bounded PURE Root application-stage admission, never lifecycle permission.

Contract decision (new-file lease; no existing ADR changed):
RootFamily binds completed jobs; RootStartup admits only unchanged exited apps.
New Created apps therefore require a distinct named phase model, not a weakened
RootFamily, invented job history, or a runner-specific tolerance. Bind exactly
RootStageTransition.admit_prestart's active 4-app result and actual native rows.
Admit each existing INFRA first start with same IDs/images and explicit intent,
then external infrastructure readiness/prewriter seals, then the new migrator
running alone, then its genuine completion, then an independent operator-supplied
native preservation gate, then one explicit first
start per role. Retain raw statics after EACH first start. Only that role's
OomKillDisable false/None initialization may differ on existing INFRA. Selected
Created apps additionally admit exact root_app_initialization defaults from a
frozen reviewed Engine/source-owned network context; never normalize DNS globally.

The gate is an ATTESTATION, not authenticated native proof. Its preserved_rows
field is the caller's empty database.preserved_rows result; all prior rows,
roles, sequences, ledger and dynamic row-change review remain caller-owned.
This module does not manufacture comparisons or interpret dynamic row changes.
Locks, runtime file SHAs, dotenv seals, outside inventory, health/readiness,
native evidence and owner acceptance remain external. All permissions are false.

All thirteen start cold, nine new apps Created. Unselected cold INFRA state stays
exact. Started INFRA keeps its actual new StartedAt/PID and observed FinishedAt;
native restart may retain the prior stop or reset it to an unset encoding. The
source stop is archived independently. Only typed nonempty Health probes may
progress thereafter; health is not readiness proof. A separate operator gate
binds all four histories and fresh database/cache/index prewriter attestations.
It is a declared proof boundary, not a native runner or a RootFamily guard.
Only the final record exposes a RootFamily-shaped capture; intermediate Created
cohorts never invoke RootFamily or Family and cannot masquerade as final captures.
Private immutable records hide secrets in repr; detached reviews are sensitive.

Entrypoint: admit_app_prestart(transition, prestart, actual_native_rows).
Start each INFRA_ORDER role via <role>-running, expected_starting_roles=[role],
and explicit start_intent binding role, container_id, image_id, prior_started_at,
prior_finished_at and automatic_retry=False. infrastructure-ready then requires
[] and readiness_gate. Use record.advance(actual_rows, phase="migrator-running",
expected_starting_roles=["migrator"]), then migrator-completed with [].
preservation-admitted requires [] plus preservation_gate; every subsequent
<role>-running requires exactly [role] in START_ORDER. Retain each returned
record separately. Only proxy-running's review contains final_capture, using
the actual creation sources and historical per-role paths, never a restamped
source-only contract. An operator must independently recheck all external seals.

Named extension: infrastructure-ready.admit_genuine_fast_completion accepts a
real Created->Exited zero job with exact driver start intent and real timestamps
after readiness, without a synthetic Running frame. The native driver checks
exclusive fsynced intent bytes; this pure module binds them, not authenticates IO.
Ordinary advance remains strict and still requires observed Running. No other
role or later phase can use this exception; native qualification remains pending.

readiness_gate contains kind="operator-reviewed-infrastructure-ready",
infrastructure={role: {id, image, StartedAt, FinishedAt, Pid}} for exactly INFRA,
role_readiness={role: True}, prewriter_seals={database/cache/index:
{passed: True, evidence_ref: <external record>}}, observed_at=<real UTC later than
all four starts>, and a nonempty evidence_ref. The gate is recorded, never
authenticated or produced here. Migrator StartedAt must follow observed_at.

Effective source graph support is delegated to the shared effective_declaration
contract and checked before any phase record is admitted. Unsupported source
graphs fail closed; this module supplies no caller-specific projection bypass.
An effective/authored graph difference is explicitly marked as requiring a
persistent source contract; this does not bypass RootRecreation's earlier
fail-closed creation boundary or claim current authored-source convergence.
"""

import copy
from dataclasses import dataclass, field
import json

from configuration import APPS, BACKENDS
from family import INFRA
import root_family as R
import root_stage_contract as S
import root_app_contract_helpers as H
import root_app_initialization as I

BACKEND_ID = "sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad"
START_ORDER = ("api", "live", "web", "space", "admin", "worker", "beat-worker", "proxy")
INFRA_ORDER = tuple(INFRA)
APP_PHASES = tuple(role + "-running" for role in START_ORDER)
INFRA_PHASES = tuple(role + "-running" for role in INFRA_ORDER)
PHASES = ("prestart",) + INFRA_PHASES + (
    "infrastructure-ready", "migrator-running", "migrator-completed", "preservation-admitted") + APP_PHASES
PHASE_STARTS = {phase: (phase.removesuffix("-running"),) if phase.endswith("-running") else () for phase in PHASES}
GATE_FLAGS = {"prior_rows_preserved", "roles_preserved", "sequences_preserved",
              "migration_ledger_preserved", "dynamic_row_changes_reviewed"}


def _preservation(gate, data):
    R.require(type(gate) is dict and set(gate) == GATE_FLAGS | {
        "kind", "migrator_id", "job_timestamps", "preserved_rows", "evidence_ref"},
        "Explicit native preservation gate required")
    R.require(gate["kind"] == "operator-reviewed-native-preservation"
              and all(gate[key] is True for key in GATE_FLAGS)
              and type(gate["preserved_rows"]) is dict and not gate["preserved_rows"]
              and type(gate["evidence_ref"]) is str and bool(gate["evidence_ref"].strip()),
              "Native preservation or explicit dynamic-row review is pending/failed")
    R.require(gate["migrator_id"] == data["raw"]["migrator"]["Id"], "Preservation binds wrong job identity")
    H.same(gate["job_timestamps"], data["job_history"], "Preservation binds wrong genuine job history")


@dataclass(frozen=True)
class RootAppPhase:
    """Immutable readback transition; no IO or lifecycle methods."""

    _payload: str = field(repr=False)

    def review(self):
        data = json.loads(self._payload)
        result = {"kind": "reviewed-root-application-phase", "stage_id": "4-app", "phase": data["phase"],
                  "expected_starting_roles": list(PHASE_STARTS[data["phase"]]),
                  "started_roles": data["started_roles"], "raw_statics": data["statics"],
                  "states": {role: row["State"] for role, row in data["raw"].items()},
                  "default_initializations": data["initializations"], "job_history": data["job_history"],
                  "archived_migrator": data["prestart"]["archived_migrator"],
                  "native_preservation_gate": data["gate"], "native_proof_authenticated": False,
                  "infrastructure_history": data["infrastructure_history"],
                  "infrastructure_start_intents": data["infrastructure_start_intents"],
                  "infrastructure_readiness_gate": data["readiness_gate"],
                  "effective_source_matches_authored": data["source_matches_authored"],
                  "persistent_source_contract_required": not data["source_matches_authored"],
                  "permission_to_start": False, "permission_to_resume": False,
                  "permission_to_resume_writers": False, "owner_acceptance_pending": True,
                  "next_root_capture_required": "final_capture" not in data}
        if "final_capture" in data:
            result["final_capture"] = data["final_capture"]
        if "fast_completion_start_intent" in data:
            result["job_completion_admission"] = "genuine-created-to-exited"
            result["fast_completion_start_intent"] = data["fast_completion_start_intent"]
        return result

    @H.guarded
    def admit_genuine_fast_completion(self, containers, *, start_intent):
        """Separate named first-attempt admission; never weaken advance order."""
        data = json.loads(self._payload)
        R.require(data["phase"] == "infrastructure-ready" and data["job_history"] is None
                  and data["started_roles"] == list(INFRA_ORDER), "Fast job admission belongs only before the real job")
        values = H.owned(containers, data["transition"]["review"]["role_config_files"])
        for role, actual in values.items():
            prior = data["raw"][role]
            expected, observed = copy.deepcopy(data["statics"][role]), H.raw_static(actual)
            if role == "migrator":
                expected, changes = I.first_start(expected, observed, actual, role=role,
                    phase="genuine-created-to-exited", context=data.get("initialization_context"))
                data["initializations"].extend(changes)
                before = expected["HostConfig"].get("OomKillDisable", "missing")
                after = observed["HostConfig"].get("OomKillDisable", "missing")
                if (before is False and after is None) or (before is None and after is False):
                    expected["HostConfig"]["OomKillDisable"] = after
                    data["initializations"].append({"phase": "genuine-created-to-exited", "role": role,
                        "field": "OomKillDisable", "before": before, "after": after})
            H.same(observed, expected, "Fast job raw static native contract changed")
            if role == "migrator":
                H.genuine_created_completion(actual, prior, start_intent, data["readiness_gate"])
            elif role in INFRA:
                H.state(actual, "running", retained_finish=prior["State"]["FinishedAt"])
                H.state_progress(actual["State"], prior["State"])
            else:
                H.state(actual, "created")
                H.same(actual["State"], prior["State"], "Fast job cannot change an unstarted application")
        data["job_history"] = {key: values["migrator"]["State"][key] for key in ["StartedAt", "FinishedAt"]}
        data["fast_completion_start_intent"] = copy.deepcopy(start_intent)
        data["started_roles"].append("migrator")
        data["raw"] = copy.deepcopy(values)
        data["statics"] = {role: H.raw_static(row) for role, row in values.items()}
        data["phase"] = "migrator-completed"
        return RootAppPhase(R.frozen(data))

    @H.guarded
    def advance(self, containers, *, phase, expected_starting_roles, preservation_gate=None,
                start_intent=None, readiness_gate=None):
        """Validate the immediate next named phase and return a new frozen record.

        expected_starting_roles must be an explicit tuple/list, empty at job
        completion and preservation. No skips, repeats, bulk starts or retries.
        Each app start requires a native running readback before the next phase.
        """
        data = json.loads(self._payload)
        index = PHASES.index(data["phase"]) + 1
        R.require(index < len(PHASES) and type(phase) is str and phase == PHASES[index],
                  "Application phase order differs; no skips or repeats")
        starts = PHASE_STARTS[phase]
        R.require(type(expected_starting_roles) in {list, tuple} and tuple(expected_starting_roles) == starts,
                  "Explicit starting roles must exactly match the named phase")
        R.require((preservation_gate is not None) == (phase == "preservation-admitted"),
                  "Native preservation gate belongs only to its separate admission phase")
        R.require((start_intent is not None) == (phase in INFRA_PHASES), "INFRA first start requires its explicit intent only")
        R.require((readiness_gate is not None) == (phase == "infrastructure-ready"),
                  "Infrastructure readiness gate belongs only to its separate phase")
        provenance = data["transition"]["review"]["role_config_files"]
        values = H.owned(containers, provenance)
        for role, actual in values.items():
            prior = data["raw"][role]
            expected = copy.deepcopy(data["statics"][role])
            observed = H.raw_static(actual)
            if role in starts:
                if role not in INFRA:
                    expected, changes = I.first_start(expected, observed, actual, role=role,
                        phase=phase, context=data.get("initialization_context"))
                    data["initializations"].extend(changes)
                before = expected["HostConfig"].get("OomKillDisable", "missing")
                after = observed["HostConfig"].get("OomKillDisable", "missing")
                if (before is False and after is None) or (before is None and after is False):
                    expected["HostConfig"]["OomKillDisable"] = after
                    data["initializations"].append({"phase": phase, "role": role,
                        "field": "OomKillDisable", "before": before, "after": after})
            H.same(observed, expected, "Raw runtime/static contract drift beyond named first-start OOM initialization")
            if role in INFRA:
                if role in starts:
                    H.infrastructure_start(actual, prior, start_intent)
                    data["infrastructure_history"][role] = {"source_state": copy.deepcopy(prior["State"]),
                        "started_state": copy.deepcopy(actual["State"])}
                    data["infrastructure_start_intents"][role] = copy.deepcopy(start_intent)
                elif role in data["started_roles"]:
                    H.state(actual, "running", retained_finish=prior["State"]["FinishedAt"])
                    H.state_progress(actual["State"], prior["State"])
                else:
                    H.same(actual["State"], prior["State"], "Unselected infrastructure state/history differs")
                    H.same(actual["RestartCount"], prior["RestartCount"], "Untouched infrastructure retries differ")
                continue
            if role == "migrator" and (phase == "migrator-completed" or data["job_history"] is not None):
                H.state(actual, "exited")
                H.state_progress(actual["State"], prior["State"], completion=phase == "migrator-completed")
                R.require(actual["HostConfig"]["RestartPolicy"] == {"Name": "no", "MaximumRetryCount": 0},
                          "New migrator must never retry")
                R.require(actual["State"]["StartedAt"] == prior["State"]["StartedAt"],
                          "New job completion must retain its observed genuine start")
                history = {key: actual["State"][key] for key in ["StartedAt", "FinishedAt"]}
                if data["job_history"] is not None:
                    H.same(actual["State"], prior["State"], "Genuine completed job state/history changed")
                    H.same(history, data["job_history"], "Genuine completed job history changed")
                data["job_history"] = history
            elif role in starts or role in data["started_roles"]:
                H.state(actual, "running")
                if role in starts:
                    H.state_progress(actual["State"], prior["State"], first_start=True)
                    if role == "migrator":
                        R.require(data["readiness_gate"] is not None and H.utc(actual["State"]["StartedAt"]) >
                                  H.utc(data["readiness_gate"]["observed_at"]), "Job must start after explicit fresh readiness gate")
                    else:
                        R.require(data["job_history"] is not None, "Application start lacks completed job history")
                        earlier = [H.utc(data['job_history']['FinishedAt'])] + [
                            H.utc(data['raw'][name]['State']['StartedAt'])
                            for name in data['started_roles'] if name in START_ORDER]
                        R.require(H.utc(actual['State']['StartedAt']) > max(earlier),
                                  'Application start must follow job completion and previously admitted starts')
                if role not in starts:
                    H.state_progress(actual["State"], prior["State"])
            else:
                H.state(actual, "created")
                H.same(actual["State"], prior["State"], "Unstarted application must remain exactly Created")
        if phase == "preservation-admitted":
            _preservation(preservation_gate, data)
            data["gate"] = copy.deepcopy(preservation_gate)
        if phase == "infrastructure-ready":
            H.readiness(readiness_gate, values)
            data["readiness_gate"] = copy.deepcopy(readiness_gate)
        if phase in APP_PHASES:
            R.require(data["gate"] is not None and data["job_history"] is not None,
                      "Applications require genuine job completion AND native preservation")
        data["started_roles"].extend(starts)
        data["raw"] = copy.deepcopy(values)
        data["statics"] = {role: H.raw_static(row) for role, row in values.items()}
        data["phase"] = phase
        if phase == PHASES[-1]:
            R.require(set(data["started_roles"]) == R.ROLES, "Final thirteen-role cohort is incomplete")
            data["final_capture"] = H.final_capture(data["transition"], values)
        return RootAppPhase(R.frozen(data))


@H.guarded
def admit_app_prestart(transition, prestart, containers, *, initialization_context=None):
    """Bind EXACT active 4-app admission to actual never-started native rows.

    This is not evidence authentication. Supply the previously reviewed frozen
    transition and its complete admit_prestart result, not a hand-built subset.
    No source resolver, native inspection or RootFamily lifecycle is invoked.
    """
    R.require(type(transition) is S.RootStageTransition and type(prestart) is dict,
              "Exact RootStageTransition and prestart admission required")
    data = json.loads(transition._payload)
    review = data["review"]
    R.require(review["stage_id"] == "4-app" and set(review["target_services"]) == APPS
              and set(review["target_images"]) == APPS
              and len(review["target_services"]) == 9, "Only exact active 4-app stage is admitted")
    for role in APPS:
        target = review["target_images"][role]
        R.require(target["id"] == review["config"]["services"][role]["image"],
                  "Target immutable version differs")
        if role in BACKENDS:
            R.require(target["id"] == BACKEND_ID, "All four derived backend roles require exact approved SHA")
        else:
            expected = "makeplane/plane-" + {"web": "frontend"}.get(role, role) + ":v1.4.2"
            R.require(target["reference"] == expected, "All nine targets require the exact v1.4.2 cohort")
    values = H.owned(containers, review["role_config_files"])
    effective = H.effective_declaration(review)  # Refuse unrepresentable graphs before any first start.
    if initialization_context is not None:
        I.validate_context(initialization_context, effective)
    replay = H.prestart_result(data, containers, prestart["recreations"])
    H.same(prestart, replay, "Not the exact active4-app RootStageTransition.admit_prestart result")
    for role in INFRA:
        R.require(type(values[role]["RestartCount"]) is int and values[role]["RestartCount"] == 0,
                  "Existing infrastructure must have no prior retries")
        R.require(H.utc(values[role]["State"]["FinishedAt"]) >= H.utc(values[role]["State"]["StartedAt"]),
                  "Existing infrastructure requires real clean source stop history")
    payload = {"phase": "prestart", "transition": data, "prestart": copy.deepcopy(prestart),
               "raw": copy.deepcopy(values), "statics": {role: H.raw_static(row) for role, row in values.items()},
               "started_roles": [], "initializations": [], "job_history": None, "gate": None,
               "readiness_gate": None, "infrastructure_history": {}, "infrastructure_start_intents": {},
               "initialization_context": copy.deepcopy(initialization_context)}
    payload["source_matches_authored"] = R.frozen(effective) == R.frozen(review["declared"])
    return RootAppPhase(R.frozen(payload))
