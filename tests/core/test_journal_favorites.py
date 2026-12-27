"""Explicit local ISSN shortcuts. All journal pages and credentials are synthetic."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi.testclient import TestClient

from molweave import __version__
from molweave import journal_favorites as jf
from molweave.literature import online
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.core import test_journal_lookup as alex
from tests.core.test_discovery import Desk
from tests.literature import test_crossref_journals as cr

peer = cr.wire
wire = alex.wire
LIST = "/journals/favorites/list"
ADD = "/journals/favorites/add"
REMOVE = "/journals/favorites/remove"
P, E = cr.P, cr.E
LOCAL = "1000-3290"
NAME = "Synthetic Electrode Letters"


def listing(desk, status=200):
    return desk.send(LIST, desk.plan, status)


def directory(desk, search=""):
    return desk.send("/journals/local", dict(desk.plan, name=search, with_favorites=True))


def lookup(desk, name, source="crossref", *, keyed=False):
    path = "/journals/" + ("crossref/" if source == "crossref" else "")
    args = dict(desk.plan, name=name, with_favorites=True, wait_seconds=10)
    if keyed:
        args["use_openalex_key"] = True
    preview = desk.send(path + "preview", args)
    if keyed:
        args["openalex_api_key"] = alex.KEY
    return desk.send(path + "lookup", dict(args, consent=True, preview_id=preview["preview_id"]))


def add(desk, book, result, i=0):
    options = result["favorites"]
    ref = options["options"][i]
    return dict(
        desk.plan,
        revision=book["revision"],
        result_id=options["result_id"],
        row_id=ref["row_id"],
        issn=ref["issn"],
    )


def remove(desk, book, code):
    return dict(desk.plan, issn=code, revision=book["revision"])


def test_explicit_only_reopens_in_another_project_and_random_port(service, tmp_path, monkeypatch):
    monkeypatch.setattr(online, "HTTPSConnection", lambda *_a, **_k: pytest.fail("offline"))
    d = Desk(service)
    original = d.read()
    file = tmp_path / jf.FILE
    before = listing(d)
    assert not file.exists() and before["items"] == [] and before["limit"] == 24
    result = directory(d)
    assert len(result["rows"]) == 64
    offers = result["favorites"]
    assert offers["expires_in"] == 600 and re.fullmatch("[a-zA-Z0-9_-]{32}", offers["result_id"])
    assert offers["options"] == [
        {"row_id": row["id"], "issn": code, "reason": ""}
        for row in result["rows"]
        for code in row["issns"]
    ]
    local = directory(d, "Acta Physica Sinica")
    assert listing(d) == before and not file.exists()
    chosen = add(d, before, local)
    saved = d.send(ADD, chosen)
    assert saved["items"] == [
        {
            "source": "local",
            "display_name": "物理学报",
            "issn": LOCAL,
            "editions": [],
            "saved_on": date.today().isoformat(),
            "version": __version__,
        }
    ]
    assert saved["revision"] != before["revision"] and d.read() == original
    if os.name != "nt":
        assert not file.stat().st_mode & 0o077
    raw = file.read_bytes()
    for forbidden in (
        d.project["id"],
        "Acta Physica Sinica",
        str(tmp_path),
        d.plan["plan_id"],
        chosen["result_id"],
        saved["revision"],
        d.state["token"],
        "private-fixture-name",
    ):
        assert forbidden.encode() not in raw
    assert not any(tmp_path.glob(".journals-*.tmp"))
    # Port changes, project changes, or new processes cannot reuse a stale write.
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:40162", client=("127.0.0.1", 4080)
    ) as c:
        state = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = state["token"]
        again = c.post(d.base + LIST, json=d.plan).json()
        assert again["items"] == saved["items"] and again["revision"] != saved["revision"]
        assert c.post(d.base + REMOVE, json=remove(d, saved, LOCAL)).status_code == 409
        assert c.post(d.base + ADD, json=dict(chosen, revision=again["revision"])).status_code == 409
        other = Desk((c, state))
        current = listing(other)
        assert current["items"] == saved["items"] and current["revision"] != again["revision"]
        other.send(REMOVE, remove(other, again, LOCAL), 409)
        assert raw == file.read_bytes()
        assert not other.send(REMOVE, remove(other, current, LOCAL))["items"]
    assert listing(d)["items"] == [] and d.read() == original


def test_crossref_versions_precise_snapshot_and_no_cross_project_side_effects(service, tmp_path, peer):
    d = Desk(service)
    b = listing(d)
    old = d.read()
    peer.body = cr.listing(
        cr.journal(
            NAME,
            [P, E, E],
            **cr.labels((P, "print"), (E, "electronic"), (E, "print")),
        )
    )
    result = lookup(d, "Synthetic Search")
    assert not (tmp_path / jf.FILE).exists()
    saved = d.send(ADD, add(d, b, result, 1))
    assert saved["items"][0] == {
        "issn": E,
        "display_name": NAME,
        "source": "crossref",
        "editions": ["print", "electronic"],
        "saved_on": date.today().isoformat(),
        "version": __version__,
    }
    second = d.send(ADD, add(d, saved, result, 0))
    assert [i["issn"] for i in second["items"]] == [P, E]
    assert second["items"][0]["editions"] == ["print"]
    raw = (tmp_path / jf.FILE).read_bytes()
    assert b"Synthetic Search" not in raw and b"Example Press" not in raw
    assert d.read() == old and len(peer.calls) == 1
    contents = d.archive()
    assert all(
        not any(word in v for word in (NAME.encode(), b"Synthetic Search", raw, b"journal-favorites"))
        for v in contents.values()
    )
    assert len(peer.calls) == 1 and d.read() == old


def test_repeated_code_title_or_edition_is_never_merged(service, tmp_path, peer):
    d = Desk(service)
    peer.body = cr.one(cr.journal(NAME, [E], **cr.labels((E, "electronic"))))
    saved = d.send(ADD, add(d, listing(d), lookup(d, E)))
    first = (tmp_path / jf.FILE).read_bytes()
    for name, medium, expected in [
        (NAME, "electronic", "已在"),
        (NAME, "print", "版本"),
        ("Synthetic Other", "electronic", "刊名"),
    ]:
        peer.body = cr.one(cr.journal(name, [E], **cr.labels((E, medium))))
        result = lookup(d, E)
        assert expected in d.send(ADD, add(d, saved, result), 409)["error"]
        assert (tmp_path / jf.FILE).read_bytes() == first
    assert len(peer.calls) == 4


def test_known_local_alias_is_a_duplicate_but_inconsistent_directory_is_not_an_offer(service, peer):
    d = Desk(service)
    book = d.send(ADD, add(d, listing(d), directory(d, LOCAL)))
    peer.body = cr.one(cr.journal("Acta Physica Sinica", [LOCAL]))
    alias = lookup(d, LOCAL)
    assert not alias["favorites"]["options"][0]["reason"]
    assert "已在" in d.send(ADD, add(d, book, alias), 409)["error"]
    for title, codes in [
        ("Synthetic Other", [LOCAL]),
        ("Acta Physica Sinica", [P]),
        ("Acta Physica Sinica", [LOCAL, "0567-7351"]),
    ]:
        peer.body = cr.listing(cr.journal(title, codes))
        result = lookup(d, "Synthetic")
        assert result["favorites"]["options"]
        for i, option in enumerate(result["favorites"]["options"]):
            assert "目录" in option["reason"]
            d.send(ADD, add(d, book, result, i), 409)
    assert listing(d) == book


def test_openalex_conflict_and_duplicate_id_never_authorize_a_shared_code(
    service, wire, tmp_path, caplog
):
    d = Desk(service)
    book = listing(d)
    query = "Synthetic Index Query"
    page = lookup(d, query, "openalex", keyed=True)
    assert wire.calls[0][2]["Authorization"] == "Bearer " + alex.KEY
    options = page["favorites"]["options"]
    assert [(o["row_id"], o["issn"], bool(o["reason"])) for o in options] == [
        ("S1001", P, True),
        ("S1002", P, True),
        ("S1002", E, False),
    ]
    for i in (0, 1):
        d.send(ADD, add(d, book, page, i), 409)
    d.send(ADD, dict(add(d, book, page, 2), row_id="S1003"), 409)  # ISSN-L alone
    # The duplicate S1001 entries are hidden, but both still named P.
    raw = wire.catalog["results"]
    raw.append(dict(raw[0]))
    more = lookup(d, query, "openalex")
    assert more["favorites"]["options"][0]["reason"]
    d.send(ADD, add(d, book, more), 409)
    assert not more["favorites"]["options"][1]["reason"]
    saved = d.send(ADD, add(d, book, more, 1))
    assert saved["items"][0]["source"] == "openalex"
    assert saved["items"][0]["editions"] == []
    disk = (tmp_path / jf.FILE).read_text()
    assert all(
        w not in disk for w in (alex.KEY, query, "S1002", "alternate_titles", "https:", "plan_id")
    )
    assert alex.KEY not in caplog.text + str(page)
    assert len(wire.calls) == 2 and "Authorization" not in wire.calls[1][2]


def test_only_the_current_server_issued_row_is_usable_once(service, monkeypatch, tmp_path):
    d, other = Desk(service), Desk(service)
    clock = 1
    monkeypatch.setattr(jf, "time", type("Clock", (), {"monotonic": lambda: clock}))
    book = listing(d)
    x = add(d, book, directory(d, LOCAL))
    for k, v in (("row_id", "CR-1"), ("issn", E), ("result_id", "a" * 32), ("revision", "b" * 32)):
        d.send(ADD, {**x, k: v}, 409)
    other.send(ADD, dict(x, revision=listing(other)["revision"]), 409)
    for k, v in (("plan_id", "other"), ("plan_id", "xtb-gfn2")):
        d.send(ADD, {**x, k: v}, 409)
    clock += 600
    d.send(ADD, x, 409)
    x = add(d, book, directory(d, LOCAL))
    directory(d)
    d.send(ADD, x, 409)
    x = add(d, book, directory(d, LOCAL))
    d.send(alex.PREVIEW, dict(d.plan, name=NAME))
    d.send(ADD, x, 409)
    x = add(d, book, directory(d, LOCAL))
    store = Store(tmp_path)
    state = store.load(d.project["id"])
    state["updated_at"] = "2025-03-01T00:00:00+00:00"
    (tmp_path / state["id"] / "project.json").write_bytes(encode(state))
    d.send(ADD, dict(x, revision=listing(d)["revision"]), 409)
    assert not (tmp_path / jf.FILE).exists()
    x = add(d, listing(d), directory(d, LOCAL))
    after = d.send(ADD, x)
    d.send(ADD, x, 409)
    empty = d.send(REMOVE, remove(d, after, LOCAL))
    d.send(REMOVE, remove(d, after, LOCAL), 409)
    d.send(ADD, dict(x, revision=empty["revision"]), 409)
    assert listing(d) == empty


def test_only_approved_fields_can_arrive_from_browser(service, tmp_path, caplog):
    d = Desk(service)
    book = listing(d)
    x = add(d, book, directory(d, LOCAL))
    for key in (
        "display_name",
        "source",
        "url",
        "path",
        "year",
        "token",
        "editions",
        "openalex_api_key",
        "use_openalex_key",
        "project",
        "wait_seconds",
        "terms",
    ):
        error = d.send(ADD, {**x, key: "TEST-PRIVATE-FIELD"}, 422)
        assert "TEST-PRIVATE-FIELD" not in str(error)
    for key, v in (
        ("issn", "10003290"),
        ("issn", "0000-0000"),
        ("issn", "1000-3291"),
        ("issn", False),
        ("row_id", 1),
        ("row_id", LOCAL + " "),
        ("row_id", "CR-9"),
        ("revision", False),
        ("result_id", "a" * 31),
    ):
        d.send(ADD, {**x, key: v}, 422)
    for suffix, headers, status in (
        ("?plan=TEST-PRIVATE-FIELD", {}, 422),
        ("", {"Authorization": "TEST-PRIVATE-FIELD"}, 422),
        ("", {"Origin": "null"}, 403),
        ("", {"X-MolWeave-Token": "TEST-PRIVATE-FIELD"}, 403),
    ):
        r = d.client.post(d.base + ADD + suffix, headers=headers, json=x)
        assert r.status_code == status and "TEST-PRIVATE-FIELD" not in r.text
    bad = json.dumps(x)[:-1] + ',"issn":"' + LOCAL + '"}'
    for content, status in ((bad, 422), ("a" * 4097, 413), ("[]", 422)):
        r = d.client.post(d.base + ADD, content=content, headers={"Content-Type": "application/json"})
        assert r.status_code == status and "TEST-PRIVATE-FIELD" not in r.text
    assert listing(d) == book and not (tmp_path / jf.FILE).exists()


def test_capacity_and_order_apply_to_one_home(service):
    d = Desk(service)
    page = directory(d)
    book = listing(d)
    for i in range(24):
        book = d.send(ADD, add(d, book, page, i))
    assert [item["issn"] for item in book["items"]] == [
        o["issn"] for o in reversed(page["favorites"]["options"][:24])
    ]
    extra = add(d, book, page, 24)
    assert "24" in d.send(ADD, extra, 409)["error"]
    current = d.send(REMOVE, remove(d, book, book["items"][-1]["issn"]))
    current = d.send(ADD, dict(extra, revision=current["revision"]))
    assert len(current["items"]) == 24 and current["items"][0]["issn"] == extra["issn"]


def test_two_projects_cannot_overwrite_the_same_list_even_on_an_empty_home(service):
    desks = [Desk(service), Desk(service)]
    requests = [
        add(d, listing(d), directory(d, c)) for d, c in zip(desks, (LOCAL, "0567-7351"), strict=True)
    ]
    barrier = threading.Barrier(2)

    def save(n):
        d = desks[n]
        barrier.wait(timeout=5)
        return d.client.post(d.base + ADD, json=requests[n]).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(save, range(2))) == [200, 409]
    current = listing(desks[0])
    assert current["items"] == listing(desks[1])["items"] and len(current["items"]) == 1
    for d in desks:
        assert d.read()


def test_atomic_failure_preserves_snapshot_and_allows_retry(service, tmp_path, monkeypatch):
    d = Desk(service)
    book = d.send(ADD, add(d, listing(d), directory(d, LOCAL)))
    original = (tmp_path / jf.FILE).read_bytes()
    body = add(d, book, directory(d, "0567-7351"))

    def failed(*_):
        raise PermissionError(str(tmp_path))

    with monkeypatch.context() as m:
        m.setattr(jf.os, "replace", failed)
        e = d.send(ADD, body, 503)
        assert str(tmp_path) not in str(e)
        assert (tmp_path / jf.FILE).read_bytes() == original
        assert not any(tmp_path.glob(".journals-*.tmp"))
    assert listing(d) == book
    assert len(d.send(ADD, body)["items"]) == 2


@pytest.mark.parametrize(
    "damage",
    [
        "wrong-version",
        "unknown-field",
        "bad-date",
        "bad-checksum",
        "broken",
        "duplicate-key",
        "oversize",
        "private-url",
        "same-issn",
        "future-app",
        "edition",
        "issn",
        "binary",
        "empty",
    ],
)
def test_invalid_storage_cannot_be_replaced_or_leak_to_client(service, tmp_path, damage):
    d = Desk(service)
    book = d.send(ADD, add(d, listing(d), directory(d, LOCAL)))
    req = add(d, book, directory(d, "0567-7351"))
    path = tmp_path / jf.FILE
    doc = json.loads(path.read_bytes())
    del doc["sha256"]
    item = doc["items"][0]
    if damage == "wrong-version":
        doc["schema_version"] = 2
    elif damage == "unknown-field":
        item["path"] = "TEST-PRIVATE-FIELD"
    elif damage == "bad-date":
        item["saved_on"] = "2025-02-29"
    elif damage == "private-url":
        item["display_name"] = "https://example.invalid/TEST-PRIVATE-FIELD"
    elif damage == "same-issn":
        doc["items"] *= 2
    elif damage == "future-app":
        item["version"] = "0.9999.0"
    elif damage == "edition":
        item["editions"] = ["electronic"]
    elif damage == "issn":
        item["issn"] = "1000-3291"
    checksum = hashlib.sha256(encode(doc)).hexdigest()
    raw = encode(dict(doc, sha256=checksum))
    if damage == "bad-checksum":
        raw = raw.replace(checksum.encode(), b"0" * 64)
    if damage == "duplicate-key":
        raw = b'{"schema_version":1,' + raw[1:]
    raw = {
        "empty": b"",
        "oversize": b"." * 65537,
        "broken": b'{"TEST-PRIVATE-FIELD"',
        "binary": b"\xff",
    }.get(damage, raw)
    path.write_bytes(raw)
    for error in (listing(d, 503), d.send(ADD, req, 503), d.send(REMOVE, remove(d, book, LOCAL), 503)):
        assert "保留" in error["error"] and "TEST-PRIVATE-FIELD" not in str(error)
        assert str(tmp_path) not in str(error)
    assert path.read_bytes() == raw
    assert directory(d, LOCAL)["rows"][0]["display_name"] == "物理学报"
    assert path.read_bytes() == raw


@pytest.mark.parametrize("link", ["hard", "directory"] + (["symlink"] if os.name != "nt" else []))
def test_refuse_non_regular_favorite_storage(service, tmp_path, link):
    d = Desk(service)
    book = listing(d)
    page = directory(d, LOCAL)
    path = tmp_path / jf.FILE
    target = tmp_path / "target"
    target.write_text("TEST-PRIVATE-FIELD")
    if link == "directory":
        path.mkdir()
    elif link == "hard":
        os.link(target, path)
    else:
        path.symlink_to(target)
    listing(d, 503)
    d.send(ADD, add(d, book, page), 503)
    assert target.read_text() == "TEST-PRIVATE-FIELD"
    if link == "directory":
        assert path.is_dir()
    else:
        assert path.samefile(target) and path.is_symlink() == (link == "symlink")
