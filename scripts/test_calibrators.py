
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.statistics.calibration import CalibrationRegistry


def main():
    registry = CalibrationRegistry()

    print("=" * 50)
    print("TEST DES CALIBRATEURS")
    print("=" * 50)

    count = registry.load_all(
        ROOT_DIR / "models" / "calibrators"
    )

    print(f"\nCalibrateurs chargés : {count}")

    tests = [
        ("Premier League", "over_1.5", 0.75),
        ("Premier League", "over_2.5", 0.55),
        ("Liga", "over_3.5", 0.35),
        ("Serie A", "btts", 0.60),
        ("Bundesliga", "btts", 0.50),
    ]

    print("\nTEST DES PROBABILITÉS")
    print("-" * 50)

    for competition, market, original in tests:
        calibrated = registry.predict(
            competition,
            market,
            original
        )

        print(f"\n{competition} - {market}")
        print(f"Probabilité initiale : {original:.2%}")
        print(f"Probabilité calibrée : {calibrated:.2%}")

        assert 0 <= calibrated <= 1

    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    main()
