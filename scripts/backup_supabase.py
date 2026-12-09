
"""Sauvegarde Supabase sans afficher les identifiants."""
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import tomllib
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = ROOT / "backups"
PG_DUMP = Path(r"C:\Program Files\PostgreSQL\19\bin\pg_dump.exe")


def main():
    secrets_file = ROOT / ".streamlit" / "secrets.toml"

    if not secrets_file.exists():
        raise RuntimeError("Fichier secrets.toml introuvable.")

    if not PG_DUMP.exists():
        raise RuntimeError("pg_dump introuvable.")

    secrets = tomllib.loads(secrets_file.read_text(encoding="utf-8"))
    database_url = secrets.get("database", {}).get("url")

    if not database_url:
        raise RuntimeError("Configuration database.url absente.")

    params = conninfo_to_dict(database_url)
    password = params.pop("password", None)

    if not password:
        raise RuntimeError("Mot de passe absent de la configuration.")

    safe_conninfo = make_conninfo(**params)

    BACKUP_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = BACKUP_DIR / f"supabase_backup_{timestamp}.dump"

    env = os.environ.copy()
    env["PGPASSWORD"] = password

    command = [
        str(PG_DUMP),
        "--dbname", safe_conninfo,
        "--format=custom",
        "--no-owner",
        "--no-acl",
        "--no-password",
        "--file", str(backup_file),
    ]

    print("Début de la sauvegarde Supabase...")

    result = subprocess.run(
        command,
        env=env,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        backup_file.unlink(missing_ok=True)
        print("Échec de la sauvegarde.")
        print(result.stderr)
        sys.exit(result.returncode)

    print("Sauvegarde terminée.")
    print("Fichier :", backup_file.name)
    print("Taille :", round(backup_file.stat().st_size / 1024 / 1024, 2), "Mo")
    print("Les identifiants n'ont pas été affichés.")


if __name__ == "__main__":
    main()
