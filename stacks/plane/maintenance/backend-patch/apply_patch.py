"""Apply one source-hash-bound upload metadata correction to the official backend."""

import ast
import hashlib
import json
from pathlib import Path
import sys

SOURCE_SHA256 = "29e9f89fb261d205f3dfdcf53ff09c000b4eb3570844f855b47bb1c330275183"
BEFORE = '''        name = sanitize_filename(request.data.get("name")) or "unnamed"
        type = request.data.get("type", False)
        size = int(request.data.get("size", settings.FILE_SIZE_LIMIT))
'''
AFTER = '''        raw_name = request.data.get("name")
        name = sanitize_filename(raw_name) or "unnamed"
        type = request.data.get("type", False)
        size = int(request.data.get("size", settings.FILE_SIZE_LIMIT))

        # Browsers may omit plain-text MIME metadata; retain the configured allowlist.
        if (
            isinstance(type, str)
            and type == ""
            and isinstance(raw_name, str)
            and raw_name == name
            and PurePosixPath(name).suffix.lower() == ".txt"
        ):
            type = "text/plain"
'''


def patch_text(source):
    if hashlib.sha256(source.encode()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Official attachment source differs from the reviewed immutable image")
    if source.count(BEFORE) != 1 or source.count("import uuid\n") != 1:
        raise ValueError("Expected upload correction anchors are not unique")
    result = source.replace("import uuid\n", "import uuid\nfrom pathlib import PurePosixPath\n", 1).replace(BEFORE, AFTER, 1)
    ast.parse(result)
    original, modified = ast.parse(source), ast.parse(result)
    old_class = next(n for n in original.body if isinstance(n, ast.ClassDef) and n.name == "IssueAttachmentV2Endpoint")
    new_class = next(n for n in modified.body if isinstance(n, ast.ClassDef) and n.name == old_class.name)
    old_post = next(n for n in old_class.body if isinstance(n, ast.FunctionDef) and n.name == "post")
    new_post = next(n for n in new_class.body if isinstance(n, ast.FunctionDef) and n.name == "post")
    if [ast.dump(n) for n in old_post.decorator_list] != [ast.dump(n) for n in new_post.decorator_list]:
        raise ValueError("Upload permission decorators changed")
    if [ast.dump(n) for n in old_post.body[3:]] != [ast.dump(n) for n in new_post.body[5:]]:
        raise ValueError("Existing allowlist, limits, signing or persistence behavior changed")
    return result


def main():
    path = Path(sys.argv[1])
    if path.is_symlink() or not path.is_file():
        raise ValueError("Attachment source must be an existing regular file")
    patched = patch_text(path.read_text())
    path.write_text(patched)
    print(json.dumps({"original_sha256": SOURCE_SHA256,
                      "patched_sha256": hashlib.sha256(patched.encode()).hexdigest(),
                      "scope": "empty MIME on already-sanitized .txt only"}))


if __name__ == "__main__":
    main()
