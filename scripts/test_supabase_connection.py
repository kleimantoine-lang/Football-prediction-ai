"""Read-only connectivity test for the Supabase PostgreSQL database."""
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import check_database


def main():
    result = check_database()
    print("Connexion Supabase : OK")
    print(f"Tables : {', '.join(result['tables'])}")
    print(f"Équipes : {result['teams']}")
    print(f"Matchs : {result['matches']}")
    print(f"Pronostics : {result['predictions']}")


if __name__ == "__main__":
    main()
