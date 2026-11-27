import sys, os, subprocess
# Tujuan SSH dibaca dari lingkungan (alamat server tidak ditulis di repo: tests/test_repo_no_server_address.py).
#   export VG_VPS_SSH=ubuntu@<VPS-IP>
def _target() -> str:
    t = os.environ.get("VG_VPS_SSH")
    if not t:
        sys.exit("set VG_VPS_SSH=ubuntu@<VPS-IP> dulu (kunci: ~/.ssh/vg_helipod)")
    return t
SSH = ["ssh", "-i", os.path.expanduser("~/.ssh/vg_helipod"), "-o", "IdentitiesOnly=yes", _target()]
def psql(sql, to=200):
    r = subprocess.run(SSH + ["sudo -u postgres psql vektorgauss -v ON_ERROR_STOP=1 -q -A -F '|'"], input=f"SET statement_timeout='{to}s';\n{sql}", capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr[:600])
    return r.stdout
if __name__ == "__main__":
    print(psql(sys.stdin.read()))
