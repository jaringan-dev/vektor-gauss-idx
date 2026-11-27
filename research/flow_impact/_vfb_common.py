"""Validasi FOREIGN_BROKERS terhadap asing resmi price_bars. SELECT saja, ke VPS lewat SSH (psql statement_timeout 120 s)."""
import os, subprocess, sys, io
import pandas as pd
SSH = ["ssh", "-i", os.path.expanduser("~/.ssh/vg_helipod"), "-o", "IdentitiesOnly=yes", "ubuntu@43.173.51.206"]
def q(sql):
    r = subprocess.run(SSH + ["sudo -u postgres psql vektorgauss -v ON_ERROR_STOP=1 -q"], input="SET statement_timeout='120s';\n"
                       f"COPY ({' '.join(sql.split())}) TO STDOUT CSV HEADER;", capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr[:500])
    return pd.read_csv(io.StringIO(r.stdout))
