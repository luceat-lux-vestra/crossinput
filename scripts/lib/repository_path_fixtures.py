"""Static selected-root regression fixtures for the workflow-policy self-test."""

import os
import shutil
import sys
import tempfile
from types import ModuleType
from unittest.mock import patch

GITHUB_DIRECTORY = ".github"
CI_WORKFLOW_NAME = "ci.yml"
CONTAINED_CI_WORKFLOW_NAME = "contained-ci.yml"
NON_DIRECTORY_CONTENT = "not a directory"
SCOPE_CLASSIFIER_NAME = "classify_ci_scope.py"
HARDENING_POLICY_NAME = "hardening-policy.json"
ROOT_BOUNDARY_FINDING = "ROOT_BOUNDARY:"


def check_repository_path_fixture_loader(load, expected_source):
    """Prove a foreign module cannot silently replace the fixture collection."""
    foreign = ModuleType("foreign_repository_path_fixtures")
    foreign.run_repository_path_fixtures = lambda *_args: None
    package = ModuleType("lib")
    package.__path__ = []
    package.repository_path_fixtures = foreign
    with patch.dict(sys.modules, {
        "lib": package,
        "lib.repository_path_fixtures": foreign,
        "repository_path_fixtures": foreign,
    }):
        module = load()
    if module is foreign or getattr(module, "__file__", None) != expected_source:
        raise AssertionError("Repository path fixtures did not load from this checkout")
    print("  ok  repository path fixture loader ignores foreign modules")
    return module


def workflow(root, name):
    return os.path.join(root, GITHUB_DIRECTORY, "workflows", name)


def redirect_repository_entry(root, relative):
    """Move an unchanged file or directory into a sibling with the same prefix."""
    path = os.path.join(root, relative)
    directory = os.path.isdir(path)
    outside = root + "-external"
    os.rename(path, outside)
    os.symlink(outside, path, target_is_directory=directory)


def redirect_workflow_ancestor_back_inside(root):
    """All workflow files still resolve inside, but their directory escapes."""
    directory = os.path.join(root, GITHUB_DIRECTORY, "workflows")
    contained = os.path.join(root, "contained-workflows")
    outside = root + "-external"
    os.rename(directory, contained)
    os.makedirs(outside)
    for name in os.listdir(contained):
        os.symlink(os.path.join(contained, name), os.path.join(outside, name))
    os.symlink(outside, directory, target_is_directory=True)


def redirect_workflow_link_chain(root):
    """The first symlink target is external; a second link returns inside."""
    source = workflow(root, CI_WORKFLOW_NAME)
    contained = os.path.join(root, CONTAINED_CI_WORKFLOW_NAME)
    outside = root + "-external"
    os.rename(source, contained)
    os.symlink(contained, outside)
    os.symlink(outside, source)


def internal_repository_link(root, *, relative=False):
    source = workflow(root, CI_WORKFLOW_NAME)
    target = os.path.join(root, CONTAINED_CI_WORKFLOW_NAME)
    os.rename(source, target)
    link = os.path.relpath(target, os.path.dirname(source)) if relative else target
    os.symlink(link, source)


def internal_workflow_target(root, shape):
    """Test the actual kernel semantics of an apparently contained link."""
    source = workflow(root, CI_WORKFLOW_NAME)
    contained = os.path.join(root, CONTAINED_CI_WORKFLOW_NAME)
    os.rename(source, contained)
    if shape in ("missing-parent", "regular-parent", "directory-parent"):
        intermediate = os.path.join(root, "intermediate")
        if shape == "regular-parent":
            with open(intermediate, "w", encoding="utf-8") as handle:
                handle.write(NON_DIRECTORY_CONTENT)
        elif shape == "directory-parent":
            os.mkdir(intermediate)
        target = os.path.join(intermediate, "..", CONTAINED_CI_WORKFLOW_NAME)
    else:
        target = contained + shape
    os.symlink(target, source)
    try:
        os.stat(source)
    except (FileNotFoundError, NotADirectoryError):
        if shape == "directory-parent":
            raise AssertionError("valid directory/.. fixture failed native lookup")
    else:
        if shape != "directory-parent":
            raise AssertionError("invalid link fixture unexpectedly has a native target")


def internal_repository_directory(root, suffix):
    source = os.path.join(root, GITHUB_DIRECTORY)
    target = os.path.join(root, "contained-github")
    os.rename(source, target)
    # Optional entries may genuinely be missing beneath a valid internal alias.
    os.unlink(os.path.join(target, "labeler.yml"))
    os.symlink(target + suffix, source, target_is_directory=True)
    if not os.path.isdir(source):
        raise AssertionError("valid internal directory link fixture failed native lookup")


def redirect_scope_classifier(root, *, directory):
    """Keep classifier bytes valid, but place them in a sibling path."""
    scripts = os.path.join(root, "scripts")
    outside = root + "-external"
    if directory:
        os.rename(scripts, outside)
        os.symlink(outside, scripts, target_is_directory=True)
    else:
        os.makedirs(outside)
        classifier = os.path.join(scripts, SCOPE_CLASSIFIER_NAME)
        target = os.path.join(outside, SCOPE_CLASSIFIER_NAME)
        os.rename(classifier, target)
        os.symlink(target, classifier)


def redirect_classifier_native_path(root, shape, *, ancestor=False):
    """Keep normalized bytes inside root while exercising native link lookup."""
    source = os.path.join(root, "scripts")
    if not ancestor:
        source = os.path.join(source, SCOPE_CLASSIFIER_NAME)
    contained = os.path.join(root, "contained-classifier")
    os.rename(source, contained)
    if shape in ("missing-parent", "regular-parent", "directory-parent"):
        intermediate = os.path.join(root, "intermediate")
        if shape == "regular-parent":
            with open(intermediate, "w", encoding="utf-8") as handle:
                handle.write(NON_DIRECTORY_CONTENT)
        elif shape == "directory-parent":
            os.mkdir(intermediate)
        target = os.path.join(intermediate, "..", "contained-classifier")
    else:
        target = contained + shape
    os.symlink(target, source, target_is_directory=ancestor)
    try:
        os.stat(source)
    except (FileNotFoundError, NotADirectoryError):
        if shape == "directory-parent":
            raise AssertionError("valid directory/.. fixture failed native lookup")
    else:
        if shape != "directory-parent":
            raise AssertionError("invalid classifier link has a native target")


def selected_root_aliases(repo_root, run_checker, failures):
    """The selected root, not the invocation path, defines confinement."""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "repo")
        os.makedirs(root)
        shutil.copytree(os.path.join(repo_root, GITHUB_DIRECTORY), os.path.join(root, GITHUB_DIRECTORY))
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy2(os.path.join(repo_root, "scripts", SCOPE_CLASSIFIER_NAME),
                     os.path.join(root, "scripts", SCOPE_CLASSIFIER_NAME))
        alias = os.path.join(tmp, "selected-alias")
        os.symlink(root, alias, target_is_directory=True)
        for label, path in (("absolute", root), ("relative", os.path.relpath(root)),
                            ("selected root symlink", alias)):
            status, output = run_checker(path)
            name = f"scope classifier accepts {label} root"
            if status != 0:
                failures.append(f"{name}: expected exit 0, got {status}\n{output}")
            else:
                print(f"  ok  {name}")


def selected_root_nested_alias(repo_root, run_checker, failures):
    """Absolute links must prefer the explicitly selected nested root spelling."""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(os.path.realpath(tmp), "repo")
        os.makedirs(root)
        shutil.copytree(os.path.join(repo_root, GITHUB_DIRECTORY), os.path.join(root, GITHUB_DIRECTORY))
        os.mkdir(os.path.join(root, "scripts"))
        shutil.copy2(os.path.join(repo_root, "scripts", SCOPE_CLASSIFIER_NAME),
                     os.path.join(root, "scripts", SCOPE_CLASSIFIER_NAME))
        external = os.path.join(os.path.realpath(tmp), "external-alias")
        os.symlink(root, external, target_is_directory=True)
        selected = os.path.join(root, "selected")
        os.symlink(external, selected, target_is_directory=True)
        source = workflow(root, CI_WORKFLOW_NAME)
        target = os.path.join(root, CONTAINED_CI_WORKFLOW_NAME)
        os.rename(source, target)
        os.symlink(os.path.join(selected, CONTAINED_CI_WORKFLOW_NAME), source)
        if not os.path.samefile(source, target):
            raise AssertionError("nested root alias fixture must resolve natively")
        status, output = run_checker(selected)
        name = "repository reader accepts absolute link through explicitly selected nested root alias"
        if status != 0:
            failures.append(f"{name}: expected exit 0, got {status}\n{output}")
        else:
            print(f"  ok  {name}")


def dangling_optional_file(root, *, external=False):
    """A confined absent optional entry is allowed; an external target is not."""
    path = os.path.join(root, GITHUB_DIRECTORY, "labeler.yml")
    os.unlink(path)
    target = root + "-external-absent" if external else "missing-labeler.yml"
    os.symlink(target, path)
    if os.path.exists(path):
        raise AssertionError("dangling optional fixture unexpectedly resolves")


def dangling_classifier_ancestor(root):
    """A broken scripts-directory link is not the deliberately absent fixture directory."""
    path = os.path.join(root, "scripts")
    shutil.rmtree(path)
    os.symlink("missing-scripts", path, target_is_directory=True)
    if os.path.exists(path):
        raise AssertionError("dangling classifier fixture unexpectedly resolves")


def dangling_optional_chain(root, *, malformed=False):
    """Keep a final absent link chain distinct from a malformed native parent step."""
    path = os.path.join(root, GITHUB_DIRECTORY, "labeler.yml")
    os.unlink(path)
    if malformed:
        os.symlink("missing-parent/../missing-labeler.yml", path)
    else:
        os.symlink("labeler-alias", path)
        os.symlink("missing-labeler.yml", os.path.join(root, GITHUB_DIRECTORY, "labeler-alias"))
    if os.path.exists(path):
        raise AssertionError("optional link fixture unexpectedly resolves")


def selected_root_native_parent(repo_root, run_checker, failures):
    """An explicit root must resolve as the OS sees it, not a lexical decoy."""
    with tempfile.TemporaryDirectory() as tmp:
        decoy = os.path.join(tmp, "repo")
        child = os.path.join(tmp, "redirect", "child")
        native = os.path.join(tmp, "redirect", "repo")
        os.makedirs(child)
        for root in (decoy, native):
            os.makedirs(root)
            shutil.copytree(os.path.join(repo_root, GITHUB_DIRECTORY), os.path.join(root, GITHUB_DIRECTORY))
            os.mkdir(os.path.join(root, "scripts"))
            shutil.copy2(os.path.join(repo_root, "scripts", SCOPE_CLASSIFIER_NAME),
                         os.path.join(root, "scripts", SCOPE_CLASSIFIER_NAME))
        alias = os.path.join(tmp, "alias")
        os.symlink(child, alias, target_is_directory=True)
        selected = os.path.join(alias, "..", "repo")
        if not os.path.samefile(selected, native):
            raise AssertionError("native root fixture did not select the intended directory")

        def check(name, path, expected, needle=""):
            status, output = run_checker(path)
            if status != expected or needle not in output:
                failures.append(f"{name}: expected {expected} ({needle}), got {status}\n{output}")
            else:
                print(f"  ok  {name}")

        original_policy = os.path.join(repo_root, GITHUB_DIRECTORY, HARDENING_POLICY_NAME)
        native_policy = os.path.join(native, GITHUB_DIRECTORY, HARDENING_POLICY_NAME)
        decoy_policy = os.path.join(decoy, GITHUB_DIRECTORY, HARDENING_POLICY_NAME)
        with open(native_policy, "w", encoding="utf-8") as handle:
            handle.write("not valid JSON")
        check("repository reader rejects invalid native root despite valid lexical decoy",
              selected, 2, "AUDIT ABORTED:")
        shutil.copy2(original_policy, native_policy)
        with open(decoy_policy, "w", encoding="utf-8") as handle:
            handle.write("not valid JSON")
        check("repository reader accepts valid native root despite invalid lexical decoy", selected, 0)
        shutil.copy2(original_policy, decoy_policy)

        for kind in ("missing", "regular"):
            invalid_parent = os.path.join(tmp, kind)
            if kind == "regular":
                with open(invalid_parent, "w", encoding="utf-8") as handle:
                    handle.write(NON_DIRECTORY_CONTENT)
            selected = os.path.join(invalid_parent, "..", "repo")
            check(f"repository reader rejects {kind} intermediate in selected root",
                  selected, 1, ROOT_BOUNDARY_FINDING)


def run_repository_path_fixtures(repo_root, run_checker, case, positive_case, failures):
    """Retain classifier, workflow reader, and native root qualification controls."""
    scope_escape = "CI_SCOPE_POLICY: scripts/classify_ci_scope.py: scope classifier resolves outside selected root"
    case("scope classifier cannot be a symlink outside selected root",
         lambda root: redirect_scope_classifier(root, directory=False), scope_escape)
    case("scope classifier ancestor cannot be a symlink outside selected root",
         lambda root: redirect_scope_classifier(root, directory=True), scope_escape)
    selected_root_aliases(repo_root, run_checker, failures)
    selected_root_nested_alias(repo_root, run_checker, failures)
    scope_native = "CI_SCOPE_POLICY: scripts/classify_ci_scope.py: unreadable scope classifier"
    for shape in ("missing-parent", "regular-parent", "/", "/."):
        case(f"scope classifier rejects invalid native link target {shape}",
             lambda root, target_shape=shape: redirect_classifier_native_path(root, target_shape),
             scope_native)
    for shape in ("missing-parent", "regular-parent"):
        case(f"scope classifier rejects invalid native ancestor target {shape}",
             lambda root, target_shape=shape: redirect_classifier_native_path(
                 root, target_shape, ancestor=True), scope_native)
    positive_case("scope classifier accepts valid directory/.. internal link",
                  lambda root: redirect_classifier_native_path(root, "directory-parent"))
    positive_case("scope classifier accepts valid directory/.. ancestor link",
                  lambda root: redirect_classifier_native_path(root, "directory-parent", ancestor=True))
    case("scope classifier rejects dangling intermediate scripts link",
         dangling_classifier_ancestor, scope_native)
    positive_case("scope classifier accepts fixture without scripts directory",
                  lambda root: shutil.rmtree(os.path.join(root, "scripts")))
    case("scope classifier cannot be absent from existing scripts directory",
         lambda root: os.unlink(os.path.join(root, "scripts", SCOPE_CLASSIFIER_NAME)),
         "CI_SCOPE_POLICY: scripts/classify_ci_scope.py: scripts/classify_ci_scope.py is missing")
    selected_root_native_parent(repo_root, run_checker, failures)
    for relative in (
        ".github",
        ".github/workflows",
        ".github/workflows/ci.yml",
        ".github/hardening-policy.json",
        ".github/dependency-update-policy.json",
        ".github/actionlint.yaml",
        ".github/workflows/java-lts.yml",
        ".github/workflows/issue-labeler.yml",
        ".github/workflows/pr-labeler.yml",
        ".github/workflows/release.yml",
        ".github/labeler.yml",
        ".github/ISSUE_TEMPLATE",
        ".github/ISSUE_TEMPLATE/bug.yml",
        ".github/dependabot.yml",
    ):
        case(f"repository reader rejects external {relative}",
             lambda root, path=relative: redirect_repository_entry(root, path),
             ROOT_BOUNDARY_FINDING)
    case("repository reader rejects external ancestor returning inside",
         redirect_workflow_ancestor_back_inside, ROOT_BOUNDARY_FINDING)
    case("repository reader rejects external symlink chain returning inside",
         redirect_workflow_link_chain, ROOT_BOUNDARY_FINDING)
    positive_case("repository reader accepts contained workflow symlink", internal_repository_link)
    positive_case("repository reader accepts contained relative workflow symlink",
                  lambda root: internal_repository_link(root, relative=True))
    for shape in ("missing-parent", "regular-parent", "/", "/."):
        case(f"repository reader rejects invalid internal symlink target {shape}",
             lambda root, target_shape=shape: internal_workflow_target(root, target_shape),
             ROOT_BOUNDARY_FINDING)
    positive_case("repository reader accepts valid directory/.. internal target",
                  lambda root: internal_workflow_target(root, "directory-parent"))
    positive_case("repository reader accepts confined dangling optional symlink", dangling_optional_file)
    positive_case("repository reader accepts confined dangling final link chain", dangling_optional_chain)
    case("repository reader rejects malformed native parent even when both entries are absent",
         lambda root: dangling_optional_chain(root, malformed=True), ROOT_BOUNDARY_FINDING)
    case("repository reader rejects external dangling optional symlink",
         lambda root: dangling_optional_file(root, external=True), ROOT_BOUNDARY_FINDING)
    for suffix in ("/", "/."):
        positive_case(f"repository reader accepts directory alias {suffix} with optional missing file",
                      lambda root, ending=suffix: internal_repository_directory(root, ending))
