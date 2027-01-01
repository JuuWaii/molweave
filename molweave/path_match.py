"""Replay one or two path receipts against their exact, freshly reviewed minima ZIP."""

from . import path_match_report
from ._path_upload import Delivery
from ._report_zip import MIB

PREVIEW = "/api/path-match/preview"
DOWNLOAD = "/api/path-match/download"
UPLOADS = (PREVIEW, DOWNLOAD)
ACTIONS = ("/api/path-match/revoke",)
MAX_BYTES = 1024
UPLOAD_SECONDS = 30
SCOPE = ("path-match",)
INVALID = "请确认只在本机核对同一份末态频率原包和一或两份三点结果 ZIP。"
DELIVERY = Delivery(SCOPE, "path-match", (1, 2), 2 * MIB, "结果包", INVALID, "MW-path-match.zip")
MAX_UPLOAD = DELIVERY.maximum


def register(app, previews, error, busy):
    DELIVERY.register(app, previews, error, busy, UPLOADS, path_match_report, UPLOAD_SECONDS)
