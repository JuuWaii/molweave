"""Read-only local G09 return. Four bounded raw parts, no multipart or upload cache."""

from . import path_g09_report
from ._path_upload import Delivery
from .compute._g09_path import MAX_LOG

PREVIEW = "/api/path-g09/preview"
DOWNLOAD = "/api/path-g09/download"
UPLOADS = (PREVIEW, DOWNLOAD)
ACTIONS = ("/api/path-g09/revoke",)
MAX_BYTES = 1024
UPLOAD_SECONDS = 30
SCOPE = ("path-g09",)
INVALID = "请仅提交同一份末态频率原包和三份完整标准输出，并单独确认本次本机核对。"
DELIVERY = Delivery(SCOPE, "path-g09-return", (3,), MAX_LOG, "日志", INVALID, "MW-path-G09.zip")
MAX_UPLOAD = DELIVERY.maximum


def register(app, previews, error, busy):
    DELIVERY.register(app, previews, error, busy, UPLOADS, path_g09_report, UPLOAD_SECONDS)
