"""Mirror runtime sources from project root to deploy/pyerp.

Run:  py -3.13 sync_deploy.py
Copies erp/*.py, erp/web/*, modules/*.py, main.py, requirements.txt.
Files removed from the source are also removed from deploy (mirror),
except __pycache__ which is ignored on both sides.
"""
import filecmp
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DEPLOY = os.path.join(ROOT, "deploy", "pyerp")
IGNORE_DIRS = {"__pycache__"}
ROOT_FILES = ["main.py", "requirements.txt"]


def mirror(src_dir, dst_dir):
    copied = updated = deleted = 0
    os.makedirs(dst_dir, exist_ok=True)
    src_files = set()
    for dp, dns, fs in os.walk(src_dir):
        dns[:] = [d for d in dns if d not in IGNORE_DIRS]
        rel_dir = os.path.relpath(dp, src_dir)
        for f in fs:
            src_files.add(os.path.normpath(os.path.join(rel_dir, f)) if rel_dir != "." else f)
    for dp, dns, fs in os.walk(src_dir):
        dns[:] = [d for d in dns if d not in IGNORE_DIRS]
        rel_dir = os.path.relpath(dp, src_dir)
        out_dir = dst_dir if rel_dir == "." else os.path.join(dst_dir, rel_dir)
        os.makedirs(out_dir, exist_ok=True)
        for f in fs:
            s = os.path.join(dp, f)
            d = os.path.join(out_dir, f)
            if not os.path.exists(d):
                shutil.copy2(s, d)
                copied += 1
            elif not filecmp.cmp(s, d, shallow=False):
                shutil.copy2(s, d)
                updated += 1
    for dp, dns, fs in os.walk(dst_dir):
        dns[:] = [d for d in dns if d not in IGNORE_DIRS]
        rel_dir = os.path.relpath(dp, dst_dir)
        for f in fs:
            rel = os.path.normpath(os.path.join(rel_dir, f)) if rel_dir != "." else f
            if rel not in src_files:
                os.remove(os.path.join(dp, f))
                deleted += 1
    return copied, updated, deleted


def main():
    if not os.path.isdir(DEPLOY):
        print("Deploy dir not found:", DEPLOY)
        return 1
    total = [0, 0, 0]
    jobs = [
        (os.path.join(ROOT, "erp"), os.path.join(DEPLOY, "erp")),
        (os.path.join(ROOT, "modules"), os.path.join(DEPLOY, "modules")),
    ]
    for src, dst in jobs:
        c, u, d = mirror(src, dst)
        total[0] += c; total[1] += u; total[2] += d
        print(f"{os.path.basename(src)}: copied={c} updated={u} deleted={d}")
    for f in ROOT_FILES:
        s = os.path.join(ROOT, f)
        d = os.path.join(DEPLOY, f)
        if os.path.exists(s) and (not os.path.exists(d) or not filecmp.cmp(s, d, shallow=False)):
            shutil.copy2(s, d)
            total[1] += 1
            print(f"{f}: updated")
    print(f"Done. copied={total[0]} updated={total[1]} deleted={total[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
