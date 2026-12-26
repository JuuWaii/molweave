"""Mutations of portable checks only. No server, engine or web access."""

import runpy
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest

HERE = Path(__file__).parent


@pytest.fixture
def distance(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    return runpy.run_path(str(HERE / "xtb_distance.py"))


def test_distance_requires_rigid_translation(distance):
    # Keep the O-O separation and recompute all hashes after disrupting one H atom.
    def xyz(d, shift=0):
        return (
            "6\nTest\nO 0 0 0\nH 0.9572 0 0\nH -0.239 0.927 0\n"
            f"O {d} 0 0\nH {d + 0.586} 0.757 {shift}\nH {d + 0.586} -0.757 0\n"
        )

    original = xyz(2.9)
    lengths = [2.6, 2.9, 3.2]
    frames = [xyz(d) for d in lengths]
    view = {
        "preview_frames": frames,
        "source_sha256": sha256(original.encode()).hexdigest(),
        "scan": distance["SCAN"],
        "initial_distance_angstrom": 2.9,
        "distances_angstrom": lengths,
        "sha256": sha256("".join(frames).encode()).hexdigest(),
    }
    check = distance["check_geometry"]
    check(view, original)
    with pytest.raises(AssertionError):
        check(dict(view, distances_angstrom=lengths[::-1]), original)
    frames[0] = xyz(2.6, 0.01)
    with pytest.raises(AssertionError):
        check(dict(view, sha256=sha256("".join(frames).encode()).hexdigest()), original)


def test_total_energy_reference_and_units(distance):
    points = distance["REFERENCE"]
    minimum = min(e for _, e, _ in points)
    rows = [
        {
            "distance_angstrom": d,
            "energy_eh": e,
            "max_force_eh_bohr": g,
            "relative_kj_mol": (e - minimum) * 2625.49964,
        }
        for d, e, g in points
    ]
    batch = {
        "frame_count": 3,
        "success_count": 3,
        "status": "success",
        "complete": True,
        "frames": rows,
        "distances_angstrom": [d for d, _, _ in points],
        "lowest_frame": 2,
    }
    check = distance["check_points"]
    check(batch)
    for field, value in (
        ("energy_eh", 0),
        ("relative_kj_mol", 0),
        ("distance_angstrom", 2.9),
        ("max_force_eh_bohr", 0),
    ):
        altered = [{**rows[0], field: value}, *rows[1:]]
        with pytest.raises(AssertionError):
            check(dict(batch, frames=altered))


def test_issn_is_a_filter():
    check = runpy.run_path(str(HERE / "project_guards.py"))["check_journal_url"]
    number = "2041-1723"
    for keyword_only in (False, True):
        params = {"filter": "type:journal-article", "query.title": number}
        if not keyword_only:
            params["filter"] += ",issn:" + number
        expr = number if keyword_only else f'bibjson.journal.issns:"{number}" AND water'
        for query in (
            {
                "source": "crossref",
                "params": params,
                "url": "https://api.crossref.org/works?" + urlencode(params),
            },
            {
                "source": "doaj",
                "params": {"expression": expr},
                "url": "https://doaj.org/api/search/articles/" + quote(expr, safe=""),
            },
        ):
            if keyword_only:
                with pytest.raises(AssertionError):
                    check(query, number)
            else:
                check(query, number)


@pytest.mark.parametrize("changed", ["source.issn_l", "locations.source.issn", "search"])
def test_openalex_uses_the_primary_journal_issn(changed):
    check = runpy.run_path(str(HERE / "project_guards.py"))["check_journal_url"]
    number = "2041-1723"
    for field in ("primary_location.source.issn", changed):
        params = {
            "filter": "is_retracted:false,primary_location.source.type:journal,type:article|review,"
            + field
            + ":"
            + number
        }
        query = {
            "source": "openalex",
            "params": params,
            "url": "https://api.openalex.org/works?" + urlencode(params),
        }
        if field == changed:
            with pytest.raises(AssertionError):
                check(query, number)
        else:
            check(query, number)
