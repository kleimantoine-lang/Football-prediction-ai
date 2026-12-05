"""Read-only connectivity test for the Supabase PostgreSQL database."""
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
