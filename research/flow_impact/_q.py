import sys, os, subprocess
SSH = ["ssh", "-i", os.path.expanduser("~/.ssh/vg_helipod"), "-o", "IdentitiesOnly=yes", "ubuntu@43.173.51.206"]
def psql(sql, to=200):
    r = subprocess.run(SSH + ["sudo -u postgres psql vektorgauss -v ON_ERROR_STOP=1 -q -A -F '|'"], input=f"SET statement_timeout='{to}s';\n{sql}", capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr[:600])
    return r.stdout
if __name__ == "__main__":
    print(psql(sys.stdin.read()))
