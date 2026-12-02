import os
import subprocess
import spatialdata_data_converter.config as sdcc


def _submodule_url(repo_name: str) -> str:
    """URL of dependencies/<repo_name> as recorded in this repository's .gitmodules."""
    return subprocess.check_output(
        ['git', 'config', '-f', str(sdcc.Config.ROOT_FOLDER / '.gitmodules'),
         f'submodule.dependencies/{repo_name}.url'],
        text=True,
    ).strip()


def _git_checkout(target: str):
    """Check out `target` as a detached HEAD, submodules included, discarding local changes.

    Uses `reset --hard --recurse-submodules` because, unlike `checkout` and `pull`, it also
    handles a submodule that `target` replaced with ordinary files.
    """
    subprocess.check_output(['git', 'checkout', '--detach'], stderr=subprocess.STDOUT)
    subprocess.check_output(['git', 'reset', '--hard', '--recurse-submodules', target], stderr=subprocess.STDOUT)


def update_repo(repo_name: str, branch: str):
    f = os.path.join(sdcc.Config.REPOSITORIES_FOLDER, repo_name)
    if not os.path.exists(f):
        # e.g. a fresh SDC_WORKSPACE outside the checkout: clone instead of using the submodule
        os.makedirs(sdcc.Config.REPOSITORIES_FOLDER, exist_ok=True)
        url = _submodule_url(repo_name)
        print('cloning:', repo_name, 'from', url)
        subprocess.check_output(['git', 'clone', url, f], stderr=subprocess.STDOUT)
    os.chdir(f)
    print('updating:', repo_name)
    #if branch is not None:
    #    assert re.fullmatch(r'[a-zA-Z0-9/_-]*', branch), "String contains disallowed characters"

    try:
        subprocess.check_output(['git', 'checkout', '--', '.'], stderr=subprocess.STDOUT)
        subprocess.check_output(['git', 'fetch', '--all'], stderr=subprocess.STDOUT)
        if branch is not None:
            if "pr " in branch:
                pr_number = branch.split(" ")[-1]
                # plain git rather than `gh pr checkout`, so no GitHub login is needed
                subprocess.check_output(['git', 'fetch', 'origin', f'pull/{pr_number}/head'], stderr=subprocess.STDOUT)
                _git_checkout('FETCH_HEAD')
            elif "tag " in branch:
                tag_name = branch.split(" ")[-1]
                _git_checkout(tag_name)
            else:
                _git_checkout(f'origin/{branch}')
                # back onto the branch, reset to origin/<branch>; HEAD already is there, so no files change
                subprocess.check_output(['git', 'switch', '-C', branch, '--track', f'origin/{branch}'], stderr=subprocess.STDOUT)
        else:
            # Find and checkout the latest tag starting with 'v' if branch is None
            latest_tag = subprocess.check_output(
                "git tag -l 'v*' --sort=-v:refname | head -n 1",
                shell=True, text=True
            ).strip()
            if latest_tag:
                _git_checkout(latest_tag)
            else:
                print("No tag found starting with 'v'")
    except subprocess.CalledProcessError as e:
        print("subprocess.check_outout failed with:\n", e.output.decode())
        raise e

def update_all_repos():
    for repo_name, branch in sdcc.Config.REPOSITORIES.items():
        update_repo(repo_name, branch)
