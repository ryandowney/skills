#!/usr/bin/env python3
"""Publish verification evidence to the repo's `factory-evidence` branch through the GitHub API.

    python3 publish-evidence.py <evidence dir> <slug> <branch name> [owner/repo]

Copies README.md, matrix.md, gifs/ and screens/ from the evidence dir to `<slug>/` on the
`factory-evidence` branch (created as an orphan on first use) in one commit. No local git: nothing
touches a worktree, so a session confined to its own worktree can run it as one command. Needs `gh`
signed in. Prints the commit sha and the file count. data.md and flows/ are never published.
"""
import base64
import json
import os
import subprocess
import sys

BRANCH = 'factory-evidence'


def gh(path, method='GET', body=None, ok_missing=False):
    cmd = ['gh', 'api', '-X', method, path]
    if body is not None:
        cmd += ['--input', '-']
    r = subprocess.run(cmd, input=json.dumps(body).encode() if body is not None else None, capture_output=True)
    if r.returncode:
        if ok_missing and b'Not Found' in (r.stdout + r.stderr):
            return None
        sys.exit(f'gh api {method} {path} failed: {r.stderr.decode()[:400]}')
    return json.loads(r.stdout) if r.stdout.strip() else {}


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, slug, branch = sys.argv[1], sys.argv[2], sys.argv[3]
    repo = sys.argv[4] if len(sys.argv) > 4 else subprocess.run(
        ['gh', 'repo', 'view', '--json', 'nameWithOwner', '-q', '.nameWithOwner'],
        capture_output=True, text=True, check=True).stdout.strip()
    r = f'repos/{repo}'

    files = [f for f in ('README.md', 'matrix.md') if os.path.isfile(os.path.join(src, f))]
    for d in ('gifs', 'screens'):
        if os.path.isdir(os.path.join(src, d)):
            files += [f'{d}/{f}' for f in sorted(os.listdir(os.path.join(src, d))) if not f.startswith('.')]
    if not files:
        sys.exit(f'nothing to publish in {src}')

    for attempt in range(3):  # another branch may publish meanwhile: retry on a moved ref
        ref = gh(f'{r}/git/ref/heads/{BRANCH}', ok_missing=True)
        head = ref['object']['sha'] if ref else None
        base_tree = gh(f'{r}/git/commits/{head}')['tree']['sha'] if head else None
        tree = []
        for f in files:
            with open(os.path.join(src, f), 'rb') as fh:
                blob = gh(f'{r}/git/blobs', 'POST', {'content': base64.b64encode(fh.read()).decode(), 'encoding': 'base64'})
            tree.append({'path': f'{slug}/{f}', 'mode': '100644', 'type': 'blob', 'sha': blob['sha']})
        body = {'tree': tree}
        if base_tree:
            body['base_tree'] = base_tree
        t = gh(f'{r}/git/trees', 'POST', body)['sha']
        commit = gh(f'{r}/git/commits', 'POST', {
            'message': f'Verification evidence for {branch} [skip ci]', 'tree': t, 'parents': [head] if head else []})['sha']
        if head:
            moved = subprocess.run(['gh', 'api', '-X', 'PATCH', f'{r}/git/refs/heads/{BRANCH}', '--input', '-'],
                                   input=json.dumps({'sha': commit}).encode(), capture_output=True)
            if moved.returncode == 0:
                break
        else:
            gh(f'{r}/git/refs', 'POST', {'ref': f'refs/heads/{BRANCH}', 'sha': commit})
            break
    else:
        sys.exit('the evidence branch kept moving; try again')
    print(commit, len(files))


if __name__ == '__main__':
    main()
