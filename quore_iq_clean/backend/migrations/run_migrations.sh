#!/usr/bin/env bash
# =============================================================================
# Quore iQ — Database Migration Runner
# Usage: ./run_migrations.sh [DATABASE_URL]
#
# Example:
#   ./run_migrations.sh postgres://quore:password@localhost:5432/quore_iq
#
# Requires: psql, PostgreSQL 15+, pgvector extension installed on the server
# Install pgvector: https://github.com/pgvector/pgvector
# =============================================================================

set -e

DB_URL="${1:-$DATABASE_URL}"

if [ -z "$DB_URL" ]; then
  echo "ERROR: No DATABASE_URL provided."
  echo "Usage: ./run_migrations.sh postgres://user:pass@host:5432/dbname"
  exit 1
fi

echo "========================================"
echo " Quore iQ — Running migrations"
echo "========================================"
echo ""

run_migration() {
  local file="$1"
  local label="$2"
  echo "  --> $label"
  psql "$DB_URL" -f "$file" --single-transaction -q
  echo "      Done."
}

run_migration "001_pass1_core_entities.sql"      "Pass 1: Core deal entities"
run_migration "002_pass2_agent_job_layer.sql"    "Pass 2: Agent job layer"
run_migration "003_pass3_shared_intelligence.sql" "Pass 3: Shared intelligence layer"

echo ""
echo "========================================"
echo " All migrations complete."
echo "========================================"
