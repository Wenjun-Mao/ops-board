"""Read-only proof for explicitly approved reuse of an existing Root session.

Never creates users, sessions or keys, installs cookies, or signs into live.
The browser caller preserves/restores its localhost cookies and source security
attributes. A copied session is not evidence of fresh password-login acceptance.
"""

import hashlib
from pathlib import Path

from common import MaintenanceError, write_json
from family import load
import root_checkpoint


def binding(record, origin, expected):
    """Validate the specific existing credential and approved destination only."""
    try:
        allowed = {"http://localhost:" + str(p) for p in range(18100, 18113)}
        if (record["sourceOrigin"] != "http://hp-15:8082" or type(record["allowedOrigins"]) is not list
                or not record["allowedOrigins"] or any(type(o) is not str or o not in allowed for o in record["allowedOrigins"])
                or origin not in record["allowedOrigins"] or origin not in allowed):
            raise MaintenanceError("Session destination is outside scoped approval")
        cookies = record["cookies"]
        if (type(cookies) is not list or len(cookies) != 2 or {c["name"] for c in cookies} != {"session-id", "csrftoken"}
                or any(c["domain"] != "hp-15" or c["path"] != "/" or c["secure"] is not False
                       or "partitionKey" in c or c.get("sameParty", False) is not False for c in cookies)):
            raise MaintenanceError("Source cookie scope/protections differ")
        session = next(c for c in cookies if c["name"] == "session-id")
        key = session["value"]
        if (session["httpOnly"] is not True or type(key) is not str or not key or "\x00" in key
                or expected["cookie_name"] != "session-id" or expected["native_exists_and_matches"] is not True
                or hashlib.sha256(key.encode()).hexdigest() != expected["session_sha256"]):
            raise MaintenanceError("Existing session differs from the exact Root checkpoint binding")
        return key, expected["user_id"]
    except (KeyError, TypeError, StopIteration):
        raise MaintenanceError("Incomplete scoped session reuse record") from None


def prove(family, checkpoint, record, *, origin):
    """Corroborate the same restored session/user before a browser uses it."""
    checkpoint = Path(checkpoint).resolve()
    _, index = root_checkpoint.approved_source(family, checkpoint)
    if not family.project.startswith("ops-board-rehearsal-"):
        raise MaintenanceError("Session reuse proof is only for isolated restored copies")
    config = family.config()
    if config["services"]["api"]["environment"]["WEB_URL"] != origin:
        raise MaintenanceError("Session proof origin differs from the frozen actor")
    expected = load(checkpoint / "session-binding.json")
    key, user = binding(record, origin, expected)
    script = ("import importlib,json,hmac; from django.conf import settings; from django.utils import timezone; "
              "from plane.db.models import User; m=importlib.import_module(settings.SESSION_ENGINE); "
              "store=m.SessionStore(session_key=" + repr(key) + "); data=store.load(); "
              "user=User.objects.filter(id=" + repr(user) + ").first(); "
              "print(json.dumps({'same_session_exists':store.exists(store.session_key),"
              "'same_existing_user':user is not None and str(data.get('_auth_user_id'))==str(user.id),"
              "'user_active':user is not None and user.is_active is True,"
              "'backend_configured':data.get('_auth_user_backend') in settings.AUTHENTICATION_BACKENDS,"
              "'auth_hash_matches':user is not None and hmac.compare_digest(data.get('_auth_user_hash',''),user.get_session_auth_hash()),"
              "'expiry_future':store.get_expiry_date()>timezone.now()}))")
    actual = family.shell(script)
    fields = {"same_session_exists", "same_existing_user", "user_active", "backend_configured", "auth_hash_matches", "expiry_future"}
    if set(actual) != fields or any(actual[field] is not True for field in fields):
        raise MaintenanceError("Restored existing-session authentication proof failed; no credential manufacture")
    proof = {"origin": origin, "source_foundation_sha256": index["foundation_manifest_sha256"],
             "session_sha256": expected["session_sha256"], "user_id": user, "native": actual,
             "new_session_created": False, "fresh_password_login_proved": False}
    write_json(family.folder / "existing-session-proof.json", proof)
    family.check_outside()
    return proof
