import os
import subprocess
import spatialdata_data_converter.config as sdcc
from spatialdata_data_converter.versions import latest_release_tag


def _submodule_url(repo_name: str) -> str:
    """URL of dependencies/<repo_name> as recorded in this repository's .gitmodules."""
    return subprocess.check_output(
        ['git', 'config', '-f', str(sdcc.Config.ROOT_FOLDER / '.gitmodules'),
         f'submodule.dependencies/{repo_name}.url'],
        text=True,
    ).strip()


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
                subprocess.check_output(['git', 'checkout', '--detach', 'FETCH_HEAD'], stderr=subprocess.STDOUT)
            elif "tag " in branch:
                tag_name = branch.split(" ")[-1]
                subprocess.check_output(['git', 'checkout', tag_name], stderr=subprocess.STDOUT)
            else:
                subprocess.check_output(['git', 'switch', branch], stderr=subprocess.STDOUT)
                subprocess.check_output(['git', 'pull'], stderr=subprocess.STDOUT)
        else:
            # None: the latest release (also tags not on a fetched branch)
            subprocess.check_output(['git', 'fetch', '--tags', 'origin'], stderr=subprocess.STDOUT)
            tags = subprocess.check_output(['git', 'tag', '-l'], text=True).split()
            latest_tag = latest_release_tag(tags)
            if latest_tag:
                print(f'latest release of {repo_name}: {latest_tag}')
                subprocess.check_output(['git', 'checkout', '--detach', latest_tag], stderr=subprocess.STDOUT)
            else:
                raise RuntimeError(f'{repo_name}: no release tag found')
    except subprocess.CalledProcessError as e:
        print("subprocess.check_outout failed with:\n", e.output.decode())
        raise e

def update_all_repos():
    for repo_name, branch in sdcc.Config.REPOSITORIES.items():
        update_repo(repo_name, branch)
