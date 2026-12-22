#!/usr/bin/env python3
#
# Copyright (c) 2026 Myur Labs UG (haftungsbeschränkt)
#
# SPDX-License-Identifier: LicenseRef-MyurLabs-Proprietary
#

"""
Prepare and publish myurlabs.com releases.

Workflow:
  1) prepare  — bump VERSION, scaffold changelog
  2) user edits changelog/vX.Y.Z.md, deletes ## Changes section, stages it
  3) publish  — validate changelog, commit, create signed tag
  4) `validate` checks a tag the way a deployment's release gate does

Usage:
  python3 scripts/make_release.py prepare            # bump patch (default)
  python3 scripts/make_release.py prepare --minor    # bump minor, reset patch
  python3 scripts/make_release.py prepare --major    # bump major, reset minor+patch
  python3 scripts/make_release.py prepare --current  # keep current version (first release or re-tag)
  python3 scripts/make_release.py publish
  python3 scripts/make_release.py publish --current  # re-tag: delete local tag, recreate at HEAD
  python3 scripts/make_release.py validate --tag v1.2.3

Re-tagging an already-published version requires --current on BOTH prepare
and publish (explicit opt-in). Without --current, both commands refuse to
touch an existing tag.

A pushed vX.Y.Z tag deploys nothing by itself: nixcfg pins it, and the site
moves with the rest of the release train.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CHANGELOG_DIR = REPO_ROOT / "changelog"
CHANGELOG_TEMPLATE = CHANGELOG_DIR / "CHANGELOG_TEMPLATE.md"
VERSION_FILE = REPO_ROOT / "VERSION"

TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def run(cmd: list[str], check: bool = True) -> str:
    result = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        check=check,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def git_dirty() -> bool:
    return bool(run(["git", "status", "--porcelain"], check=False))


def get_version() -> str:
    return VERSION_FILE.read_text(encoding="utf-8").strip()


def bump_version(level: str) -> str:
    if level == "current":
        return get_version()
    major, minor, patch = (int(part) for part in get_version().split("."))
    if level == "major":
        major, minor, patch = major + 1, 0, 0
    elif level == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    version = f"{major}.{minor}.{patch}"
    VERSION_FILE.write_text(f"{version}\n", encoding="utf-8")
    return version


def get_bump_level(args: argparse.Namespace) -> str:
    if getattr(args, "current", False):
        return "current"
    if getattr(args, "major", False):
        return "major"
    if getattr(args, "minor", False):
        return "minor"
    return "patch"


def tag_for_version(version: str) -> str:
    return f"v{version}"


def find_last_tag() -> str:
    tags = run(["git", "tag", "-l", "v*", "--sort=-version:refname"], check=False).splitlines()
    tags = [tag.strip() for tag in tags if tag.strip()]
    if tags:
        return tags[0]
    return run(["git", "rev-list", "--max-parents=0", "HEAD"])


def collect_commit_hints(since_ref: str) -> list[str]:
    output = run(["git", "log", f"{since_ref}..HEAD", "--oneline", "--no-merges"], check=False)
    return [f"- {line.strip()}" for line in output.splitlines() if line.strip()]


def git_staged_files() -> list[str]:
    return [line.strip() for line in run(["git", "diff", "--cached", "--name-only"], check=False).splitlines() if line.strip()]


def git_show_staged(path: str) -> str:
    return run(["git", "show", f":{path}"])


def validate_changelog_content(text: str) -> list[str]:
    errors: list[str] = []

    if "## Changes" in text:
        errors.append("## Changes section must be deleted before publishing")
    if "TODO" in text:
        errors.append("Remove TODO placeholders before publishing")
    if "<!-- " in text:
        errors.append("Remove HTML comment placeholders before publishing")

    sections: dict[str, str] = {}
    current_section = None
    current_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current_section is not None:
                sections[current_section] = "\n".join(current_lines)
            current_section = line[3:].strip()
            current_lines = []
        elif current_section is not None:
            current_lines.append(line)
    if current_section is not None:
        sections[current_section] = "\n".join(current_lines)

    if len(sections.get("Summary", "").strip()) < 10:
        errors.append("Summary section must have at least 10 meaningful characters")

    def has_real_bullet(section_text: str) -> bool:
        for line in section_text.splitlines():
            match = re.match(r"^\s*-\s+(.+)", line)
            if match and match.group(1).strip():
                return True
        return False

    if not has_real_bullet(sections.get("Enhancements", "")) and not has_real_bullet(sections.get("Fixes", "")):
        errors.append("At least one real bullet required in Enhancements or Fixes")

    return errors


def local_tag_exists(tag: str) -> bool:
    return bool(run(["git", "tag", "-l", tag], check=False).strip())


def tags_pointing_at_head() -> list[str]:
    output = run(["git", "tag", "--points-at", "HEAD"], check=False)
    return [tag.strip() for tag in output.splitlines() if tag.strip()]


# Primary key of the release identity. Signatures are accepted from any valid
# subkey it certifies, so a routine subkey rotation needs no change here.
RELEASE_KEY = "D8861B9C6B9C4284D980D6016804DFEE281234B2"


def tag_signature_verifies(tag: str) -> bool:
    # Not run(): a bad signature is an expected outcome here, not an exception.
    #
    # A bare `verify-tag` is not enough: the keyring is seeded from
    # https://github.com/sidcha.gpg, which serves *every* key the account
    # publishes, so a tag signed by a superseded key would pass. gpg names the
    # certifying primary key in the last field of VALIDSIG -- assert that, so a
    # rotated subkey keeps working. GOODSIG is required too, since gpg withholds
    # it (emitting EXPKEYSIG or REVKEYSIG) for an expired or revoked key.
    result = subprocess.run(
        ["git", "verify-tag", "--raw", tag],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    status = f"{result.stdout}{result.stderr}"
    primary = ""
    for line in status.splitlines():
        if line.startswith("[GNUPG:] VALIDSIG "):
            primary = line.split()[-1]
    return "[GNUPG:] GOODSIG " in status and primary == RELEASE_KEY


def cmd_prepare(args: argparse.Namespace) -> int:
    if git_dirty():
        print("Error: working tree must be clean before preparing a release.", file=sys.stderr)
        return 1

    retag = getattr(args, "current", False)
    new_version = bump_version(get_bump_level(args))
    tag = tag_for_version(new_version)
    changelog_path = CHANGELOG_DIR / f"{tag}.md"
    tag_exists = local_tag_exists(tag)

    if tag_exists and not retag:
        print(f"Error: tag {tag} already exists. Pass --current to re-tag it.", file=sys.stderr)
        return 1

    # In re-tag mode the prior release's changelog usually already exists —
    # preserve it so the user can edit if they want to amend.
    if changelog_path.exists() and not retag:
        print(f"Error: changelog/{tag}.md already exists", file=sys.stderr)
        return 1

    if not changelog_path.exists():
        since_ref = find_last_tag()
        template_text = CHANGELOG_TEMPLATE.read_text(encoding="utf-8").rstrip("\n") + "\n"
        hints = collect_commit_hints(since_ref)
        changelog_text = template_text
        if hints:
            changelog_text += "\n## Changes\n"
            changelog_text += "\n".join(hints) + "\n"
        changelog_path.write_text(changelog_text, encoding="utf-8")
        changelog_status = f"Created: changelog/{tag}.md"
    else:
        changelog_status = f"Reusing existing changelog/{tag}.md (edit if you want to amend it)"

    staged = ["VERSION"]
    run(["git", "add", *staged])

    if retag and tag_exists:
        print(f"Re-tag mode: local tag {tag} already exists.")
        print(f"  publish --current will delete the local {tag} and recreate it at HEAD.")
        print()
    print(f"Staged: {', '.join(staged)}")
    print(changelog_status)
    print()
    print("Edit it, delete ## Changes, then:")
    print(f"  git add changelog/{tag}.md")
    print()
    print("Publish with:")
    if retag:
        print("  python3 scripts/make_release.py publish --current")
    else:
        print("  python3 scripts/make_release.py publish")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    version = get_version()
    tag = tag_for_version(version)
    changelog_rel = f"changelog/{tag}.md"

    retag = getattr(args, "current", False)
    tag_exists = local_tag_exists(tag)

    if tag_exists and not retag:
        print(f"Error: tag {tag} already exists. Pass --current to re-tag it.", file=sys.stderr)
        return 1
    if retag and not tag_exists:
        print(f"Error: --current passed but tag {tag} does not exist locally.", file=sys.stderr)
        return 1

    staged = git_staged_files()
    changelog_staged = changelog_rel in staged

    if changelog_staged:
        content = git_show_staged(changelog_rel)
    elif retag:
        content = run(["git", "show", f"HEAD:{changelog_rel}"], check=False)
        if not content:
            print(f"Error: {changelog_rel} is not staged and not committed in HEAD.", file=sys.stderr)
            return 1
    else:
        print(f"Error: {changelog_rel} is not staged.", file=sys.stderr)
        return 1

    validation_errors = validate_changelog_content(content)
    if validation_errors:
        print("Changelog validation failed:", file=sys.stderr)
        for err in validation_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    if staged:
        run(["git", "commit", "-m", f"Release {tag}"])
    elif not retag:
        print("Error: nothing staged to commit.", file=sys.stderr)
        return 1

    if retag:
        run(["git", "tag", "-d", tag])
    run(["git", "tag", "-s", tag, "-m", f"Release {tag}"])

    print()
    if retag:
        print(f"Re-tagged {tag} at HEAD (old local tag deleted).")
        print("Replace upstream tag and push HEAD:")
        print(f"  git push origin --delete {tag}")
        print(f"  git push origin HEAD {tag}")
    else:
        print(f"Tagged {tag}. Push with:")
        print(f"  git push origin HEAD {tag}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    """Check a release tag the way a deployment's release gate does."""
    tag = args.tag
    errors: list[str] = []

    well_formed = bool(TAG_RE.match(tag))
    if not well_formed:
        errors.append(f"{tag} is not a vX.Y.Z release tag")

    head_tags = tags_pointing_at_head()
    if tag not in head_tags:
        found = ", ".join(head_tags) if head_tags else "none"
        errors.append(f"{tag} does not point at HEAD (tags on HEAD: {found})")

    # Covers "must be annotated" too: a lightweight tag has no tag object to
    # verify, so this fails for it automatically.
    if not tag_signature_verifies(tag):
        errors.append(f"{tag} is not a valid signed tag")

    # Without a well-formed tag there is no version to compare and no
    # changelog path to look up, so these two only run when the name parsed.
    if well_formed:
        version = tag[1:]
        file_version = get_version()
        if file_version != version:
            errors.append(f"VERSION {file_version} does not match tag {tag}")

        changelog_path = CHANGELOG_DIR / f"{tag}.md"
        if not changelog_path.exists():
            errors.append(f"changelog/{tag}.md does not exist")
        else:
            errors.extend(
                validate_changelog_content(changelog_path.read_text(encoding="utf-8"))
            )

    if errors:
        print(f"Tag validation failed for {tag}:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"{tag} is valid: signed, on HEAD, matches VERSION, changelog OK.")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare and publish myurlabs.com releases.")
    sub = parser.add_subparsers(dest="command", required=True)

    prepare = sub.add_parser("prepare")
    bump = prepare.add_mutually_exclusive_group()
    bump.add_argument("--major", action="store_true", help="Bump major, reset minor and patch to 0")
    bump.add_argument("--minor", action="store_true", help="Bump minor, reset patch to 0")
    bump.add_argument("--patch", action="store_true", help="Bump patch (default)")
    bump.add_argument("--current", action="store_true",
                      help="Use the current VERSION as-is (no bump). For the first release.")

    publish = sub.add_parser("publish")
    publish.add_argument("--current", action="store_true",
                         help="Re-tag the current version: delete the existing local tag "
                              "and recreate it at HEAD. Required when the tag already exists.")

    validate = sub.add_parser("validate")
    validate.add_argument("--tag", required=True,
                          help="Release tag to validate, e.g. v1.2.3")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "prepare":
        return cmd_prepare(args)
    if args.command == "validate":
        return cmd_validate(args)
    return cmd_publish(args)


if __name__ == "__main__":
    raise SystemExit(main())
