"""Safe in-memory ZIP export for validated NOVA project manifests.

The archive is returned directly to the authenticated owner. No project files
are written to the cloud host and no code is executed during export.
"""
from io import BytesIO
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from nova_cloud.workspace_store import get_project
from nova_cloud.workspaces import validate_project_bundle


def build_project_archive(owner_sub: str, project_id: str) -> tuple[str, bytes]:
    project = get_project(owner_sub, project_id)
    validated = validate_project_bundle({
        "project_name": project["project_name"],
        "files": project["files"],
    })

    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for item in validated["files"]:
            info = ZipInfo(item["path"])
            info.compress_type = ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            info.flag_bits |= 0x800
            archive.writestr(info, item["content"].encode("utf-8"))

    return f'{validated["project_name"]}.zip', buffer.getvalue()
