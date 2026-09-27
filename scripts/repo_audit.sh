#!/usr/bin/env bash
# Full repo audit — structure, files, DB state, ports, running procs, git status.
# Read-only. Makes no changes. Safe to run any time.

set +e
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
VENV_PY="$(command -v python3)"

hr() { printf '\n\033[1;36m========== %s ==========\033[0m\n' "$1"; }
sub() { printf '\n\033[1;33m--- %s ---\033[0m\n' "$1"; }

hr "REPO ROOT"
echo "root : $ROOT"
echo "user : $(whoami)"
echo "date : $(date -Iseconds)"

# ---------- tree ----------
hr "DIRECTORY TREE (2 levels, ignoring venv/cache)"
find . -maxdepth 2 \
  -not -path './.git*' \
  -not -path './venv*' \
  -not -path './backend/venv*' \
  -not -path './__pycache__*' \
  -not -path '*/__pycache__*' \
  -not -path './node_modules*' \
  -not -path './discovery_out' \
  | sort | sed 's|^\./||' | head -200

sub "discovery_out (full)"
ls -la discovery_out/ 2>/dev/null || echo "(missing)"

sub "db/ (schema, migrations, seed)"
find db -type f 2>/dev/null | sort || echo "(missing)"

sub "scripts/"
ls -la scripts/ 2>/dev/null || echo "(missing)"

# ---------- python scripts in root ----------
hr "PYTHON FILES"
sub "root *.py"
ls -la *.py 2>/dev/null || echo "(none)"

sub "scripts/*.py"
ls -la scripts/*.py 2>/dev/null || echo "(none)"

sub "any other .py in project (excl. venv)"
find . -name '*.py' \
  -not -path './venv/*' \
  -not -path './backend/venv/*' \
  -not -path '*/__pycache__/*' \
  2>/dev/null | sort

# ---------- shell scripts ----------
hr "SHELL SCRIPTS"
find . -name '*.sh' \
  -not -path './venv/*' \
  -not -path './backend/venv/*' \
  2>/dev/null | sort

# ---------- config files ----------
hr "CONFIG / ENV FILES"
sub "dotfiles + config"
for f in .env .env.example .gitignore docker-compose.yml docker-compose.yaml Makefile requirements.txt pyproject.toml package.json README.md ; do
  if [ -e "$f" ]; then
    printf '  ✓ %-25s (%s bytes)\n' "$f" "$(stat -c%s "$f" 2>/dev/null)"
  else
    printf '  ✗ %s\n' "$f"
  fi
done

sub ".env keys (values masked)"
if [ -f .env ]; then
  awk -F= '/^[A-Z_]+=/ {printf "  %s=<set, len=%d>\n", $1, length($2)}' .env
else
  echo "  (no .env)"
fi

# ---------- git ----------
hr "GIT STATUS"
if [ -d .git ]; then
  echo "branch : $(git rev-parse --abbrev-ref HEAD 2>/dev/null)"
  echo "remote : $(git remote -v 2>/dev/null | head -1)"
  echo "last   : $(git log -1 --oneline 2>/dev/null)"
  sub "short status"
  git status -s 2>/dev/null | head -40
  sub "untracked / modified counts"
  echo "modified : $(git status -s 2>/dev/null | grep -c '^ M')"
  echo "staged   : $(git status -s 2>/dev/null | grep -c '^M ')"
  echo "untracked: $(git status -s 2>/dev/null | grep -c '^??')"
  sub ".gitignore content"
  cat .gitignore 2>/dev/null || echo "(none)"
else
  echo "(not a git repo)"
fi

# ---------- docker ----------
hr "DOCKER"
sub "containers"
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}' 2>/dev/null || echo "(docker not reachable)"

sub "compose services"
docker compose ps 2>/dev/null

sub "volumes"
docker volume ls 2>/dev/null | grep -i sentinel

# ---------- DB ----------
hr "DATABASE"
sub "connection"
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "SELECT version();" 2>/dev/null | head -3

sub "tables"
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "\dt" 2>/dev/null

sub "row counts"
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT 'cameras' AS t, COUNT(*) FROM cameras
UNION ALL SELECT 'camera_streams', COUNT(*) FROM camera_streams
UNION ALL SELECT 'departments', COUNT(*) FROM departments
UNION ALL SELECT 'events', COUNT(*) FROM events
UNION ALL SELECT 'alerts', COUNT(*) FROM alerts
UNION ALL SELECT 'watchlist', COUNT(*) FROM watchlist;
" 2>/dev/null

sub "cameras by status"
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT status, COUNT(*) FROM cameras GROUP BY status ORDER BY status;
" 2>/dev/null

sub "streams by protocol"
docker exec -i sentinel_db psql -U admin -d sentinel_registry -c "
SELECT protocol, status, COUNT(*) FROM camera_streams GROUP BY protocol, status ORDER BY protocol, status;
" 2>/dev/null

sub "migrations applied (via comments / known files)"
ls -la db/migrations/ 2>/dev/null || echo "(none)"

# ---------- processes ----------
hr "RUNNING PROCESSES"
sub "python processes (excluding grep)"
ps aux | grep -E '[p]ython' | awk '{print $2, $11, $12, $13}' | head -20

sub "listening on common ports"
ss -tlnp 2>/dev/null | grep -E ':(5000|5432|8000|3000|8080|8554|8889)' || echo "(none of 5000/5432/8000/3000/8080/8554/8889 bound)"

sub "background jobs in this shell"
jobs -l

# ---------- scripts health ----------
hr "SCRIPT SANITY CHECKS"
sub "can we import key modules?"
$VENV_PY - <<'PY' 2>&1 | head -20
mods = ["requests", "psycopg2", "dotenv", "flask", "bs4"]
for m in mods:
    try:
        __import__(m)
        print(f"  ✓ {m}")
    except Exception as e:
        print(f"  ✗ {m}  ({e})")
PY

sub "sentinel_auth session valid?"
if [ -f scripts/sentinel_auth.py ]; then
  (cd scripts && $VENV_PY sentinel_auth.py check 2>&1 | head -5)
fi

sub "probe_cameras.json summary"
$VENV_PY - <<'PY' 2>&1
import json, pathlib
p = pathlib.Path("discovery_out/probe_cameras.json")
if not p.exists():
    print("  (missing)")
else:
    d = json.loads(p.read_text())
    ok = [k for k,v in d.items() if v.get("ok")]
    print(f"  entries : {len(d)}")
    print(f"  online  : {len(ok)}")
    from collections import Counter
    c = Counter(v.get("codec") for v in d.values() if v.get("ok"))
    r = Counter(v.get("resolution") for v in d.values() if v.get("ok"))
    print(f"  codecs  : {dict(c)}")
    print(f"  res     : {dict(r)}")
PY

sub "cameras_catalogue.json summary"
$VENV_PY - <<'PY' 2>&1
import json, pathlib
p = pathlib.Path("discovery_out/cameras_catalogue.json")
if not p.exists():
    print("  (missing)")
else:
    d = json.loads(p.read_text())
    print(f"  entries : {len(d)}")
    print(f"  sample  : {d[0] if d else 'none'}")
PY

# ---------- disk ----------
hr "DISK USAGE"
sub "repo size (top 10 dirs)"
du -sh ./* 2>/dev/null | sort -hr | head -10

sub "plate_images"
if [ -d plate_images ]; then
  echo "  files: $(find plate_images -type f | wc -l)"
  echo "  size : $(du -sh plate_images | cut -f1)"
else
  echo "  (none)"
fi

# ---------- summary ----------
hr "SUMMARY"
echo "scripts count      : $(find scripts -name '*.py' 2>/dev/null | wc -l)"
echo "root py count      : $(ls *.py 2>/dev/null | wc -l)"
echo "db migrations      : $(ls db/migrations/*.sql 2>/dev/null | wc -l)"
echo "docker container   : $(docker ps --format '{{.Names}}' 2>/dev/null | grep -c sentinel_db)"
echo "venv python        : $VENV_PY"

echo
echo "Done. Paste this whole output back."