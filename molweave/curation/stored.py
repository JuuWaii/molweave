"""Read one stored provider version. Never infer missing fields from a different one."""

from __future__ import annotations

import json
from hashlib import sha256

from molweave.literature.online import UPSTREAMS
from molweave.literature.stored import stored_sources

from ._fields import FIELDS, validate

ORIGIN = ("index", "source", "mode", "searched_at", "fields")


def _partial(fields):
    safe = validate(fields, partial=True)
    # Partial legacy records must not acquire the new-entry default journal type.
    if not fields["document_type"]:
        safe["document_type"] = ""
    return safe


def view(reference, original):
    if not original["doi"]:
        raise ValueError("查看已存来源需要原始 DOI。无 DOI 的条目仍可手工校补。")
    result = stored_sources(reference)
    if result["doi"] != original["doi"] or result["reference_id"] != reference["id"]:
        raise ValueError("来源与当前候选不一致，未生成校补底稿。")
    result["original"] = _partial(result["original"])
    for option in result["options"]:
        # Use exactly the same field rules as the editor, including for historical data.
        fields = option["fields"]
        safe = _partial(fields)
        if option["usable"]:
            try:
                valid = validate(fields) == fields and safe["doi"] == original["doi"]
            except ValueError:
                valid = False
            if not valid:
                option["usable"] = False
                option["warnings"].append("来源字段未通过校补检查。请逐项核对原文后手工录入。")
        option["fields"] = safe
        option["differences"] = [k for k in FIELDS if safe[k] != result["original"][k]]
    return result


def _digest(version):
    data = json.dumps(
        {k: version[k] for k in ORIGIN},
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    return sha256(data.encode()).hexdigest()


def apply_stored(row, snapshot, index):
    """Record only a public projection and the actual changes, not the capability or raw response."""
    option = next((opt for opt in snapshot["options"] if opt["index"] == index), None)
    if not option or not option["usable"]:
        raise ValueError("该来源缺少必要信息或不可带入，请核对后选择完整版本或手工校补。")
    copy = row["curation"]
    if (
        copy["reference_id"] != snapshot["reference_id"]
        or copy["original"]["doi"] != snapshot["original"]["doi"]
        or row["doi"] != option["fields"]["doi"]
        or copy["options"]
    ):
        raise ValueError("已存版本与当前原题录不一致，请重新查看。")
    version = {k: option[k] for k in ORIGIN}
    version["source_sha256"] = _digest(version)
    version["changed_fields"] = [k for k in FIELDS if row[k] != version["fields"][k]]
    copy["original"] = snapshot["original"]
    copy["stored_source"] = version
    row["sources"] = [version["source"], "manual"]
    return option["warnings"]


def check_stored(row):
    """A saved copy is self-contained, including after a later search or change of plan."""
    version = row.get("curation", {}).get("stored_source")
    if version is None:
        return
    try:
        valid = (
            version.keys() == {*ORIGIN, "source_sha256", "changed_fields"}
            and version["source"] in UPSTREAMS
            and row["sources"] == [version["source"], "manual"]
            and version["source_sha256"] == _digest(version)
            and validate(version["fields"]) == version["fields"]
            and version["fields"]["doi"] == row["doi"] == row["curation"]["original"]["doi"]
            and version["changed_fields"] == [k for k in FIELDS if row[k] != version["fields"][k]]
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        valid = False
    if not valid:
        raise ValueError("普通书目的来源版本或修改记录不一致，请撤回该副本并重新校补。")
