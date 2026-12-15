# Local dev shortcuts:
#
#   make serve      -> build the frontend and serve everything from http://localhost:8016, no Vite
#   make backup     -> copies the databases and sessions/ into backups/
#
# or run each dev server in its own terminal:
#
#   make backend    -> http://localhost:8016
#   make frontend   -> http://localhost:3005   (the one you actually open)
#
# The two ports are coupled: the frontend proxies /api to the backend, and the
# target is set in frontend/vite.config.ts. Change the backend port here and you
# have to change it there too.

.PHONY: backend frontend install build serve backup

backend:
	uv run uvicorn backend.main:app --reload --port 8016

frontend:
	cd frontend && pnpm run dev

install:
	uv sync
	cd frontend && pnpm install

build:
	cd frontend && pnpm run build

# The backend serves frontend/dist itself, so there is one port and no dev proxy.
serve: build
	uv run uvicorn backend.main:app --port 8016

# Timestamped copy of the databases and session transcripts into backups/.
# Databases go through sqlite's own backup API, so a copy taken while the
# server is writing is still consistent; a plain cp could catch it mid-write.
backup:
	@set -e; dest=backups/$$(date +%Y%m%d-%H%M%S); mkdir -p $$dest; \
	for f in *.db; do if [ -e "$$f" ]; then uv run python -c \
	  'import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d)' \
	  "$$f" "$$dest/$$f"; fi; done; \
	for d in sessions sessions_test; do if [ -d "$$d" ]; then cp -r "$$d" "$$dest/"; fi; done; \
	echo "Backed up to $$dest"
